// src/embed/qwen3_ops.hpp - the kernels of a Qwen3 decoder run over whole sequences (embedding and reranking): the
// activations are fp32 holding bf16-rounded values where the reference rounds to bf16, so the sums and the roundings fall where
// the reference's do. Every pointer is device memory; `stream` orders the launches.
#pragma once

#include <cuda_bf16.h>
#include <cuda_runtime.h>

#include <cstdint>

namespace basalt::embed {

/// x[t] = float(table[tok[t]]) (rows of n_embd bf16 values).
void gather_rows(const __nv_bfloat16* table, const int32_t* tok, int T, int E, float* x, cudaStream_t stream);

/// The reference's RMSNorm over each row of x [T][E]: y = bf16(bf16(x * rsqrt(mean(x^2) + eps)) * w), w the weight's bf16
/// values widened to fp32. `out_bf16` null: the result stays fp32 in `out32` (the last layer's final norm).
void rms_norm(const float* x, const float* w, int T, int E, float eps, __nv_bfloat16* out_bf16, float* out32, cudaStream_t stream);

/// Rounds fp32 values to bf16, in place as fp32 (x = bf16(x)).
void round_bf16(float* x, size_t n, cudaStream_t stream);

/// The attention inputs of every token: q [T][n_head][hd] and k [T][n_kv][hd] (the projections' fp32 outputs, rounded to bf16
/// first) each take the head's RMSNorm (weights q_norm, k_norm [hd]) and the rotation by the token's position `pos[t]` (theta
/// rope_theta, rotate-half), v [T][n_kv][hd] is rounded to bf16. The three come out as bf16 in qb, kb, vb.
void qk_prepare(const float* q, const float* k, const float* v, const float* q_norm, const float* k_norm, const int32_t* pos, int T,
                int n_head, int n_kv, int hd, float eps, float rope_theta, __nv_bfloat16* qb, __nv_bfloat16* kb, __nv_bfloat16* vb,
                cudaStream_t stream);

/// Causal attention over ragged sequences: token t (position pos[t], its sequence starting at first[t]) of qb sees tokens
/// first[t] .. t of its KV head (head h reads KV head h / (n_head / n_kv)); softmax of q.k / sqrt(hd) in fp32; out [T][n_head][hd]
/// bf16. hd is 128.
void attention(const __nv_bfloat16* qb, const __nv_bfloat16* kb, const __nv_bfloat16* vb, const int32_t* first, int T, int n_head,
               int n_kv, __nv_bfloat16* out, cudaStream_t stream);

/// x = bf16(x + bf16(c)) over n values (the residual add of a projection's fp32 output).
void add_residual(float* x, const float* c, size_t n, cudaStream_t stream);

/// h = bf16(bf16(silu(bf16(g))) * bf16(u)) over n values, written as bf16.
void silu_mul(const float* g, const float* u, size_t n, __nv_bfloat16* h, cudaStream_t stream);

/// out[i] = bf16(sum over e of h[i][e] * table[row[j]][e]) for the rows row[0..n_rows) (a head's rows), h [n][E] fp32 holding
/// bf16 values, table bf16 [vocab][E]; out [n][n_rows].
void head_rows(const float* h, const __nv_bfloat16* table, const int32_t* rows, int n, int n_rows, int E, float* out, cudaStream_t stream);

}  // namespace basalt::embed
