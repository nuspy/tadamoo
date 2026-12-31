#include "embed/qwen3.hpp"

#include "basalt/core/model_file.hpp"
#include "embed/qwen3_ops.hpp"

#include <cublas_v2.h>
#include <cuda_bf16.h>
#include <cuda_runtime.h>

#include <algorithm>
#include <cstring>
#include <map>

namespace basalt::embed {

namespace {

using core::Json;

struct Layer {
    __nv_bfloat16 *wq = nullptr, *wk = nullptr, *wv = nullptr, *wo = nullptr, *wg = nullptr, *wu = nullptr, *wd = nullptr;
    float *attn_norm = nullptr, *ffn_norm = nullptr, *q_norm = nullptr, *k_norm = nullptr;
};

template <class T>
T* dev_alloc(size_t n) {
    void* p = nullptr;
    return cudaMalloc(&p, n * sizeof(T)) == cudaSuccess ? static_cast<T*>(p) : nullptr;
}

}  // namespace

struct Qwen3::Impl {
    core::ModelFile file;
    int n_layers = 0, E = 0, ff = 0, nh = 0, nkv = 0, hd = 0, vocab = 0;
    float eps = 1e-6f, theta = 1e6f;
    int append = -1;
    std::vector<Layer> layers;
    __nv_bfloat16* embed = nullptr;
    float* out_norm = nullptr;
    std::vector<void*> owned;
    cudaStream_t stream = nullptr;
    cublasHandle_t blas = nullptr;
    // scratch, grown to the largest launch so far
    size_t cap_tokens = 0;
    float *x = nullptr, *qo = nullptr, *ko = nullptr, *vo = nullptr, *co = nullptr, *go = nullptr, *uo = nullptr, *last = nullptr, *res = nullptr;
    __nv_bfloat16 *xn = nullptr, *qb = nullptr, *kb = nullptr, *vb = nullptr, *ao = nullptr, *hb = nullptr;
    int32_t *tok = nullptr, *pos = nullptr, *first = nullptr, *rows = nullptr;
    std::vector<void*> scratch;

    ~Impl() { release(); }

    void release() {
        for (void* p : owned) cudaFree(p);
        owned.clear();
        free_scratch();
        if (last) cudaFree(last);
        if (res) cudaFree(res);
        last = res = nullptr;
        res_rows = 0;
        layers.clear();
        embed = nullptr, out_norm = nullptr;
        if (blas) cublasDestroy(blas);
        if (stream) cudaStreamDestroy(stream);
        blas = nullptr, stream = nullptr;
    }
    void free_scratch() {
        for (void* p : scratch) cudaFree(p);
        scratch.clear();
        cap_tokens = 0;
    }

    template <class T>
    bool take(T*& p, size_t n, std::string& err) {
        p = dev_alloc<T>(n);
        if (!p) {
            cudaGetLastError();
            err = "out of device memory for the embedding's activations";
            return false;
        }
        scratch.push_back(p);
        return true;
    }

    bool grow(size_t T, std::string& err) {
        if (T <= cap_tokens) return true;
        free_scratch();
        const size_t q = (size_t) nh * hd, kv = (size_t) nkv * hd;
        if (!take(x, T * E, err) || !take(qo, T * q, err) || !take(ko, T * kv, err) || !take(vo, T * kv, err) || !take(co, T * E, err) ||
            !take(go, T * ff, err) || !take(uo, T * ff, err) || !take(xn, T * E, err) || !take(qb, T * q, err) || !take(kb, T * kv, err) ||
            !take(vb, T * kv, err) || !take(ao, T * q, err) || !take(hb, T * ff, err) || !take(tok, T, err) || !take(pos, T, err) ||
            !take(first, T, err))
            return false;
        cap_tokens = T;
        return true;
    }

    // C [T][N] fp32 = X [T][K] bf16 times W [N][K] bf16 transposed
    bool gemm(const __nv_bfloat16* W, int N, int K, const __nv_bfloat16* X, int T, float* C, std::string& err) {
        const float one = 1.0f, zero = 0.0f;
        const cublasStatus_t s = cublasGemmEx(blas, CUBLAS_OP_T, CUBLAS_OP_N, N, T, K, &one, W, CUDA_R_16BF, K, X, CUDA_R_16BF, K, &zero, C, CUDA_R_32F, N,
                                              CUBLAS_COMPUTE_32F, CUBLAS_GEMM_DEFAULT);
        if (s != CUBLAS_STATUS_SUCCESS) {
            err = "cuBLAS failed with status " + std::to_string((int) s);
            return false;
        }
        return true;
    }

