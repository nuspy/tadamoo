// src/models/museglimmer/kq.hpp - a pack that keeps a GGUF's own types (tools/convert/gguf_museglimmer.py): every text
// matrix is a ggml block type of its own, unstacked, read by the shared decode products (native_mmvq) and the prompt's MMQ
// products. text_formats.txt names the types; type_ok is what the kernels take.
#pragma once

#include <cstdint>

namespace basalt::models::museglimmer::kq {

/// The engine reads a text matrix of this ggml type: both a decode product and a prompt product exist for it.
bool type_ok(int type);
/// Bytes of a matrix of `rows` rows of `K` values in `type` (0: K is not whole blocks).
uint64_t bytes(int type, int64_t rows, int64_t K);

}  // namespace basalt::models::museglimmer::kq
