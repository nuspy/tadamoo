// tests/models/museglimmer/kq_products_test.cpp - a pack that keeps a GGUF's types: every kind of matrix in it (each distinct
// type, row count and width) against a double sum of its dequantized values (the dequantizer of iq_parity, gguf-py's
// reference) and an unrounded activation, through both products the engine runs - the decode product on Q8_1 rows
// (native_mmvq) and the prompt's MMQ product - and the embedding's rows against the same dequantization and the weightless
// norm. Needs a pack that keeps a GGUF's types (argument or BASALT_MUSEGLIMMER_KQ_PACK) and a GPU; exits 77 without either.
#include "models/museglimmer/adapter.hpp"
#include "models/museglimmer/kq.hpp"
#include "models/museglimmer/model.hpp"

#include "basalt/kernels/iq_kernels.hpp"
#include "basalt/kernels/native_mmvq.hpp"
#include "basalt/prefill/moe_mmq.hpp"

#include <cuda_runtime.h>

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <map>
#include <memory>
#include <random>
#include <string>
#include <tuple>
#include <vector>

using namespace basalt;
namespace bk = basalt::kernels;
namespace mmq = basalt::prefill::mmq;
using models::museglimmer::Mat;

namespace {

int g_failures = 0;
cudaStream_t g_stream = nullptr;   // the kernels' entry points take a stream of their own
void check(bool ok, const std::string& what) {
    std::printf("%s %s\n", ok ? "ok  " : "FAIL", what.c_str());
    if (!ok) ++g_failures;
}
void ck(cudaError_t e, const char* what) {
    if (e != cudaSuccess) {
        std::fprintf(stderr, "%s: %s\n", what, cudaGetErrorString(e));
        std::exit(1);
    }
}
template <class T> T* dev_alloc(size_t n) {
    T* d = nullptr;
    ck(cudaMalloc(&d, n * sizeof(T)), "cudaMalloc");
    return d;
}
template <class T> T* up(const std::vector<T>& v) {
    T* d = dev_alloc<T>(v.size());
    ck(cudaMemcpy(d, v.data(), v.size() * sizeof(T), cudaMemcpyHostToDevice), "cudaMemcpy H2D");
    return d;
}
template <class T> T* zeros(size_t n) {
    T* d = dev_alloc<T>(n);
    ck(cudaMemset(d, 0, n * sizeof(T)), "cudaMemset");
    return d;
}
template <class T> std::vector<T> host_copy(const T* d, size_t n) {
    std::vector<T> v(n);
    ck(cudaMemcpy(v.data(), d, n * sizeof(T), cudaMemcpyDeviceToHost), "cudaMemcpy D2H");
    return v;
}

// relative rms error of `got` against `ref`
double rel_rms(const std::vector<float>& got, const std::vector<double>& ref) {
    double num = 0, den = 0;
    for (size_t i = 0; i < ref.size(); ++i) {
        const double d = (double) got[i] - ref[i];
        num += d * d, den += ref[i] * ref[i];
    }
    return std::sqrt(num / den);
}

// `rows` of a matrix of `m`, dequantized on the device
std::vector<float> dequantized(const Mat& m, int64_t rows) {
    float* d = dev_alloc<float>((size_t) rows * (size_t) m.K);
    bk::iq_dequant_f32(m.type, m.w, rows * m.K, d, g_stream);
    ck(cudaDeviceSynchronize(), "dequantize");
    auto v = host_copy(d, (size_t) rows * (size_t) m.K);
    cudaFree(d);
    return v;
}

// A decode window of kMmqRows rows or more runs on MMQ: the first row's bits are the same in a window of 8, 9, 12, 17 and 32 rows (the grid does not
// depend on the rows), and a row on MMQ is within Q8_1's rounding of the same row on native_mmvq.
std::pair<bool, double> window_bits(const Mat& m) {
    namespace kq = basalt::models::museglimmer::kq;
    const int64_t R = m.rows, K = m.K;
    const int widths[] = {8, 9, 12, 17, 32};
    std::mt19937 rng(23);
    std::normal_distribution<float> nd;
    std::vector<float> x((size_t) 32 * K);
    for (float& v : x) v = nd(rng);
    float* dx = up(x);
    float* y = zeros<float>((size_t) 32 * R);
    void* xq = nullptr;
    ck(cudaMalloc(&xq, mmq::q8_bytes(32, K)), "cudaMalloc xq");
    mmq::load(m.type, R);
    mmq::Context ctx;
    std::vector<int32_t> ids(32 + 512), bounds(33 * 2);
    for (size_t i = 0; i < ids.size(); ++i) ids[i] = (int32_t) i;
    for (int r = 0; r <= 32; ++r) bounds[(size_t) r * 2] = 0, bounds[(size_t) r * 2 + 1] = r;
    int32_t *dids = up(ids), *db = up(bounds);
    std::vector<float> first;
    bool same = true;
    for (int w : widths) {
        mmq::quantize(dx, nullptr, xq, m.type, K, K, w, g_stream);
        kq::mmq_product(ctx, m.type, m.w, R, K, xq, db + 2 * w, dids, w, y, R, g_stream);
        ck(cudaStreamSynchronize(g_stream), "window");
        const std::vector<float> row = host_copy(y, (size_t) R);
        if (first.empty()) first = row;
        else same = same && std::memcmp(first.data(), row.data(), (size_t) R * 4) == 0;
    }
    // the same row on native_mmvq
    void* q = nullptr;
    ck(cudaMalloc(&q, bk::native_q8_1_bytes((int) K, 1)), "cudaMalloc q8_1");
    bk::native_quantize_q8_1(dx, q, (int) K, 1, g_stream);
    bk::native_mmvq(m.type, m.w, q, y, (int) K, (int) R, 1, g_stream);
    ck(cudaStreamSynchronize(g_stream), "decode row");
    const std::vector<float> mv = host_copy(y, (size_t) R);
    double num = 0, den = 0;
    for (int64_t r = 0; r < R; ++r) num += (double) (mv[(size_t) r] - first[(size_t) r]) * (mv[(size_t) r] - first[(size_t) r]), den += (double) mv[(size_t) r] * mv[(size_t) r];
    cudaFree(dx), cudaFree(y), cudaFree(xq), cudaFree(q), cudaFree(dids), cudaFree(db);
    return {same, std::sqrt(num / den)};
}

void product_case(const std::string& name, const Mat& m, int64_t T) {
    const int64_t R = m.rows, K = m.K;
    std::mt19937 rng(11);
    std::normal_distribution<float> nd;
    std::vector<float> x((size_t) (T * K));
    for (size_t i = 0; i < x.size(); ++i) x[i] = nd(rng) * (0.5f + (float) (i / (size_t) K % 5));
    for (int64_t k = 0; k < K; k += 211) x[(size_t) (3 * K + k)] *= 30.0f;   // a row with outliers
    const std::vector<float> w = dequantized(m, R);
    std::vector<double> ref((size_t) (T * R));
    for (int64_t t = 0; t < T; ++t)
        for (int64_t r = 0; r < R; ++r) {
            double s = 0;
            for (int64_t k = 0; k < K; ++k) s += (double) w[(size_t) (r * K + k)] * x[(size_t) (t * K + k)];
            ref[(size_t) (t * R + r)] = s;
        }
    float* dx = dev_alloc<float>(x.size());
    ck(cudaMemcpy(dx, x.data(), x.size() * 4, cudaMemcpyHostToDevice), "cudaMemcpy H2D");
    float* y = dev_alloc<float>((size_t) (T * R));

    // decode: the rows rounded to Q8_1, native_mmvq
    void* q = nullptr;
    ck(cudaMalloc(&q, bk::native_q8_1_bytes((int) K, (int) T)), "cudaMalloc q8_1");
    bk::native_quantize_q8_1(dx, q, (int) K, (int) T, g_stream);
    bk::native_mmvq(m.type, m.w, q, y, (int) K, (int) R, (int) T, g_stream);
    ck(cudaDeviceSynchronize(), "decode");
    const std::vector<float> dec = host_copy(y, (size_t) (T * R));
    const double e_dec = rel_rms(dec, ref);

    // a row's bits whatever the window's other rows: the first row alone
    ck(cudaMemset(y, 0, (size_t) (T * R) * 4), "memset");
    bk::native_mmvq(m.type, m.w, q, y, (int) K, (int) R, 1, g_stream);
    ck(cudaDeviceSynchronize(), "decode one row");
    const std::vector<float> one = host_copy(y, (size_t) R);
    const bool same = std::memcmp(one.data(), dec.data(), (size_t) R * 4) == 0;

    // prompt: the rows quantized for MMQ, one product over all of them
    void* xq = nullptr;
    ck(cudaMalloc(&xq, mmq::q8_bytes(T, K)), "cudaMalloc xq");
    mmq::load(m.type, R);
    mmq::Context ctx;
    int32_t* ids = dev_alloc<int32_t>((size_t) (T + 512));
    mmq::iota(ids, T + 512, g_stream);
    int32_t* bounds = dev_alloc<int32_t>(2);
    const int32_t hb[2] = {0, (int32_t) T};
    ck(cudaMemcpy(bounds, hb, sizeof hb, cudaMemcpyHostToDevice), "bounds");
    mmq::quantize(dx, nullptr, xq, m.type, K, K, T, g_stream);
    mmq::Product p;
    p.w = m.w, p.type = m.type, p.w_rows = R, p.w_cols = K, p.expert_bytes = mmq::matrix_bytes(m.type, R, K), p.n = 1;
    p.xq = xq, p.bounds = bounds, p.ids = ids, p.total_rows = T, p.max_rows = T, p.dst = y, p.ld_dst = R;
    ctx.run(p, g_stream);
    ck(cudaDeviceSynchronize(), "prompt");
    const std::vector<float> pr = host_copy(y, (size_t) (T * R));
    const double e_pr = rel_rms(pr, ref);

    std::printf("%s: type %d, %lld x %lld, %lld rows: relative rms from the double sum: decode %.4f, prompt %.4f\n", name.c_str(), m.type,
                (long long) R, (long long) K, (long long) T, e_dec, e_pr);
    check(std::isfinite(e_dec) && e_dec < 0.02, name + ": the decode product within Q8_1's rounding of the sum");
    check(std::isfinite(e_pr) && e_pr < 0.02, name + ": the prompt product within Q8_1's rounding of the sum");
    check(same, name + ": a decode row's bits whatever the window's other rows");
    const auto wb = window_bits(m);
    check(wb.first && wb.second < 0.03, name + ": on MMQ a row's bits are the same in windows of 8 to 32 rows, and within " + std::to_string(wb.second).substr(0, 6) +
                                            " of the same row on native_mmvq");
    cudaFree(dx), cudaFree(y), cudaFree(q), cudaFree(xq), cudaFree(ids), cudaFree(bounds);
}

// Microbench: a matrix's decode product (native_mmvq on Q8_1 rows) and its prompt product (MMQ) at window widths, microseconds a call.
void bench_case(const std::string& name, const Mat& m) {
    const int64_t R = m.rows, K = m.K;
    const int widths[] = {1, 2, 4, 8, 16, 17, 32, 64};
    const int T = 64;
    float* dx = dev_alloc<float>((size_t) T * K);
    ck(cudaMemset(dx, 0, (size_t) T * K * 4), "memset");
    std::vector<float> h((size_t) T * K);
    std::mt19937 rng(5);
    std::normal_distribution<float> nd;
    for (float& v : h) v = nd(rng);
    ck(cudaMemcpy(dx, h.data(), h.size() * 4, cudaMemcpyHostToDevice), "H2D");
    float* y = dev_alloc<float>((size_t) T * R);
    void* q = nullptr;
    ck(cudaMalloc(&q, bk::native_q8_1_bytes((int) K, T)), "q8_1");
    void* xq = nullptr;
    ck(cudaMalloc(&xq, mmq::q8_bytes(T, K)), "xq");
    mmq::load(m.type, R);
    mmq::Context ctx;
    int32_t* ids = dev_alloc<int32_t>((size_t) T + 512);
    mmq::iota(ids, T + 512, g_stream);
    int32_t* bounds = dev_alloc<int32_t>(2);
    cudaEvent_t a, b;
    cudaEventCreate(&a), cudaEventCreate(&b);
    std::printf("%s (type %d, %lld x %lld): microseconds a call at 1 2 4 8 16 17 32 64 rows\n  decode:", name.c_str(), m.type, (long long) R, (long long) K);
    for (int w : widths) {
        bk::native_quantize_q8_1(dx, q, (int) K, w, g_stream);
        for (int i = 0; i < 3; ++i) bk::native_mmvq(m.type, m.w, q, y, (int) K, (int) R, w, g_stream);
        cudaEventRecord(a, g_stream);
        for (int i = 0; i < 20; ++i) bk::native_mmvq(m.type, m.w, q, y, (int) K, (int) R, w, g_stream);
        cudaEventRecord(b, g_stream);
        cudaEventSynchronize(b);
        float ms = 0;
        cudaEventElapsedTime(&ms, a, b);
        std::printf(" %7.1f", ms * 1000.0f / 20);
    }
    std::printf("\n  prompt:");
    for (int w : widths) {
        const int32_t hb[2] = {0, w};
        ck(cudaMemcpy(bounds, hb, sizeof hb, cudaMemcpyHostToDevice), "bounds");
        mmq::quantize(dx, nullptr, xq, m.type, K, K, w, g_stream);
        mmq::Product p;
        p.w = m.w, p.type = m.type, p.w_rows = R, p.w_cols = K, p.expert_bytes = mmq::matrix_bytes(m.type, R, K), p.n = 1;
        p.xq = xq, p.bounds = bounds, p.ids = ids, p.total_rows = w, p.max_rows = w, p.dst = y, p.ld_dst = R;
        for (int i = 0; i < 3; ++i) ctx.run(p, g_stream);
        cudaEventRecord(a, g_stream);
        for (int i = 0; i < 20; ++i) ctx.run(p, g_stream);
        cudaEventRecord(b, g_stream);
        cudaEventSynchronize(b);
        float ms = 0;
        cudaEventElapsedTime(&ms, a, b);
        std::printf(" %7.1f", ms * 1000.0f / 20);
    }
    std::printf("\n");
    cudaFree(dx), cudaFree(y), cudaFree(q), cudaFree(xq), cudaFree(ids), cudaFree(bounds);
}

}  // namespace

