// src/models/deepseek41/kernels/attn_index_qproj.cuh - the gemv of attn_index.cu over Q8_0 and Q5_K weights: the compressor's
// projections and the indexer's query projection, read from the blocks the model file publishes.
//
// Block arithmetic transcribed from dequantize_row_q8_0 / dequantize_row_q5_K of ggml (ggml-quants.c at the pinned
// llama.cpp, MIT License, Copyright (c) 2023-2026 The ggml authors): every weight is dequantized to fp32 as ggml does and
// multiplied by the fp32 activation, so no weight is rounded to a narrower type.
#pragma once

#include "attn_index_common.cuh"
#include "attn_index_window.cuh"

#include "basalt/models/deepseek41/attn_index.hpp"

#include <cuda_fp16.h>

namespace basalt::models::deepseek41 {
namespace {

__device__ __forceinline__ float qp_h2f(const uint8_t* p) {
    return __half2float(__ushort_as_half((uint16_t) (p[0] | (p[1] << 8))));
}

__device__ __forceinline__ void qp_scale_min(int j, const uint8_t* q, int& d, int& m) {
    if (j < 4) {
        d = q[j] & 63;
        m = q[j + 4] & 63;
    } else {
        d = (q[j + 4] & 0xF) | ((q[j - 4] >> 6) << 4);
        m = (q[j + 4] >> 4) | ((q[j] >> 6) << 4);
    }
}

// The 32 values of group `g` (32 consecutive values of the row) of a row of TYPE blocks.
template <int TYPE>
__device__ __forceinline__ void qp_group(const uint8_t* row, int g, float* w) {
    if constexpr (TYPE == kProjQ8_0) {   // 34 bytes: fp16 d, int8 qs[32]
        const uint8_t* b = row + (size_t) g * 34;
        const float d = qp_h2f(b);
#pragma unroll
        for (int j = 0; j < 32; ++j) w[j] = (float) (int8_t) b[2 + j] * d;
    } else {                             // Q5_K, 176 bytes: fp16 d, fp16 dmin, scales[12], qh[32], qs[128]
        const uint8_t* b = row + (size_t) (g / 8) * 176;
        const int gi = g % 8, j64 = gi / 2, hi = gi % 2;
        const float d = qp_h2f(b), dmin = qp_h2f(b + 2);
        int sc, m;
        qp_scale_min(gi, b + 4, sc, m);
        const float d1 = d * (float) sc, m1 = dmin * (float) m;
        const uint8_t* qh = b + 16;
        const uint8_t* ql = b + 48 + 32 * j64;
        const uint8_t u = (uint8_t) (1u << (2 * j64 + hi));
#pragma unroll
        for (int l = 0; l < 32; ++l) {
            const int nib = hi ? (ql[l] >> 4) : (ql[l] & 0xF);
            w[l] = d1 * (float) (nib + ((qh[l] & u) ? 16 : 0)) - m1;
        }
    }
}

// A warp per (output row, token), as gemv_bf16_kernel: lane l sums the 32-value groups l, l + 32, ... in order and the
// warp then sums the lanes, so a (row, token) pair has the same sum whichever warp computes it.
template <int TYPE>
__global__ void __launch_bounds__(32 * kGemvWarps)
gemv_q_kernel(const uint8_t* __restrict__ w, const float* __restrict__ x, int n_tokens, int in, int out,
              float* __restrict__ y) {
    const int g = blockIdx.x * kGemvWarps + (threadIdx.x >> 5);
    const int row = g / n_tokens;
    if (row >= out) return;
    const int t = g - row * n_tokens, lane = threadIdx.x & 31;
    const size_t row_bytes = TYPE == kProjQ8_0 ? (size_t) (in / 32) * 34 : (size_t) (in / 256) * 176;
    const uint8_t* wr = w + (size_t) row * row_bytes;
    const float* xt = x + (size_t) t * in;
    float acc = 0.f;
    for (int gi = lane; gi < in / 32; gi += 32) {
        float wf[32];
        qp_group<TYPE>(wr, gi, wf);
        const float4* xv = reinterpret_cast<const float4*>(xt + (size_t) gi * 32);
#pragma unroll
        for (int k = 0; k < 8; ++k) {
            const float4 a = xv[k];
            acc += wf[4 * k] * a.x + wf[4 * k + 1] * a.y + wf[4 * k + 2] * a.z + wf[4 * k + 3] * a.w;
        }
    }
    const float s = warp_sum(acc);
    if (lane == 0) y[(size_t) t * out + row] = s;
}

}  // namespace
}  // namespace basalt::models::deepseek41
