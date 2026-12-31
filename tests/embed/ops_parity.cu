// tests/embed/ops_parity.cu - the Qwen3 embedding kernels against plain host references (GPU, synthetic): every reference rounds
// to bf16 where the kernel does, so the two agree up to the order of a sum (a value that falls on the other side of a
// bf16 rounding is one unit of its last place). Prints the attention's time at a typical batch (the microbench line).
#include "embed/qwen3_ops.hpp"

#include <cuda_bf16.h>
#include <cuda_runtime.h>

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <random>
#include <vector>

using namespace basalt::embed;

namespace {
int g_failures = 0;
void check(bool ok, const char* what) {
    std::printf("%s %s\n", ok ? "ok  " : "FAIL", what);
    if (!ok) ++g_failures;
}
void ck(cudaError_t e, const char* what) {
    if (e != cudaSuccess) {
        std::fprintf(stderr, "%s: %s\n", what, cudaGetErrorString(e));
        std::exit(1);
    }
}
float bf(float x) { return __bfloat162float(__float2bfloat16_rn(x)); }
template <class T> T* up(const std::vector<T>& v) {
    T* d = nullptr;
    ck(cudaMalloc(&d, std::max<size_t>(1, v.size()) * sizeof(T)), "cudaMalloc");
    ck(cudaMemcpy(d, v.data(), v.size() * sizeof(T), cudaMemcpyHostToDevice), "H2D");
    return d;
}
template <class T> std::vector<T> down(const T* d, size_t n) {
    std::vector<T> v(n);
    ck(cudaMemcpy(v.data(), d, n * sizeof(T), cudaMemcpyDeviceToHost), "D2H");
    return v;
}
template <class T> T* zeros(size_t n) {
    T* d = nullptr;
    ck(cudaMalloc(&d, n * sizeof(T)), "cudaMalloc");
    ck(cudaMemset(d, 0, n * sizeof(T)), "memset");
    return d;
}
std::vector<float> noise(size_t n, float scale, unsigned seed, bool round = true) {
    std::mt19937 g(seed);
    std::normal_distribution<float> nd;
    std::vector<float> v(n);
    for (float& x : v) x = round ? bf(nd(g) * scale) : nd(g) * scale;
    return v;
}
std::vector<float> widen(const std::vector<__nv_bfloat16>& v) {
    std::vector<float> o(v.size());
    for (size_t i = 0; i < v.size(); ++i) o[i] = __bfloat162float(v[i]);
    return o;
}
// the share of values off by more than `tol` of their size plus `floor`
double off_share(const std::vector<float>& got, const std::vector<float>& ref, double tol, double floor) {
    size_t bad = 0;
    for (size_t i = 0; i < ref.size(); ++i)
        if (std::fabs((double) got[i] - ref[i]) > tol * std::fabs((double) ref[i]) + floor) ++bad;
    return (double) bad / (double) ref.size();
}
}  // namespace