int main(int argc, char** argv) {
    std::setvbuf(stdout, nullptr, _IONBF, 0);
    ck(cudaStreamCreate(&g_stream), "cudaStreamCreate");
    const char* env = std::getenv("BASALT_MUSEGLIMMER_KQ_PACK");
    const std::string pack = argc > 1 ? argv[1] : env ? env : "";
    int devices = 0;
    if (pack.empty() || cudaGetDeviceCount(&devices) != cudaSuccess || devices == 0) {
        std::printf("skip: no pack that keeps a GGUF's types (argument or BASALT_MUSEGLIMMER_KQ_PACK) or no GPU\n");
        return 77;
    }
    const std::unique_ptr<model::ModelAdapter> a = models::museglimmer::make_adapter();
    model::LoadRequest req;
    req.paths = {pack};
    req.max_context = 1024;
    req.sessions = 1;
    model::Started started;
    if (const model::Result e = a->start(req, started); !e.ok()) {
        std::fprintf(stderr, "start: %s\n", e.message.c_str());
        return 1;
    }
    const auto& m = dynamic_cast<const models::museglimmer::MuseGlimmerModel&>(*started.model);
    if (!m.pack().kq) {
        std::printf("skip: not a pack that keeps a GGUF's types\n");
        return 77;
    }
    const auto& g = m.geo();
    // two matrices of every (type, rows, width) the pack holds
    std::map<std::tuple<int, int64_t, int64_t>, int> seen;
    const auto each = [&](const char* what, const Mat& w, int l) {
        int& n = seen[{w.type, w.rows, w.K}];
        if (n++ < 2) product_case(std::string(what) + " of layer " + std::to_string(l), w, 5);
    };
    for (int l = 0; l < g.n_layers; ++l) {
        const auto& w = m.layer(l);
        each("attn_q", w.attn_q, l), each("attn_gate", w.attn_gate, l), each("attn_k", w.attn_k, l), each("attn_v", w.attn_v, l);
        each("attn_output", w.o, l), each("ffn_gate", w.gate, l), each("ffn_up", w.up, l), each("ffn_down", w.down, l);
    }
    bench_case("ffn_gate of layer 0", m.layer(0).gate);
    bench_case("attn_q of layer 0", m.layer(0).attn_q);
    // the embedding: a few rows against the dequantization and the weightless norm
    {
        const Mat& em = m.embedding();
        const std::vector<int32_t> tok = {0, 1, 5, 200000, 202047};
        int32_t* dt = dev_alloc<int32_t>(tok.size());
        ck(cudaMemcpy(dt, tok.data(), tok.size() * 4, cudaMemcpyHostToDevice), "tokens");
        float* out = dev_alloc<float>(tok.size() * (size_t) g.n_embd);
        models::museglimmer::embed_tokens(m, dt, (int) tok.size(), out, g_stream, true);
        ck(cudaDeviceSynchronize(), "embed");
        const auto got = host_copy(out, tok.size() * (size_t) g.n_embd);
        const std::vector<float> all = dequantized(em, g.n_vocab);
        std::vector<double> ref(got.size());
        for (size_t i = 0; i < tok.size(); ++i) {
            double ss = 0;
            for (int k = 0; k < g.n_embd; ++k) ss += (double) all[(size_t) tok[i] * g.n_embd + k] * all[(size_t) tok[i] * g.n_embd + k];
            const double inv = 1.0 / std::sqrt(ss / g.n_embd + g.rms_eps);
            for (int k = 0; k < g.n_embd; ++k) ref[i * (size_t) g.n_embd + k] = all[(size_t) tok[i] * g.n_embd + k] * inv;
        }
        const double e = rel_rms(got, ref);
        std::printf("embedding (type %d): relative rms from the double sum %.2e\n", em.type, e);
        check(e < 1e-6, "the embedding's rows are the dequantization under the weightless norm");
        cudaFree(dt), cudaFree(out);
    }
    std::printf(g_failures ? "%d FAILED\n" : "all ok\n", g_failures);
    return g_failures ? 1 : 0;
}
