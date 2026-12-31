#include "embed/worker.hpp"

#include "basalt/program/json_scan.hpp"
#include "basalt/program/qwen_forms.hpp"
#include "basalt/program/tokenizer.hpp"
#include "embed/qwen3.hpp"

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <map>
#include <memory>
#include <string>
#include <string_view>
#include <vector>

namespace basalt::embed {

namespace {

constexpr int kDefaultMaxLen = 1400, kDefaultBatch = 8;
const char* const kPrefix =
    "<|im_start|>system\nJudge whether the Document meets the requirements based on the Query and the Instruct provided. "
    "Note that the answer can only be \"yes\" or \"no\".<|im_end|>\n<|im_start|>user\n";
const char* const kSuffix = "<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n";
const char* const kRerankInstruction = "Given a question, judge whether the passage answers it";

// ---- a small JSON value: what the commands carry
struct Value {
    enum class Kind { Null, Bool, Number, String, Array, Object } kind = Kind::Null;
    bool b = false;
    double n = 0;
    std::string s;
    std::vector<Value> items;
    std::map<std::string, Value> members;

    const Value* get(const std::string& k) const {
        auto it = members.find(k);
        return it == members.end() ? nullptr : &it->second;
    }
    std::string str(const std::string& k, const std::string& d = "") const {
        const Value* v = get(k);
        return v && v->kind == Kind::String ? v->s : d;
    }
    double num(const std::string& k, double d = 0) const {
        const Value* v = get(k);
        return v && v->kind == Kind::Number ? v->n : d;
    }
};

bool parse_value(program::json::Scan& sc, Value& out, int depth) {
    if (depth > 16) return false;
    sc.ws();
    if (sc.i >= sc.s.size()) return false;
    const char c = sc.s[sc.i];
    if (c == '"') {
        out.kind = Value::Kind::String;
        return sc.str(out.s);
    }
    if (c == '{') {
        ++sc.i;
        out.kind = Value::Kind::Object;
        sc.ws();
        if (sc.eat('}')) return true;
        for (;;) {
            std::string key;
            sc.ws();
            if (!sc.str(key) || !sc.eat(':')) return false;
            if (!parse_value(sc, out.members[key], depth + 1)) return false;
            if (sc.eat(',')) continue;
            return sc.eat('}');
        }
    }
    if (c == '[') {
        ++sc.i;
        out.kind = Value::Kind::Array;
        sc.ws();
        if (sc.eat(']')) return true;
        for (;;) {
            out.items.emplace_back();
            if (!parse_value(sc, out.items.back(), depth + 1)) return false;
            if (sc.eat(',')) continue;
            return sc.eat(']');
        }
    }
    const std::string_view rest = sc.s.substr(sc.i);
    if (rest.rfind("true", 0) == 0) return out.kind = Value::Kind::Bool, out.b = true, sc.i += 4, true;
    if (rest.rfind("false", 0) == 0) return out.kind = Value::Kind::Bool, sc.i += 5, true;
    if (rest.rfind("null", 0) == 0) return sc.i += 4, true;
    char* end = nullptr;
    const std::string num(rest.substr(0, std::min<size_t>(rest.size(), 40)));
    out.n = std::strtod(num.c_str(), &end);
    if (end == num.c_str()) return false;
    sc.i += (size_t) (end - num.c_str());
    out.kind = Value::Kind::Number;
    return true;
}

// ---- the answers
std::string quote(const std::string& s) {
    std::string o = "\"";
    for (unsigned char c : s) {
        if (c == '"' || c == '\\') o += '\\', o += (char) c;
        else if (c == '\n') o += "\\n";
        else if (c == '\r') o += "\\r";
        else if (c == '\t') o += "\\t";
        else if (c < 0x20) {
            char b[8];
            std::snprintf(b, sizeof b, "\\u%04x", c);
            o += b;
        } else o += (char) c;
    }
    return o + "\"";
}

void emit(std::FILE* out, const std::string& line) {
    std::fwrite(line.data(), 1, line.size(), out);
    std::fputc('\n', out);
    std::fflush(out);
}

std::string id_field(const Value& cmd) {
    const Value* v = cmd.get("id");
    if (!v) return "null";
    if (v->kind == Value::Kind::Number) {
        char b[32];
        std::snprintf(b, sizeof b, "%lld", (long long) v->n);
        return b;
    }
    return v->kind == Value::Kind::String ? quote(v->s) : "null";
}

// ---- a loaded model with its tokenizer
struct Role {
    Qwen3 model;
    program::Tokenizer tok;
    int32_t yes = -1, no = -1;
    std::vector<int32_t> pre, suf;
};

bool encode(Role& r, const std::string& text, std::vector<int32_t>& out, std::string& err) {
    out.clear();
    return r.tok.encode(text, true, {}, {}, out, err);
}

bool open_role(Role& r, const std::string& path, bool rerank, std::string& err) {
    if (!r.model.load(path, err)) return false;
    std::string vocab, merges, types;
    if (!r.model.tokenizer_tables(vocab, merges, types, err)) return false;
    r.tok.set_pretokenize(program::tokenizer::pretok_qwen3);
    if (!r.tok.load(vocab, merges, types, err)) return false;
    if (rerank) {
        // the vocabulary's own `yes` and `no`: a word that is one token
        std::vector<int32_t> y, n;
        if (!encode(r, "yes", y, err) || !encode(r, "no", n, err)) return false;
        if (y.size() != 1 || n.size() != 1) {
            err = "the tokenizer has no yes or no token";
            return false;
        }
        r.yes = y[0], r.no = n[0];
        if (!encode(r, kPrefix, r.pre, err) || !encode(r, kSuffix, r.suf, err)) return false;
    }
    return true;
}

struct Worker {
    std::FILE* out;
    std::map<std::string, std::unique_ptr<Role>> roles;

