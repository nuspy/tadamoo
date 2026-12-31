// src/embed/qwen3_ops.cu - see qwen3_ops.hpp.
#include "embed/qwen3_ops.hpp"

#include <cmath>

namespace basalt::embed {
namespace {

__device__ __forceinline__ float bf(float x) { return __bfloat162float(__float2bfloat16_rn(x)); }

__device__ float block_sum(float v) {
    __shared__ float part[32];
    for (int o = 16; o > 0; o >>= 1) v += __shfl_xor_sync(0xffffffffu, v, o);
    const int warp = threadIdx.x >> 5, lane = threadIdx.x & 31;
    __syncthreads();
    if (lane == 0) part[warp] = v;
    __syncthreads();
    const int n = (blockDim.x + 31) >> 5;
    v = lane < n ? part[lane] : 0.f;
    for (int o = 16; o > 0; o >>= 1) v += __shfl_xor_sync(0xffffffffu, v, o);
    return v;
}

__global__ void gather_kernel(const __nv_bfloat16* __restrict__ table, const int32_t* __restrict__ tok, int E, float* __restrict__ x) {
    const size_t row = (size_t) tok[blockIdx.x] * E;
    for (int e = threadIdx.x; e < E; e += blockDim.x) x[(size_t) blockIdx.x * E + e] = __bfloat162float(table[row + e]);
}

__global__ void rms_kernel(const float* __restrict__ x, const float* __restrict__ w, int E, float eps, __nv_bfloat16* __restrict__ out_bf16,
                           float* __restrict__ out32) {
    const float* row = x + (size_t) blockIdx.x * E;
    float ss = 0.f;
    for (int e = threadIdx.x; e < E; e += blockDim.x) ss += row[e] * row[e];
    const float inv = rsqrtf(block_sum(ss) / (float) E + eps);
    for (int e = threadIdx.x; e < E; e += blockDim.x) {
        const float y = bf(bf(row[e] * inv) * w[e]);
        if (out_bf16) out_bf16[(size_t) blockIdx.x * E + e] = __float2bfloat16_rn(y);
        else out32[(size_t) blockIdx.x * E + e] = y;
    }
}

__global__ void round_kernel(float* __restrict__ x, size_t n) {
    for (size_t i = (size_t) blockIdx.x * blockDim.x + threadIdx.x; i < n; i += (size_t) gridDim.x * blockDim.x) x[i] = bf(x[i]);
}

// A block per (token, head): the heads of q (n_head), then of k (n_kv), then of v (n_kv); one thread a value (hd = 128).
__global__ void __launch_bounds__(128) qk_kernel(const float* __restrict__ q, const float* __restrict__ k, const float* __restrict__ v,
                                                 const float* __restrict__ qn, const float* __restrict__ kn, const int32_t* __restrict__ pos,
                                                 int n_head, int n_kv, float eps, float theta, __nv_bfloat16* __restrict__ qb,
                                                 __nv_bfloat16* __restrict__ kb, __nv_bfloat16* __restrict__ vb) {
    constexpr int HD = 128;
    const int t = blockIdx.x, h = blockIdx.y, d = threadIdx.x;
    __shared__ float row[HD];
    if (h >= n_head + n_kv) {   // v: the projection rounded
        const int g = h - n_head - n_kv;
        const size_t at = ((size_t) t * n_kv + g) * HD + d;
        vb[at] = __float2bfloat16_rn(v[at]);
        return;
    }
    const bool is_q = h < n_head;
    const size_t at = ((size_t) t * (is_q ? n_head : n_kv) + (is_q ? h : h - n_head)) * HD + d;
    const float x = bf((is_q ? q : k)[at]);
    const float inv = rsqrtf(block_sum(x * x) / (float) HD + eps);
    const float y = bf(((is_q ? qn : kn)[d]) * bf(x * inv));
    row[d] = y;
    __syncthreads();
    // rotate-half with cos and sin rounded to bf16, every product and the sum rounded to bf16
    const int j = d & 63;
    const float freq = (float) pos[t] * powf(theta, -2.0f * (float) j / (float) HD);
    const float c = bf(cosf(freq)), s = bf(sinf(freq));
    const float rot = d < 64 ? -row[d + 64] : row[d - 64];
    const float o = bf(bf(y * c) + bf(rot * s));
    (is_q ? qb : kb)[at] = __float2bfloat16_rn(o);
}

constexpr int kHd = 128, kWarps = 8;

__global__ void __launch_bounds__(kWarps * 32) attn_kernel(const __nv_bfloat16* __restrict__ qb, const __nv_bfloat16* __restrict__ kb,
                                                           const __nv_bfloat16* __restrict__ vb, const int32_t* __restrict__ first, int n_head,
                                                           int n_kv, __nv_bfloat16* __restrict__ out) {
    const int h = blockIdx.x, t = blockIdx.y;
    const int warp = threadIdx.x >> 5, lane = threadIdx.x & 31;
    const int kvh = h / (n_head / n_kv);
    const int c0 = first[t];
    const __nv_bfloat16* qr = qb + ((size_t) t * n_head + h) * kHd;
    const float scale = rsqrtf((float) kHd);
    float qv[4];
#pragma unroll
    for (int j = 0; j < 4; ++j) qv[j] = __bfloat162float(qr[lane * 4 + j]) * scale;
    float m = -INFINITY, l = 0.f, acc[4] = {0.f, 0.f, 0.f, 0.f};
    for (int c = c0 + warp; c <= t; c += kWarps) {
        const size_t row = ((size_t) c * n_kv + kvh) * kHd + lane * 4;
        float kk[4], vv[4];
#pragma unroll
        for (int j = 0; j < 4; ++j) {
            kk[j] = __bfloat162float(kb[row + j]);
            vv[j] = __bfloat162float(vb[row + j]);
        }
        float dot = 0.f;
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
    __shared__ float sm[kWarps], sl[kWarps], sacc[kWarps][kHd];
    if (lane == 0) {
        sm[warp] = m;
        sl[warp] = l;
    }
#pragma unroll
    for (int j = 0; j < 4; ++j) sacc[warp][lane * 4 + j] = acc[j];
    __syncthreads();
    if (threadIdx.x < kHd) {
        float mm = -INFINITY;
        for (int w = 0; w < kWarps; ++w) mm = fmaxf(mm, sm[w]);
        float ll = 0.f, a = 0.f;
        for (int w = 0; w < kWarps; ++w) {
            if (sl[w] == 0.f) continue;
            const float f = __expf(sm[w] - mm);
            ll = fmaf(sl[w], f, ll);
            a = fmaf(sacc[w][threadIdx.x], f, a);
        }
        out[((size_t) t * n_head + h) * kHd + threadIdx.x] = __float2bfloat16_rn(a / ll);
    }
}

__global__ void add_kernel(float* __restrict__ x, const float* __restrict__ c, size_t n) {
    for (size_t i = (size_t) blockIdx.x * blockDim.x + threadIdx.x; i < n; i += (size_t) gridDim.x * blockDim.x) x[i] = bf(x[i] + bf(c[i]));
}

__global__ void silu_kernel(const float* __restrict__ g, const float* __restrict__ u, size_t n, __nv_bfloat16* __restrict__ h) {
    for (size_t i = (size_t) blockIdx.x * blockDim.x + threadIdx.x; i < n; i += (size_t) gridDim.x * blockDim.x) {
        const float gv = bf(g[i]);
        const float act = bf(gv / (1.0f + expf(-gv)));
        h[i] = __float2bfloat16_rn(bf(act * bf(u[i])));
    }
}

__global__ void head_kernel(const float* __restrict__ h, const __nv_bfloat16* __restrict__ table, const int32_t* __restrict__ rows, int n_rows,
                            int E, float* __restrict__ out) {
    const int i = blockIdx.x, j = blockIdx.y;
    const float* hr = h + (size_t) i * E;
    const __nv_bfloat16* tr = table + (size_t) rows[j] * E;
    float s = 0.f;
    for (int e = threadIdx.x; e < E; e += blockDim.x) s = fmaf(hr[e], __bfloat162float(tr[e]), s);
    s = block_sum(s);
    if (threadIdx.x == 0) out[(size_t) i * n_rows + j] = bf(s);
}

unsigned grid_for(size_t n) { return (unsigned) ((n + 255) / 256 < 4096 ? (n + 255) / 256 : 4096); }

}  // namespace

void gather_rows(const __nv_bfloat16* table, const int32_t* tok, int T, int E, float* x, cudaStream_t stream) {
    if (T > 0) gather_kernel<<<T, 256, 0, stream>>>(table, tok, E, x);
}

void rms_norm(const float* x, const float* w, int T, int E, float eps, __nv_bfloat16* out_bf16, float* out32, cudaStream_t stream) {
    if (T > 0) rms_kernel<<<T, 256, 0, stream>>>(x, w, E, eps, out_bf16, out32);
}

void round_bf16(float* x, size_t n, cudaStream_t stream) {
    if (n) round_kernel<<<grid_for(n), 256, 0, stream>>>(x, n);
}

void qk_prepare(const float* q, const float* k, const float* v, const float* q_norm, const float* k_norm, const int32_t* pos, int T, int n_head,
                int n_kv, int hd, float eps, float rope_theta, __nv_bfloat16* qb, __nv_bfloat16* kb, __nv_bfloat16* vb, cudaStream_t stream) {
    if (T <= 0 || hd != 128) return;
    qk_kernel<<<dim3((unsigned) T, (unsigned) (n_head + 2 * n_kv)), 128, 0, stream>>>(q, k, v, q_norm, k_norm, pos, n_head, n_kv, eps, rope_theta, qb,
                                                                                     kb, vb);
}

void attention(const __nv_bfloat16* qb, const __nv_bfloat16* kb, const __nv_bfloat16* vb, const int32_t* first, int T, int n_head, int n_kv,
               __nv_bfloat16* out, cudaStream_t stream) {
    if (T > 0) attn_kernel<<<dim3((unsigned) n_head, (unsigned) T), kWarps * 32, 0, stream>>>(qb, kb, vb, first, n_head, n_kv, out);
}

void add_residual(float* x, const float* c, size_t n, cudaStream_t stream) {
    if (n) add_kernel<<<grid_for(n), 256, 0, stream>>>(x, c, n);
}

void silu_mul(const float* g, const float* u, size_t n, __nv_bfloat16* h, cudaStream_t stream) {
    if (n) silu_kernel<<<grid_for(n), 256, 0, stream>>>(g, u, n, h);
}

void head_rows(const float* h, const __nv_bfloat16* table, const int32_t* rows, int n, int n_rows, int E, float* out, cudaStream_t stream) {
    if (n > 0 && n_rows > 0) head_kernel<<<dim3((unsigned) n, (unsigned) n_rows), 256, 0, stream>>>(h, table, rows, n_rows, E, out);
}

}  // namespace basalt::embed
