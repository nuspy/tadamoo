// src/models/hyv3/kernels/ops.cu - see ops.hpp.
//
// The attention is a block per (row, head): each warp walks its share of the cells with an online softmax over the 128
// values (four per lane), and the warps' partial sums are merged at the end.
#include "models/hyv3/kernels/ops.hpp"

#include "basalt/kernels/kv_fp4.cuh"

#include <cuda_fp16.h>
#include <cuda_runtime.h>

#include <cmath>
#include <cstring>

namespace basalt::models::hyv3 {
namespace {

constexpr int kHd = 128, kAttnWarps = 8;

// The four values a lane reads of one cell's K or V row (its dims lane * 4 .. lane * 4 + 3), decoded from the layer's format.
template <int F>
__device__ __forceinline__ void load4(const void* codes, const void* scales, int64_t row, int lane, float (&o)[4]) {
    if constexpr (F == 0) {
        const __half* r = static_cast<const __half*>(codes) + row * kHd + lane * 4;
#pragma unroll
        for (int j = 0; j < 4; ++j) o[j] = __half2float(r[j]);
    } else if constexpr (F == 1) {
        const int8_t* r = static_cast<const int8_t*>(codes) + row * kHd + lane * 4;
        const float s = __half2float(__ushort_as_half(static_cast<const uint16_t*>(scales)[row * 2 + (lane >> 4)]));
#pragma unroll
        for (int j = 0; j < 4; ++j) o[j] = (float) r[j] * s;
    } else {
        const uint8_t* r = static_cast<const uint8_t*>(codes) + row * (kHd / 2) + lane * 2;
        const float s = basalt::kernels::kv4_e4m3_value(static_cast<const uint8_t*>(scales)[row * (kHd / 16) + (lane >> 2)]) * 16384.0f;
        const uint32_t b0 = r[0], b1 = r[1];
        o[0] = basalt::kernels::kv4_e2m1_value14(b0 & 15u) * s;
        o[1] = basalt::kernels::kv4_e2m1_value14(b0 >> 4) * s;
        o[2] = basalt::kernels::kv4_e2m1_value14(b1 & 15u) * s;
        o[3] = basalt::kernels::kv4_e2m1_value14(b1 >> 4) * s;
    }
}

template <int F>
__global__ void __launch_bounds__(kAttnWarps * 32) k_attn128(const float* __restrict__ q, KvCells kv, float* __restrict__ out, int64_t pos0,
                                                             int n_head, int n_kv) {
    const int h = blockIdx.x, t = blockIdx.y;
    const int warp = threadIdx.x >> 5, lane = threadIdx.x & 31;
    const int kvh = h / (n_head / n_kv);
    const int64_t n_cells = pos0 + t + 1;
    const float* qr = q + ((size_t) t * n_head + h) * kHd;
    const float scale = rsqrtf((float) kHd);
    float qv[4];
#pragma unroll
    for (int j = 0; j < 4; ++j) qv[j] = qr[lane * 4 + j] * scale;
    float m = -INFINITY, l = 0.0f, acc[4] = {0.f, 0.f, 0.f, 0.f};
    for (int64_t c = warp; c < n_cells; c += kAttnWarps) {
        const int64_t row = c * n_kv + kvh;
        float kk[4], vv[4];
        load4<F>(kv.k, kv.ks, row, lane, kk);
        load4<F>(kv.v, kv.vs, row, lane, vv);
        float dot = 0.0f;
#pragma unroll
        for (int j = 0; j < 4; ++j) dot = fmaf(qv[j], kk[j], dot);
        for (int o = 16; o > 0; o >>= 1) dot += __shfl_xor_sync(0xffffffffu, dot, o);
        const float mn = fmaxf(m, dot);
        const float corr = __expf(m - mn), e = __expf(dot - mn);
#pragma unroll
        for (int j = 0; j < 4; ++j) acc[j] = fmaf(acc[j], corr, e * vv[j]);
        l = fmaf(l, corr, e);
        m = mn;
    }
    __shared__ float sm[kAttnWarps], sl[kAttnWarps], sacc[kAttnWarps][kHd];
    if (lane == 0) {
        sm[warp] = m;
        sl[warp] = l;
    }
#pragma unroll
    for (int j = 0; j < 4; ++j) sacc[warp][lane * 4 + j] = acc[j];
    __syncthreads();
    if (threadIdx.x < kHd) {
        float M = -INFINITY;
        for (int w = 0; w < kAttnWarps; ++w) M = fmaxf(M, sm[w]);
        float L = 0.0f, o = 0.0f;
        for (int w = 0; w < kAttnWarps; ++w) {
            if (sm[w] == -INFINITY) continue;   // a warp that saw no cell
            const float f = __expf(sm[w] - M);
            L = fmaf(sl[w], f, L);
            o = fmaf(sacc[w][threadIdx.x], f, o);
        }
        out[((size_t) t * n_head + h) * kHd + threadIdx.x] = o / L;
    }
}

__global__ void k_weighted_sum_block(RowPtrs r, const float* __restrict__ w, int K, int n, float* __restrict__ out) {
    const int i = blockIdx.x * blockDim.x + threadIdx.x;
    if (i >= n) return;
    const int t = blockIdx.y;
    float v[kMaxExpertsPerToken];
#pragma unroll
    for (int k = 0; k < kMaxExpertsPerToken; ++k) v[k] = k < K ? r.p[t * K + k][i] : 0.f;   // all loads in flight first
    float s = 0.f;
#pragma unroll
    for (int k = 0; k < kMaxExpertsPerToken; ++k)
        if (k < K) s = fmaf(w[(size_t) t * K + k], v[k], s);
    out[(size_t) t * n + i] = s;
}

struct PutWords {
    int w[kPlanWords];
};

__global__ void k_put_words(const PutWords s, int* __restrict__ dst, int n) {
    for (int i = threadIdx.x; i < n; i += blockDim.x) dst[i] = s.w[i];
}

}  // namespace

void attn128(const float* q, const KvCells& cells, KvFormat format, float* out, int64_t pos0, int T, int n_head, int n_kv, cudaStream_t stream) {
    if (T <= 0) return;
    const dim3 grid((unsigned) n_head, (unsigned) T);
    switch (format) {
        case KvFormat::Fp16: k_attn128<0><<<grid, kAttnWarps * 32, 0, stream>>>(q, cells, out, pos0, n_head, n_kv); break;
        case KvFormat::Int8: k_attn128<1><<<grid, kAttnWarps * 32, 0, stream>>>(q, cells, out, pos0, n_head, n_kv); break;
        case KvFormat::Nvfp4: k_attn128<2><<<grid, kAttnWarps * 32, 0, stream>>>(q, cells, out, pos0, n_head, n_kv); break;
    }
}

void weighted_sum_block(const RowPtrs& rows, const float* w, int n_tokens, int K, int n, float* out, cudaStream_t stream) {
    k_weighted_sum_block<<<dim3((unsigned) ((n + 255) / 256), (unsigned) n_tokens), 256, 0, stream>>>(rows, w, K, n, out);
}

void put_words(const void* src, void* dst, int n_words, cudaStream_t stream) {
    PutWords s;
    std::memcpy(s.w, src, (size_t) n_words * 4);
    k_put_words<<<1, 256, 0, stream>>>(s, (int*) dst, n_words);
}

}  // namespace basalt::models::hyv3