    Role& role(const std::string& name, std::string& err) {
        auto it = roles.find(name);
        if (it == roles.end()) {
            err = "no " + name + " model is loaded";
            static Role none;
            return none;
        }
        return *it->second;
    }

    void progress(const std::string& id, size_t done, size_t total) {
        emit(out, "{\"event\":\"progress\",\"id\":" + id + ",\"done\":" + std::to_string(done) + ",\"total\":" + std::to_string(total) + "}");
    }

    bool embed(const Value& cmd, const std::string& id, std::string& reply, std::string& err) {
        Role& r = role("embed", err);
        if (!err.empty()) return false;
        const Value* texts = cmd.get("texts");
        if (!texts || texts->kind != Value::Kind::Array) {
            err = "embed needs texts";
            return false;
        }
        const bool query = cmd.str("kind", "passage") == "query";
        const std::string instruction = cmd.str("instruction");
        const int max_len = (int) cmd.num("max_len", kDefaultMaxLen) > 0 ? (int) cmd.num("max_len", kDefaultMaxLen) : kDefaultMaxLen;
        const size_t batch = (size_t) std::max(1, (int) cmd.num("batch", kDefaultBatch));
        const size_t dim = (size_t) std::max(0.0, cmd.num("dim", 0));
        const size_t n = texts->items.size(), E = (size_t) r.model.n_embd();
        std::vector<std::string> strings(n);
        for (size_t i = 0; i < n; ++i) strings[i] = query ? "Instruct: " + instruction + "\nQuery: " + texts->items[i].s : texts->items[i].s;
        std::vector<size_t> order(n);
        for (size_t i = 0; i < n; ++i) order[i] = i;
        std::stable_sort(order.begin(), order.end(), [&](size_t a, size_t b) { return strings[a].size() < strings[b].size(); });
        const int append = r.model.append_token();
        std::vector<float> vectors(n * E);
        for (size_t start = 0; start < n; start += batch) {
            const size_t stop = std::min(n, start + batch);
            std::vector<std::vector<int32_t>> seqs(stop - start);
            for (size_t j = start; j < stop; ++j) {
                std::vector<int32_t>& ids = seqs[j - start];
                if (!encode(r, strings[order[j]], ids, err)) return false;
                const size_t room = (size_t) max_len - (append >= 0 ? 1 : 0);
                if (ids.size() > room) ids.resize(room);
                if (append >= 0) ids.push_back(append);
            }
            std::vector<float> h;
            if (!r.model.last_hidden(seqs, h, err)) return false;
            for (size_t j = start; j < stop; ++j) {
                float* v = &vectors[order[j] * E];
                std::memcpy(v, &h[(j - start) * E], E * sizeof(float));
                double ss = 0;
                for (size_t e = 0; e < E; ++e) ss += (double) v[e] * v[e];
                const double inv = 1.0 / std::max(std::sqrt(ss), 1e-12);
                for (size_t e = 0; e < E; ++e) v[e] = (float) (v[e] * inv);
            }
            progress(id, stop, n);
        }
        size_t cols = E;
        if (dim && dim < E) {   // cut, then normalized again
            cols = dim;
            for (size_t i = 0; i < n; ++i) {
                float* v = &vectors[i * E];
                double ss = 0;
                for (size_t e = 0; e < dim; ++e) ss += (double) v[e] * v[e];
                const double inv = 1.0 / std::max(std::sqrt(ss), 1e-12);
                for (size_t e = 0; e < dim; ++e) vectors[i * dim + e] = (float) (v[e] * inv);
            }
        }
        std::vector<uint16_t> half(n * cols);
        for (size_t i = 0; i < n; ++i)
            for (size_t e = 0; e < cols; ++e) half[i * cols + e] = to_half(dim && dim < E ? vectors[i * dim + e] : vectors[i * E + e]);
        reply = ",\"shape\":[" + std::to_string(n) + "," + std::to_string(cols) + "],\"dtype\":\"float16\"";
        const std::string file = cmd.str("out");
        if (!file.empty()) {
            if (!write_npy_f16(file, half, n, cols, err)) return false;
            reply += ",\"file\":" + quote(file);
        } else {
            reply += ",\"data\":\"" + base64(reinterpret_cast<const unsigned char*>(half.data()), half.size() * 2) + "\"";
        }
        return true;
    }