    // The sequences [first, last) in one launch: the final-norm hidden states of their last tokens in `h` [n][E] (device, scratch).
    bool run(const std::vector<std::vector<int32_t>>& seqs, size_t a, size_t b, float*& h, std::string& err) {
        size_t T = 0;
        for (size_t i = a; i < b; ++i) T += seqs[i].size();
        if (!grow(T, err)) return false;
        const size_t n = b - a;
        std::vector<int32_t> ht(T), hp(T), hf(T), last_idx(n);
        size_t at = 0;
        for (size_t i = a; i < b; ++i) {
            for (size_t j = 0; j < seqs[i].size(); ++j, ++at) {
                ht[at] = seqs[i][j], hp[at] = (int32_t) j, hf[at] = (int32_t) (at - j);
            }
            last_idx[i - a] = (int32_t) (at - 1);
        }
        if (cudaMemcpyAsync(tok, ht.data(), T * 4, cudaMemcpyHostToDevice, stream) != cudaSuccess ||
            cudaMemcpyAsync(pos, hp.data(), T * 4, cudaMemcpyHostToDevice, stream) != cudaSuccess ||
            cudaMemcpyAsync(first, hf.data(), T * 4, cudaMemcpyHostToDevice, stream) != cudaSuccess) {
            err = "the tokens could not be copied to the card";
            return false;
        }
        cudaStreamSynchronize(stream);   // the host vectors go out of scope
        const int Ti = (int) T, q = nh * hd, kv = nkv * hd;
        gather_rows(embed, tok, Ti, E, x, stream);
        for (const Layer& L : layers) {
            rms_norm(x, L.attn_norm, Ti, E, eps, xn, nullptr, stream);
            if (!gemm(L.wq, q, E, xn, Ti, qo, err) || !gemm(L.wk, kv, E, xn, Ti, ko, err) || !gemm(L.wv, kv, E, xn, Ti, vo, err)) return false;
            qk_prepare(qo, ko, vo, L.q_norm, L.k_norm, pos, Ti, nh, nkv, hd, eps, theta, qb, kb, vb, stream);
            attention(qb, kb, vb, first, Ti, nh, nkv, ao, stream);
            if (!gemm(L.wo, E, q, ao, Ti, co, err)) return false;
            add_residual(x, co, T * (size_t) E, stream);
            rms_norm(x, L.ffn_norm, Ti, E, eps, xn, nullptr, stream);
            if (!gemm(L.wg, ff, E, xn, Ti, go, err) || !gemm(L.wu, ff, E, xn, Ti, uo, err)) return false;
            silu_mul(go, uo, T * (size_t) ff, hb, stream);
            if (!gemm(L.wd, E, ff, hb, Ti, co, err)) return false;
            add_residual(x, co, T * (size_t) E, stream);
        }
        // the last tokens' rows, then the final norm on them
        if (!last || res_rows < n) {
            if (last) cudaFree(last);
            if (res) cudaFree(res);
            last = dev_alloc<float>(n * E);
            res = dev_alloc<float>(n * E);
            res_rows = n;
            if (!last || !res) {
                cudaGetLastError();
                err = "out of device memory for the embedding's output";
                return false;
            }
        }
        for (size_t i = 0; i < n; ++i)
            cudaMemcpyAsync(res + i * E, x + (size_t) last_idx[i] * E, (size_t) E * 4, cudaMemcpyDeviceToDevice, stream);
        rms_norm(res, out_norm, (int) n, E, eps, nullptr, last, stream);
        h = last;
        return true;
    }
    size_t res_rows = 0;
};

Qwen3::Qwen3() : p_(std::make_unique<Impl>()) {}
Qwen3::~Qwen3() = default;

bool Qwen3::loaded() const { return p_->embed != nullptr; }
int Qwen3::n_embd() const { return p_->E; }
int Qwen3::n_vocab() const { return p_->vocab; }
int Qwen3::append_token() const { return p_->append; }

void Qwen3::unload() {
    p_->release();
}

bool Qwen3::tokenizer_tables(std::string& vocab, std::string& merges, std::string& types, std::string& err) const {
    const auto get = [&](const char* name, std::string& out) {
        std::vector<uint8_t> b;
        if (!p_->file.read(name, b, err)) return false;
        out.assign(b.begin(), b.end());
        return true;
    };
    return get("tokenizer/vocab.json", vocab) && get("tokenizer/merges.txt", merges) && get("tokenizer/token_type.json", types);
}

bool Qwen3::load(const std::string& path, std::string& err) {
    unload();
    Impl& m = *p_;
    if (!m.file.open(path, err) || !m.file.load_meta(err)) return false;
    const Json& meta = m.file.meta();
    const Json* arch = meta.get("arch");
    if (!arch || !arch->is_string() || arch->s != "qwen3dense") {
        err = path + ": not a qwen3dense pack";
        return false;
    }
    const Json* geo = meta.get("geometry");
    const Json* tj = meta.get("tensors");
    if (!geo || !tj || !tj->is_object()) {
        err = path + ": meta has no geometry / tensors";
        return false;
    }
    const auto num = [&](const char* k) {
        const Json* j = geo->get(k);
        return j && j->is_number() ? j->num() : 0.0;
    };
    m.n_layers = (int) num("block_count"), m.E = (int) num("embedding_length"), m.ff = (int) num("feed_forward_length");
    m.nh = (int) num("attention.head_count"), m.nkv = (int) num("attention.head_count_kv"), m.hd = (int) num("attention.key_length");
    m.vocab = (int) num("vocab_size");
    m.eps = (float) num("attention.layer_norm_rms_epsilon"), m.theta = (float) num("rope.freq_base");
    if (const Json* a = meta.get("append_token_id"); a && a->is_number()) m.append = (int) a->num();
    if (m.n_layers <= 0 || m.E <= 0 || m.ff <= 0 || m.nh <= 0 || m.nkv <= 0 || m.nh % m.nkv || m.hd != 128 || m.vocab <= 0 || m.eps <= 0 ||
        m.theta <= 0 || m.E % 8 || m.ff % 8) {
        err = path + ": a Qwen3 shape this engine does not run (heads of 128, whole groups of key heads)";
        return false;
    }
    const core::ModelFile::Section* sec = m.file.find("gguf");
    if (!sec) {
        err = path + ": no gguf section";
        return false;
    }
    if (cudaStreamCreate(&m.stream) != cudaSuccess || cublasCreate(&m.blas) != CUBLAS_STATUS_SUCCESS) {
        err = "cannot open the card's stream and cuBLAS";
        return false;
    }
    cublasSetStream(m.blas, m.stream);
    const core::FileRange range = m.file.range("gguf");
    // a tensor to the card as it is, after checking its type and size
    const auto upload = [&](const std::string& name, int want_type, uint64_t want_bytes, void*& dev) {
        const Json* t = tj->get(name);
        if (!t || !t->is_object()) {
            err = "the pack lacks " + name;
            return false;
        }
        const Json* ty = t->get("type_id");
        const Json* by = t->get("bytes");
        const Json* off = t->get("offset");
        if (!ty || !by || !off || (int) ty->num() != want_type || (uint64_t) by->num() != want_bytes) {
            err = name + " is not the " + (want_type == 30 ? "BF16" : "F32") + " tensor of " + std::to_string(want_bytes) + " bytes this engine reads";
            return false;
        }
        void* d = nullptr;
        if (cudaMalloc(&d, want_bytes) != cudaSuccess) {
            cudaGetLastError();
            err = "out of device memory loading " + name;
            return false;
        }
        m.owned.push_back(d);
        std::vector<uint8_t> buf(std::min<uint64_t>(want_bytes, 64u << 20));
        for (uint64_t at = 0; at < want_bytes; at += buf.size()) {
            const uint64_t n = std::min<uint64_t>(buf.size(), want_bytes - at);
            if (!core::read_range_at(range, (uint64_t) off->num() + at, buf.data(), n, err)) return false;
            if (cudaMemcpy(static_cast<uint8_t*>(d) + at, buf.data(), n, cudaMemcpyHostToDevice) != cudaSuccess) {
                err = "the weights of " + name + " could not be copied to the card";
                return false;
            }
        }
        dev = d;
        return true;
    };
    const uint64_t E = (uint64_t) m.E, q = (uint64_t) m.nh * m.hd, kv = (uint64_t) m.nkv * m.hd, F = (uint64_t) m.ff;
    void* p = nullptr;
    if (!upload("token_embd.weight", 30, (uint64_t) m.vocab * E * 2, p)) return false;
    m.embed = static_cast<__nv_bfloat16*>(p);
    if (!upload("output_norm.weight", 0, E * 4, p)) return false;
    m.out_norm = static_cast<float*>(p);
    m.layers.assign((size_t) m.n_layers, Layer{});
    for (int l = 0; l < m.n_layers; ++l) {
        Layer& L = m.layers[(size_t) l];
        const std::string b = "blk." + std::to_string(l) + ".";
        const auto bf = [&](const char* n, uint64_t rows, uint64_t K, __nv_bfloat16*& dst) {
            void* d = nullptr;
            if (!upload(b + n, 30, rows * K * 2, d)) return false;
            dst = static_cast<__nv_bfloat16*>(d);
            return true;
        };
        const auto f32 = [&](const char* n, uint64_t len, float*& dst) {
            void* d = nullptr;
            if (!upload(b + n, 0, len * 4, d)) return false;
            dst = static_cast<float*>(d);
            return true;
        };
        if (!f32("attn_norm.weight", E, L.attn_norm) || !bf("attn_q.weight", q, E, L.wq) || !bf("attn_k.weight", kv, E, L.wk) ||
            !bf("attn_v.weight", kv, E, L.wv) || !f32("attn_q_norm.weight", (uint64_t) m.hd, L.q_norm) ||
            !f32("attn_k_norm.weight", (uint64_t) m.hd, L.k_norm) || !bf("attn_output.weight", E, q, L.wo) ||
            !f32("ffn_norm.weight", E, L.ffn_norm) || !bf("ffn_gate.weight", F, E, L.wg) || !bf("ffn_up.weight", F, E, L.wu) ||
            !bf("ffn_down.weight", E, F, L.wd))
            return false;
    }
    return true;
}

bool Qwen3::last_hidden(const std::vector<std::vector<int32_t>>& seqs, std::vector<float>& out, std::string& err) {
    Impl& m = *p_;
    if (!loaded()) {
        err = "no model is loaded";
        return false;
    }
    out.assign(seqs.size() * (size_t) m.E, 0.0f);
    for (size_t a = 0; a < seqs.size();) {
        size_t b = a, T = 0;
        while (b < seqs.size() && (b == a || T + seqs[b].size() <= (size_t) kMaxTokens)) T += seqs[b++].size();
        for (size_t i = a; i < b; ++i)
            if (seqs[i].empty()) {
                err = "a text with no tokens";
                return false;
            }
        float* h = nullptr;
        if (!m.run(seqs, a, b, h, err)) return false;
        if (cudaMemcpyAsync(out.data() + a * (size_t) m.E, h, (b - a) * (size_t) m.E * 4, cudaMemcpyDeviceToHost, m.stream) != cudaSuccess ||
            cudaStreamSynchronize(m.stream) != cudaSuccess) {
            cudaGetLastError();
            err = "the card failed while running the model";
            return false;
        }
        a = b;
    }
    return true;
}

bool Qwen3::last_logits(const std::vector<std::vector<int32_t>>& seqs, const std::vector<int32_t>& rows, std::vector<float>& out, std::string& err) {
    Impl& m = *p_;
    if (!loaded()) {
        err = "no model is loaded";
        return false;
    }
    for (int32_t r : rows)
        if (r < 0 || r >= m.vocab) {
            err = "a head row outside the vocabulary";
            return false;
        }
    out.assign(seqs.size() * rows.size(), 0.0f);
    int32_t* drows = dev_alloc<int32_t>(rows.size());
    float* dout = dev_alloc<float>(std::max<size_t>(1, seqs.size() * rows.size()));
    if (!drows || !dout) {
        cudaGetLastError();
        err = "out of device memory for the head";
        return false;
    }
    cudaMemcpy(drows, rows.data(), rows.size() * 4, cudaMemcpyHostToDevice);
    bool ok = true;
    for (size_t a = 0; ok && a < seqs.size();) {
        size_t b = a, T = 0;
        while (b < seqs.size() && (b == a || T + seqs[b].size() <= (size_t) kMaxTokens)) T += seqs[b++].size();
        for (size_t i = a; ok && i < b; ++i)
            if (seqs[i].empty()) {
                err = "a text with no tokens";
                ok = false;
            }
        float* h = nullptr;
        ok = ok && m.run(seqs, a, b, h, err);
        if (ok) {
            head_rows(h, m.embed, drows, (int) (b - a), (int) rows.size(), m.E, dout, m.stream);
            ok = cudaMemcpyAsync(out.data() + a * rows.size(), dout, (b - a) * rows.size() * 4, cudaMemcpyDeviceToHost, m.stream) == cudaSuccess &&
                 cudaStreamSynchronize(m.stream) == cudaSuccess;
            if (!ok) {
                cudaGetLastError();
                err = "the card failed while running the model";
            }
        }
        a = b;
    }
    cudaFree(drows);
    cudaFree(dout);
    return ok;
}

}  // namespace basalt::embed
