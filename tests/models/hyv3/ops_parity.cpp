// tests/models/hyv3/ops_parity.cpp - the hyv3 kernels against double CPU references at Hy-MT3's geometry: the 128-wide attention over an
// fp16, an int8 and an NVFP4 cache (32 heads over 4 KV heads), and the expert sum (8 experts a token). The two quantized caches are written by
// the shared `attn_qk_prepare` and read back by the hyv3 attention: the reference decodes the cache's bytes on the host with a decoder of its own, so
// a wrong layout or a wrong scale shows; a second check puts a whole window through writer and reader and compares it with the fp16 cache's answer.
#include "basalt/kernels/dense_ops.hpp"
#include "models/hyv3/kernels/ops.hpp"

#include <cuda_fp16.h>
#include <cuda_runtime.h>

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <random>
#include <vector>

using namespace basalt::models::hyv3;
namespace bk = basalt::kernels;

namespace {

int failures = 0;
std::mt19937 rng(7);
constexpr int NH = 32, NKV = 4, HD = 128;

std::vector<float> rnd(size_t n, float scale = 1.f) {
    std::normal_distribution<float> nd(0.f, scale);
    std::vector<float> v(n);
    for (auto& x : v) x = nd(rng);
    return v;
}

template <typename T>
T* dev_zero(size_t n) {
    T* d = nullptr;
    cudaMalloc((void**) &d, std::max<size_t>(n, 1) * sizeof(T));
    cudaMemset(d, 0, std::max<size_t>(n, 1) * sizeof(T));
    return d;
}

float* dev(const std::vector<float>& h) {
    float* d = nullptr;
    cudaMalloc((void**) &d, std::max<size_t>(h.size(), 1) * 4);
    cudaMemcpy(d, h.data(), h.size() * 4, cudaMemcpyHostToDevice);
    return d;
}

std::vector<float> host(const float* d, size_t n) {
    std::vector<float> h(n);
    cudaDeviceSynchronize();
    cudaMemcpy(h.data(), d, n * 4, cudaMemcpyDeviceToHost);
    return h;
}

template <typename T>
std::vector<T> host_raw(const void* d, size_t n) {
    std::vector<T> h(n);
    cudaDeviceSynchronize();
    cudaMemcpy(h.data(), d, n * sizeof(T), cudaMemcpyDeviceToHost);
    return h;
}

void report(const char* what, const std::vector<float>& got, const std::vector<double>& ref, double tol) {
    double num = 0, den = 0, mx = 0;
    for (size_t i = 0; i < ref.size(); ++i) {
        const double d = got[i] - ref[i];
        num += d * d;
        den += ref[i] * ref[i];
        mx = std::max(mx, std::fabs(d));
    }
    const double rel = std::sqrt(num / std::max(den, 1e-300));
    const bool ok = rel < tol && std::isfinite(rel);
    std::printf("%-52s rel %.2e  max abs %.2e  %s\n", what, rel, mx, ok ? "ok" : "FAIL");
    failures += !ok;
}

// ---- host decoders of the two quantized layouts (written apart from the kernels) ----
double e4m3(uint8_t b) {
    const int e = (b >> 3) & 15, m = b & 7;
    const double mag = e == 0 ? m / 8.0 * std::ldexp(1.0, -6) : (1.0 + m / 8.0) * std::ldexp(1.0, e - 7);
    return (b & 0x80) ? -mag : mag;
}

double e2m1(unsigned c) {
    static const double mags[8] = {0, .5, 1, 1.5, 2, 3, 4, 6};
    return (c & 8) ? -mags[c & 7] : mags[c & 7];
}

double h16(float x) { return (double) __half2float(__float2half(x)); }

struct Cache {
    bk::KvInt8 q8;
    uint16_t *kh = nullptr, *vh = nullptr;   // the fp16 cache
};

Cache make_cache(KvFormat f, int64_t cells) {
    Cache c;
    const size_t n = (size_t) cells * NKV;
    if (f == KvFormat::Fp16) {
        c.kh = dev_zero<uint16_t>(n * HD);
        c.vh = dev_zero<uint16_t>(n * HD);
    } else if (f == KvFormat::Int8) {
        c.q8.k = dev_zero<int8_t>(n * HD);
        c.q8.v = dev_zero<int8_t>(n * HD);
        c.q8.ks = dev_zero<uint16_t>(n * 2);
        c.q8.vs = dev_zero<uint16_t>(n * 2);
    } else {
        c.q8.k = reinterpret_cast<int8_t*>(dev_zero<uint8_t>(n * 64));
        c.q8.v = reinterpret_cast<int8_t*>(dev_zero<uint8_t>(n * 64));
        c.q8.ks = reinterpret_cast<uint16_t*>(dev_zero<uint8_t>(n * 8));
        c.q8.vs = reinterpret_cast<uint16_t*>(dev_zero<uint8_t>(n * 8));
        c.q8.fp4 = true;
    }
    return c;
}

KvCells cells_of(KvFormat f, const Cache& c) {
    return f == KvFormat::Fp16 ? KvCells{c.kh, c.vh, nullptr, nullptr} : KvCells{c.q8.k, c.q8.v, c.q8.ks, c.q8.vs};
}

// the cell (cell, kv head) row of K or V as the host decodes it from the cache's bytes
std::vector<double> decode_row(KvFormat f, const Cache& c, bool is_v, int64_t cell, int kv) {
    const size_t row = (size_t) cell * NKV + kv;
    std::vector<double> out(HD);
    if (f == KvFormat::Fp16) {
        const auto h = host_raw<uint16_t>((is_v ? c.vh : c.kh) + row * HD, HD);
        for (int i = 0; i < HD; ++i) out[(size_t) i] = __half2float(__ushort_as_half(h[(size_t) i]));
    } else if (f == KvFormat::Int8) {
        const auto codes = host_raw<int8_t>((is_v ? c.q8.v : c.q8.k) + row * HD, HD);
        const auto sc = host_raw<uint16_t>((is_v ? c.q8.vs : c.q8.ks) + row * 2, 2);
        for (int i = 0; i < HD; ++i) out[(size_t) i] = codes[(size_t) i] * (double) __half2float(__ushort_as_half(sc[(size_t) (i / 64)]));
    } else {
        const auto codes = host_raw<uint8_t>(reinterpret_cast<const uint8_t*>(is_v ? c.q8.v : c.q8.k) + row * 64, 64);
        const auto sc = host_raw<uint8_t>(reinterpret_cast<const uint8_t*>(is_v ? c.q8.vs : c.q8.ks) + row * 8, 8);
        for (int i = 0; i < HD; ++i) {
            const uint8_t b = codes[(size_t) (i / 2)];
            out[(size_t) i] = e2m1((i & 1) ? (b >> 4) : (b & 15u)) * e4m3(sc[(size_t) (i / 16)]);
        }
    }
    return out;
}

// double attention over rows the host decoded; q rows [T][NH][HD]
std::vector<double> attend(KvFormat f, const Cache& c, const std::vector<float>& q, int64_t pos0, int T) {
    std::vector<double> ref((size_t) T * NH * HD);
    for (int kv = 0; kv < NKV; ++kv) {
        std::vector<std::vector<double>> K, V;
        for (int64_t cell = 0; cell < pos0 + T; ++cell) {
            K.push_back(decode_row(f, c, false, cell, kv));
            V.push_back(decode_row(f, c, true, cell, kv));
        }
        for (int t = 0; t < T; ++t)
            for (int h = kv * (NH / NKV); h < (kv + 1) * (NH / NKV); ++h) {
                const int64_t n = pos0 + t + 1;
                std::vector<double> s((size_t) n);
                double m = -1e300;
                for (int64_t cell = 0; cell < n; ++cell) {
                    double d = 0;
                    for (int i = 0; i < HD; ++i) d += q[((size_t) t * NH + h) * HD + i] * K[(size_t) cell][(size_t) i];
                    s[(size_t) cell] = d / std::sqrt((double) HD);
                    m = std::max(m, s[(size_t) cell]);
                }
                double l = 0;
                for (auto& x : s) l += (x = std::exp(x - m));
                for (int i = 0; i < HD; ++i) {
                    double o = 0;
                    for (int64_t cell = 0; cell < n; ++cell) o += s[(size_t) cell] * V[(size_t) cell][(size_t) i];
                    ref[((size_t) t * NH + h) * HD + i] = o / l;
                }
            }
    }
    return ref;
}

struct Window {
    std::vector<float> q_out;   // the prepared queries of every row (rotated for NVFP4)
    float* d_out = nullptr;
    Cache cache;
};

// every row of `n` goes through the shared writer into a cache of `f`; the last `T` rows are then attended over their cells
Window run(KvFormat f, const std::vector<float>& q, const std::vector<float>& k, const std::vector<float>& v, int n, int T) {
    Window w;
    w.cache = make_cache(f, n);
    std::vector<float> ones(HD, 1.0f);
    std::vector<int32_t> pos((size_t) n * 3);
    for (int t = 0; t < n; ++t) pos[(size_t) t * 3] = pos[(size_t) t * 3 + 1] = pos[(size_t) t * 3 + 2] = t;
    int32_t* dpos = nullptr;
    cudaMalloc((void**) &dpos, pos.size() * 4);
    cudaMemcpy(dpos, pos.data(), pos.size() * 4, cudaMemcpyHostToDevice);
    float *dq = dev(q), *dk = dev(k), *dv = dev(v), *dn = dev(ones), *dqo = dev_zero<float>((size_t) n * NH * HD);
    bk::RopeSpec rope;
    rope.rot = HD;
    rope.theta = 10000.0f;
    bk::attn_qk_prepare(dq, dk, dv, dn, dn, 1e-5f, rope, dpos, n, NH, NKV, dqo, w.cache.kh, w.cache.vh, 0, nullptr, HD, /*gated=*/false, 0, nullptr, w.cache.q8);
    cudaDeviceSynchronize();
    w.q_out = host(dqo, (size_t) n * NH * HD);
    w.d_out = dev_zero<float>((size_t) T * NH * HD);
    attn128(dqo + (size_t) (n - T) * NH * HD, cells_of(f, w.cache), f, w.d_out, n - T, T, NH, NKV, nullptr);
    for (void* p : {(void*) dq, (void*) dk, (void*) dv, (void*) dn, (void*) dqo, (void*) dpos}) cudaFree(p);
    return w;
}

void check_attn() {
    const int n = 43, T = 3;
    const auto q = rnd((size_t) n * NH * HD), k = rnd((size_t) n * NKV * HD), v = rnd((size_t) n * NKV * HD);
    std::vector<float> base_out;
    for (KvFormat f : {KvFormat::Fp16, KvFormat::Int8, KvFormat::Nvfp4}) {
        Window w = run(f, q, k, v, n, T);
        const std::vector<float> qrows(w.q_out.begin() + (size_t) (n - T) * NH * HD, w.q_out.end());
        const auto ref = attend(f, w.cache, qrows, n - T, T);
        const char* name = f == KvFormat::Fp16 ? "attn128 fp16 cache, 38..40 cells" : f == KvFormat::Int8 ? "attn128 int8 cache read as decoded on the host"
                                                                                                         : "attn128 NVFP4 cache read as decoded on the host";
        const auto got = host(w.d_out, ref.size());
        report(name, got, ref, 2e-4);
        if (f == KvFormat::Fp16) {
            base_out = got;
        } else {   // the whole chain against what the fp16 cache answers: the rotation and the rounding together
            std::vector<double> base(base_out.begin(), base_out.end());
            report(f == KvFormat::Int8 ? "attn128 int8 against the fp16 cache" : "attn128 NVFP4 against the fp16 cache", got, base, f == KvFormat::Int8 ? 3e-2 : 0.25);
        }
    }
}

void check_sum() {
    const int nt = 4, K = 8, n = 2048;
    std::vector<std::vector<float>> rows((size_t) nt * K);
    std::vector<float*> drows;
    RowPtrs rp{};
    for (int r = 0; r < nt * K; ++r) {
        rows[(size_t) r] = rnd(n);
        drows.push_back(dev(rows[(size_t) r]));
        rp.p[r] = drows.back();
    }
    auto w = rnd((size_t) nt * K, 0.3f);
    float *dw = dev(w), *dout = dev_zero<float>((size_t) nt * n);
    weighted_sum_block(rp, dw, nt, K, n, dout, nullptr);
    std::vector<double> ref((size_t) nt * n, 0.0);
    for (int t = 0; t < nt; ++t)
        for (int k = 0; k < K; ++k)
            for (int i = 0; i < n; ++i) ref[(size_t) t * n + i] += (double) w[(size_t) t * K + k] * rows[(size_t) t * K + k][(size_t) i];
    report("weighted_sum_block 4 tokens x 8 experts", host(dout, ref.size()), ref, 1e-6);
    for (float* p : drows) cudaFree(p);
    cudaFree(dw);
    cudaFree(dout);
}

}  // namespace

int main() {
    check_attn();
    check_sum();
    const cudaError_t e = cudaGetLastError();
    if (e != cudaSuccess) {
        std::printf("cuda: %s  FAIL\n", cudaGetErrorString(e));
        ++failures;
    }
    std::printf("hyv3_ops_parity: %d failures\n", failures);
    return failures ? 1 : 0;
}