    bool rerank(const Value& cmd, const std::string& id, std::string& reply, std::string& err) {
        Role& r = role("rerank", err);
        if (!err.empty()) return false;
        const Value* passages = cmd.get("passages");
        if (!passages || passages->kind != Value::Kind::Array) {
            err = "rerank needs passages";
            return false;
        }
        const std::string instruction = cmd.str("instruction", kRerankInstruction), query = cmd.str("query");
        const int max_len = (int) cmd.num("max_len", kDefaultMaxLen) > 0 ? (int) cmd.num("max_len", kDefaultMaxLen) : kDefaultMaxLen;
        const size_t batch = (size_t) std::max(1, (int) cmd.num("batch", 4));
        const size_t n = passages->items.size();
        const int room = max_len - (int) r.pre.size() - (int) r.suf.size();
        if (room < 1) {
            err = "max_len leaves no room for the passage";
            return false;
        }
        std::string scores = "[";
        for (size_t start = 0; start < n; start += batch) {
            const size_t stop = std::min(n, start + batch);
            std::vector<std::vector<int32_t>> seqs(stop - start);
            for (size_t j = start; j < stop; ++j) {
                std::vector<int32_t> ids;
                if (!encode(r, "<Instruct>: " + instruction + "\n<Query>: " + query + "\n<Document>: " + passages->items[j].s, ids, err)) return false;
                if (ids.size() > (size_t) room) ids.resize((size_t) room);
                std::vector<int32_t>& s = seqs[j - start];
                s = r.pre;
                s.insert(s.end(), ids.begin(), ids.end());
                s.insert(s.end(), r.suf.begin(), r.suf.end());
            }
            std::vector<float> lg;
            if (!r.model.last_logits(seqs, {r.no, r.yes}, lg, err)) return false;
            for (size_t j = start; j < stop; ++j) {
                const double no = lg[(j - start) * 2], yes = lg[(j - start) * 2 + 1];
                const double m = std::max(no, yes);
                const double p = std::exp(yes - m) / (std::exp(no - m) + std::exp(yes - m));
                char b[40];
                std::snprintf(b, sizeof b, "%.9g", p);
                scores += (j ? "," : "") + std::string(b);
            }
            progress(id, stop, n);
        }
        reply = ",\"scores\":" + scores + "]";
        return true;
    }

