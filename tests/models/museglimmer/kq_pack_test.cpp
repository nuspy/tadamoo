// tests/models/museglimmer/kq_pack_test.cpp - a pack that keeps a GGUF's types (CPU, synthetic tensor tables): text_table
// accepts every matrix as a type the engine reads, in the geometry's shape and size, and refuses the first matrix that is not;
// text_formats.txt, the list tools/convert/gguf_museglimmer.py reads, is the set of types kq::type_ok accepts.
#include "models/museglimmer/kq.hpp"
#include "models/museglimmer/pack.hpp"

#include <cstdio>
#include <fstream>
#include <set>
#include <sstream>
#include <string>

namespace mg = basalt::models::museglimmer;

namespace {
int g_failures = 0;
void check(bool ok, const char* what) {
    if (!ok) {
        std::printf("FAIL: %s\n", what);
        ++g_failures;
    }
}

constexpr int kTypes[] = {2, 6, 7, 8, 10, 11, 12, 13, 14, 16, 17, 18, 19, 20, 21, 22, 23, 29, 30, 42, 46};
const char* kNames[] = {"Q4_0", "Q5_0", "Q5_1", "Q8_0", "Q2_K", "Q3_K", "Q4_K", "Q5_K", "Q6_K", "IQ2_XXS", "IQ2_XS", "IQ3_XXS", "IQ1_S", "IQ4_NL",
                        "IQ3_S", "IQ2_S", "IQ4_XS", "IQ1_M", "BF16", "Q2_0", "MXFP8"};

void add(mg::Pack& p, const std::string& name, int type, int64_t rows, int64_t K) {
    mg::TensorRef t;
    t.name = name;
    t.type = type;
    t.shape = {(uint64_t) K, (uint64_t) rows};
    t.bytes = mg::kq::bytes(type, rows, K);
    p.tensors[name] = t;
}

// one layer's matrices, every one of `type`
mg::Pack pack_of(int type) {
    mg::Pack p;
    mg::Geometry& g = p.geo;
    g.n_layers = 1, g.n_embd = 256, g.n_vocab = 256, g.n_ff = 512, g.n_head = 2, g.n_kv = 1, g.hd = 128;
    const int64_t E = 256, F = 512, qd = 256, kd = 128;
    add(p, "token_embd.weight", type, g.vocab_rows(), E);
    add(p, "output.weight", type, g.vocab_rows(), E);
    add(p, "blk.0.attn_q.weight", type, qd, E);
    add(p, "blk.0.attn_gate.weight", type, qd, E);
    add(p, "blk.0.attn_k.weight", type, kd, E);
    add(p, "blk.0.attn_v.weight", type, kd, E);
    add(p, "blk.0.attn_output.weight", type, E, qd);
    add(p, "blk.0.ffn_gate.weight", type, F, E);
    add(p, "blk.0.ffn_up.weight", type, F, E);
    add(p, "blk.0.ffn_down.weight", type, E, F);
    return p;
}
}  // namespace

int main(int argc, char** argv) {
    // text_formats.txt is the set of types kq::type_ok accepts
    std::set<std::string> listed;
    {
        std::ifstream f(argc > 1 ? argv[1] : MUSE_FORMATS_FILE);
        std::string line;
        while (std::getline(f, line))
            if (line.rfind("text:", 0) == 0) {
                std::istringstream is(line.substr(5));
                for (std::string w; is >> w;) listed.insert(w);
            }
    }
    check(!listed.empty(), "text_formats.txt names the types");
    std::set<std::string> read;
    for (size_t i = 0; i < sizeof kTypes / sizeof *kTypes; ++i)
        if (mg::kq::type_ok(kTypes[i])) read.insert(kNames[i]);
    check(read == listed, "text_formats.txt is the set of types the engine reads");
    for (const std::string& n : listed) {
        bool known = false;
        for (const char* k : kNames) known = known || n == k;
        check(known, "every listed type is a name this test knows");
    }

    for (int type : kTypes) {
        std::string err;
        mg::Pack p = pack_of(type);
        const bool ok = mg::text_table(p, err);
        check(ok == mg::kq::type_ok(type), "a pack of one type is a GGUF-typed pack exactly when the engine reads the type");
        check(!ok || (p.kq && !p.mx8 && p.q8()), "the table says kq and not mx8");
    }
    {
        std::string err;
        mg::Pack p = pack_of(21);
        p.tensors["blk.0.attn_q.weight"].type = 2;   // Q4_0: no MMQ product
        check(!mg::text_table(p, err) && err.find("blk.0.attn_q.weight") != std::string::npos, "an unread type is named");
        p = pack_of(21);
        p.tensors["blk.0.ffn_down.weight"].bytes -= 1;
        check(!mg::text_table(p, err) && err.find("ffn_down") != std::string::npos, "a wrong size is named");
        p = pack_of(21);
        p.tensors["blk.0.attn_k.weight"].shape = {256, 256};
        check(!mg::text_table(p, err) && err.find("attn_k") != std::string::npos, "a wrong shape is named");
        p = pack_of(21);
        add(p, "blk.0.attn_qgkv.weight", 21, 1024, 256);
        check(!mg::text_table(p, err) && err.find("attn_qgkv") != std::string::npos, "a stacked matrix is refused");
        p = pack_of(21);
        mg::TensorRef s;
        s.name = "token_embd.scale", s.type = mg::kTypeF32, s.shape = {1}, s.bytes = 4;
        p.tensors[s.name] = s;
        check(!mg::text_table(p, err) && err.find("token_embd.scale") != std::string::npos, "a tensor scale is refused");
        p = pack_of(21);
        p.tensors.erase("blk.0.ffn_up.weight");
        check(!mg::text_table(p, err) && err.find("ffn_up") != std::string::npos, "a missing matrix is named");
    }
    check(mg::kq::bytes(21, 3, 256) == 3 * 110 && mg::kq::bytes(21, 3, 255) == 0 && mg::kq::bytes(42, 2, 64) == 2 * 18, "bytes of a matrix in blocks");
    if (g_failures == 0) std::printf("museglimmer_kq_pack_test: ok\n");
    return g_failures == 0 ? 0 : 1;
}
