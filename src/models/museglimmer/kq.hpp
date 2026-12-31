// src/models/museglimmer/kq.hpp - a pack that keeps a GGUF's own types (tools/convert/gguf_museglimmer.py): every text
// matrix is a ggml block type of its own, unstacked, read by the shared decode products (native_mmvq) and the prompt's MMQ
// products. text_formats.txt names the types; type_ok is what the kernels take.
#pragma once

#include <cstdint>

namespace basalt::prefill::mmq {
class Context;
}

namespace basalt::models::museglimmer::kq {

/// The engine reads a text matrix of this ggml type: both a decode product and a prompt product exist for it.
bool type_ok(int type);
/// Bytes of a matrix of `rows` rows of `K` values in `type` (0: K is not whole blocks).
uint64_t bytes(int type, int64_t rows, int64_t K);

/// A decode window of fewer rows than this runs its products on `native_mmvq` (a row's bits do not depend on the window's other rows);
/// a window of this many rows or more runs them on MMQ, whose int8 tensor-core tiles read the weights once for all the rows. A window
/// of up to kMmqMaxRows rows launches the same grid whatever its rows, so a row's bits are the same in every such window.
constexpr int kMmqRows = 4, kMmqMaxRows = 32;
/// `dst` [rows][ld] = the matrix (`type`, `w_rows` x K, at `w`) times `rows` input rows quantized for MMQ in `xq`. `bounds` is the device
/// pair {0, rows}, `ids` an identity table of at least rows + 512 entries.
void mmq_product(prefill::mmq::Context& ctx, int type, const void* w, int64_t w_rows, int64_t K, const void* xq, const int32_t* bounds,
                 const int32_t* ids, int rows, float* dst, int64_t ld, void* stream);

}  // namespace basalt::models::museglimmer::kq