int main() {
    int dev = 0;
    if (cudaGetDeviceCount(&dev) != cudaSuccess || dev == 0) {
        std::printf("skip: no GPU\n");
        return 77;
    }
    cudaStream_t s;
    ck(cudaStreamCreate(&s), "stream");
    // rms_norm: y = bf16(bf16(x * rsqrt(mean(x^2) + eps)) * w)
    {
        const int T = 37, E = 1024;
        const float eps = 1e-6f;
        const auto x = noise((size_t) T * E, 3.0f, 1), w = noise(E, 1.0f, 2);
        std::vector<float> ref((size_t) T * E);
        for (int t = 0; t < T; ++t) {
            double ss = 0;
            for (int e = 0; e < E; ++e) ss += (double) x[(size_t) t * E + e] * x[(size_t) t * E + e];
            const float inv = (float) (1.0 / std::sqrt(ss / E + eps));
            for (int e = 0; e < E; ++e) ref[(size_t) t * E + e] = bf(bf(x[(size_t) t * E + e] * inv) * w[e]);
        }
        float *dx = up(x), *dw = up(w);
        __nv_bfloat16* y = zeros<__nv_bfloat16>(ref.size());
        float* y32 = zeros<float>(ref.size());
        rms_norm(dx, dw, T, E, eps, y, nullptr, s);
        rms_norm(dx, dw, T, E, eps, nullptr, y32, s);
        ck(cudaStreamSynchronize(s), "rms_norm");
        check(off_share(widen(down(y, ref.size())), ref, 0.0079, 1e-6) < 0.01 && off_share(down(y32, ref.size()), ref, 0.0079, 1e-6) < 0.01,
              "rms_norm: the rows' norm, rounded twice, within one bf16 step but for a sum's order");
    }
    // head_rows: the logits of chosen rows, rounded to bf16
    {
        const int n = 5, E = 640, V = 50, R = 3;
        const auto h = noise((size_t) n * E, 1.0f, 3), tab = noise((size_t) V * E, 0.5f, 4);
        std::vector<__nv_bfloat16> tb(tab.size());
        for (size_t i = 0; i < tab.size(); ++i) tb[i] = __float2bfloat16_rn(tab[i]);
        const std::vector<int32_t> rows = {7, 49, 0};
        std::vector<float> ref((size_t) n * R);
        for (int i = 0; i < n; ++i)
            for (int j = 0; j < R; ++j) {
                double a = 0;
                for (int e = 0; e < E; ++e) a += (double) h[(size_t) i * E + e] * tab[(size_t) rows[j] * E + e];
                ref[(size_t) i * R + j] = bf((float) a);
            }
        float* dh = up(h);
        float* out = zeros<float>(ref.size());
        __nv_bfloat16* dt = up(tb);
        int32_t* dr = up(rows);
        head_rows(dh, dt, dr, n, R, E, out, s);
        ck(cudaStreamSynchronize(s), "head_rows");
        check(off_share(down(out, ref.size()), ref, 0.0079, 1e-3) < 0.01, "head_rows: a head row's logit, rounded to bf16");
    }
    // silu_mul and add_residual
    {
        const size_t n = 100000;
        const auto g = noise(n, 2.0f, 3), u = noise(n, 2.0f, 4), x = noise(n, 4.0f, 5), c = noise(n, 1.0f, 6, false);
        std::vector<float> rs(n), ra(n);
        for (size_t i = 0; i < n; ++i) {
            rs[i] = bf(bf(g[i] / (1.0f + std::exp(-g[i]))) * u[i]);
            ra[i] = bf(x[i] + bf(c[i]));
        }
        float *dg = up(g), *du = up(u), *dx = up(x), *dc = up(c);
        __nv_bfloat16* h = zeros<__nv_bfloat16>(n);
        silu_mul(dg, du, n, h, s);
        add_residual(dx, dc, n, s);
        ck(cudaStreamSynchronize(s), "silu");
        check(off_share(widen(down(h, n)), rs, 0.0079, 1e-6) < 0.001, "silu_mul: the gate's activation times the up rows, both rounded");
        check(off_share(down(dx, n), ra, 0.0079, 1e-6) < 0.001, "add_residual: the sum rounded to bf16");
    }
    // qk_prepare: the head's norm and the rotation at a position; attention over two sequences of different lengths
    {
        const int nh = 4, nkv = 2, hd = 128, lens[2] = {37, 61}, T = lens[0] + lens[1];
        const float eps = 1e-6f, theta = 1e6f;
        const auto q = noise((size_t) T * nh * hd, 2.0f, 11, false), k = noise((size_t) T * nkv * hd, 2.0f, 12, false),
                   v = noise((size_t) T * nkv * hd, 1.0f, 13, false);
        const auto qn = noise(hd, 1.0f, 14), kn = noise(hd, 1.0f, 15);
        std::vector<int32_t> pos(T), first(T);
        for (int t = 0; t < T; ++t) {
            const int start = t < lens[0] ? 0 : lens[0];
            pos[t] = t - start, first[t] = start;
        }
        const auto prep = [&](const std::vector<float>& src, const std::vector<float>& norm, int heads) {
            std::vector<float> out((size_t) T * heads * hd);
            for (int t = 0; t < T; ++t)
                for (int h = 0; h < heads; ++h) {
                    const float* r = &src[((size_t) t * heads + h) * hd];
                    double ss = 0;
                    float y[128];
                    for (int d = 0; d < hd; ++d) ss += (double) bf(r[d]) * bf(r[d]);
                    const float inv = (float) (1.0 / std::sqrt(ss / hd + eps));
                    for (int d = 0; d < hd; ++d) y[d] = bf(norm[d] * bf(bf(r[d]) * inv));
                    for (int d = 0; d < hd; ++d) {
                        const int j = d & 63;
                        const float f = (float) pos[t] * powf(theta, -2.0f * (float) j / (float) hd);
                        const float c = bf(cosf(f)), sn = bf(sinf(f)), rot = d < 64 ? -y[d + 64] : y[d - 64];
                        out[((size_t) t * heads + h) * hd + d] = bf(bf(y[d] * c) + bf(rot * sn));
                    }
                }
            return out;
        };
        const auto qr = prep(q, qn, nh), kr = prep(k, kn, nkv);
        std::vector<float> vr(v.size());
        for (size_t i = 0; i < v.size(); ++i) vr[i] = bf(v[i]);
        float *dq = up(q), *dk = up(k), *dv = up(v), *dqn = up(qn), *dkn = up(kn);
        int32_t *dp = up(pos), *df = up(first);
        __nv_bfloat16* qb = zeros<__nv_bfloat16>(qr.size());
        __nv_bfloat16* kb = zeros<__nv_bfloat16>(kr.size());
        __nv_bfloat16* vb = zeros<__nv_bfloat16>(vr.size());
        __nv_bfloat16* ao = zeros<__nv_bfloat16>((size_t) T * nh * hd);
        qk_prepare(dq, dk, dv, dqn, dkn, dp, T, nh, nkv, hd, eps, theta, qb, kb, vb, s);
        attention(qb, kb, vb, df, T, nh, nkv, ao, s);
        ck(cudaStreamSynchronize(s), "qk_prepare");
        const auto qh = widen(down(qb, qr.size())), kh = widen(down(kb, kr.size())), vh = widen(down(vb, vr.size()));
        check(off_share(qh, qr, 0.0079, 1e-3) < 0.01, "qk_prepare: q's head norm and rotation");
        check(off_share(kh, kr, 0.0079, 1e-3) < 0.01, "qk_prepare: k's head norm and rotation");
        check(off_share(vh, vr, 0.0, 1e-9) == 0.0, "qk_prepare: v rounded to bf16");
        // attention on the kernel's own q, k and v read back: a causal softmax in double, per sequence
        std::vector<float> aref((size_t) T * nh * hd);
        for (int t = 0; t < T; ++t)
            for (int h = 0; h < nh; ++h) {
                const int kvh = h / (nh / nkv);
                std::vector<double> sc;
                double mx = -1e300;
                for (int c = first[t]; c <= t; ++c) {
                    double a = 0;
                    for (int d = 0; d < hd; ++d) a += (double) qh[((size_t) t * nh + h) * hd + d] * kh[((size_t) c * nkv + kvh) * hd + d];
                    sc.push_back(a / std::sqrt((double) hd));
                    mx = std::max(mx, sc.back());
                }
                double den = 0;
                for (double& x : sc) den += (x = std::exp(x - mx));
                for (int d = 0; d < hd; ++d) {
                    double a = 0;
                    for (int c = first[t]; c <= t; ++c) a += sc[(size_t) (c - first[t])] * vh[((size_t) c * nkv + kvh) * hd + d];
                    aref[((size_t) t * nh + h) * hd + d] = bf((float) (a / den));
                }
            }
        check(off_share(widen(down(ao, aref.size())), aref, 0.0079, 2e-3) < 0.01, "attention: causal softmax per sequence, two sequences in one launch");
        // the microbench line: eight sequences of 1,000 tokens
        const int Tb = 8000, nhb = 32, nkvb = 8;
        __nv_bfloat16* bq = zeros<__nv_bfloat16>((size_t) Tb * nhb * 128);
        __nv_bfloat16* bk = zeros<__nv_bfloat16>((size_t) Tb * nkvb * 128);
        __nv_bfloat16* bv = zeros<__nv_bfloat16>((size_t) Tb * nkvb * 128);
        __nv_bfloat16* bo = zeros<__nv_bfloat16>((size_t) Tb * nhb * 128);
        std::vector<int32_t> fb(Tb);
        for (int t = 0; t < Tb; ++t) fb[t] = t / 1000 * 1000;
        int32_t* dfb = up(fb);
        cudaEvent_t a, b;
        cudaEventCreate(&a);
        cudaEventCreate(&b);
        attention(bq, bk, bv, dfb, Tb, nhb, nkvb, bo, s);
        cudaEventRecord(a, s);
        for (int i = 0; i < 5; ++i) attention(bq, bk, bv, dfb, Tb, nhb, nkvb, bo, s);
        cudaEventRecord(b, s);
        cudaEventSynchronize(b);
        float ms = 0;
        cudaEventElapsedTime(&ms, a, b);
        std::printf("attention: 8 sequences of 1,000 tokens, 32 heads over 8 key heads: %.2f ms a layer\n", ms / 5);
    }
    std::printf(g_failures ? "%d FAILED\n" : "all ok\n", g_failures);
    return g_failures ? 1 : 0;
}