    void handle(const std::string& line) {
        Value cmd;
        program::json::Scan sc{line, 0};
        if (!parse_value(sc, cmd, 0) || cmd.kind != Value::Kind::Object) {
            emit(out, "{\"ok\":false,\"error\":\"bad command: a command is a JSON object\"}");
            return;
        }
        const std::string id = id_field(cmd), name = cmd.str("cmd");
        const auto started = std::chrono::steady_clock::now();
        std::string reply, err;
        bool ok = true;
        if (name == "load") {
            const std::string role_name = cmd.str("role");
            if (role_name != "embed" && role_name != "rerank") {
                ok = false, err = "role is embed or rerank";
            } else {
                roles.erase(role_name);
                auto r = std::make_unique<Role>();
                ok = open_role(*r, cmd.str("model_dir"), role_name == "rerank", err);
                if (ok) roles[role_name] = std::move(r);
                reply = ",\"device\":\"cuda\"";
            }
        } else if (name == "unload") {
            roles.erase(cmd.str("role"));
        } else if (name == "embed") {
            ok = embed(cmd, id, reply, err);
        } else if (name == "rerank") {
            ok = rerank(cmd, id, reply, err);
        } else if (name != "ping") {
            ok = false, err = "unknown command: " + name;
        }
        if (!ok) {
            emit(out, "{\"id\":" + id + ",\"ok\":false,\"error\":" + quote(err.substr(0, 300)) + "}");
            return;
        }
        const double secs = std::chrono::duration<double>(std::chrono::steady_clock::now() - started).count();
        char b[32];
        std::snprintf(b, sizeof b, "%.3f", secs);
        emit(out, "{\"id\":" + id + ",\"ok\":true,\"seconds\":" + b + reply + "}");
    }
};

}  // namespace

std::string base64(const unsigned char* d, size_t n) {
    static const char* const T = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    std::string o;
    o.reserve((n + 2) / 3 * 4);
    for (size_t i = 0; i < n; i += 3) {
        const uint32_t v = (uint32_t) d[i] << 16 | (i + 1 < n ? (uint32_t) d[i + 1] << 8 : 0) | (i + 2 < n ? d[i + 2] : 0);
        o += T[v >> 18];
        o += T[(v >> 12) & 63];
        o += i + 1 < n ? T[(v >> 6) & 63] : '=';
        o += i + 2 < n ? T[v & 63] : '=';
    }
    return o;
}

uint16_t to_half(float f) {
    uint32_t u;
    std::memcpy(&u, &f, 4);
    const uint32_t sign = (u >> 16) & 0x8000u;
    int32_t e = (int32_t) ((u >> 23) & 0xff) - 127 + 15;
    uint32_t m = u & 0x7fffffu;
    if (((u >> 23) & 0xff) == 0xff) return (uint16_t) (sign | 0x7c00u | (m ? 0x200u : 0));
    if (e >= 31) return (uint16_t) (sign | 0x7c00u);
    if (e <= 0) {
        if (e < -10) return (uint16_t) sign;
        m |= 0x800000u;
        const int shift = 14 - e;
        uint32_t h = m >> shift;
        const uint32_t rem = m & ((1u << shift) - 1), half = 1u << (shift - 1);
        if (rem > half || (rem == half && (h & 1))) ++h;
        return (uint16_t) (sign | h);
    }
    uint32_t h = (uint32_t) e << 10 | m >> 13;
    const uint32_t rem = m & 0x1fffu;
    if (rem > 0x1000u || (rem == 0x1000u && (h & 1))) ++h;
    return (uint16_t) (sign | h);
}

bool write_npy_f16(const std::string& path, const std::vector<uint16_t>& values, size_t rows, size_t cols, std::string& err) {
    std::string head = "{'descr': '<f2', 'fortran_order': False, 'shape': (" + std::to_string(rows) + ", " + std::to_string(cols) + "), }";
    head += std::string((64 - (10 + head.size() + 1) % 64) % 64, ' ') + "\n";
    std::FILE* f = std::fopen(path.c_str(), "wb");
    if (!f) {
        err = "cannot write " + path;
        return false;
    }
    const unsigned char pre[10] = {0x93, 'N', 'U', 'M', 'P', 'Y', 1, 0, (unsigned char) (head.size() & 255), (unsigned char) (head.size() >> 8)};
    const bool ok = std::fwrite(pre, 1, 10, f) == 10 && std::fwrite(head.data(), 1, head.size(), f) == head.size() &&
                    std::fwrite(values.data(), 2, values.size(), f) == values.size();
    std::fclose(f);
    if (!ok) err = "cannot write " + path;
    return ok;
}

int run_worker(std::FILE* in, std::FILE* out) {
    Worker w{out, {}};
    emit(out, "{\"event\":\"ready\"}");
    std::string line;
    int ch;
    for (;;) {
        line.clear();
        while ((ch = std::fgetc(in)) != EOF && ch != '\n') line += (char) ch;
        if (ch == EOF && line.empty()) return 0;
        if (line.find_first_not_of(" \t\r") == std::string::npos) {
            if (ch == EOF) return 0;
            continue;
        }
        Value probe;
        program::json::Scan sc{line, 0};
        if (parse_value(sc, probe, 0) && probe.kind == Value::Kind::Object && probe.str("cmd") == "quit") {
            emit(out, "{\"id\":" + id_field(probe) + ",\"ok\":true}");
            return 0;
        }
        w.handle(line);
        if (ch == EOF) return 0;
    }
}

}  // namespace basalt::embed
