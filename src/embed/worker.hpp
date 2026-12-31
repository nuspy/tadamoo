// src/embed/worker.hpp - the embedding worker of the knowledge archives, run by the engine's own models: the protocol of
// tadamoo/rag/embed_worker.py (one JSON command a line on the input, one JSON answer a line on the output, a closed input ends
// it) over qwen3dense packs (embed::Qwen3). Commands: load, embed, rerank, unload, ping, quit; a long embed or rerank prints
// progress events. The texts are NFC-normalized by the caller, as the models' tokenizers' normalizer says.
#pragma once

#include <cstdio>
#include <string>
#include <vector>

namespace basalt::embed {

/// The vectors L2-normalized (cut to `dim` first, then normalized again) and the file forms they leave in: float16 values as base64
/// or as a .npy file.
std::string base64(const unsigned char* data, size_t n);
uint16_t to_half(float v);
bool write_npy_f16(const std::string& path, const std::vector<uint16_t>& values, size_t rows, size_t cols, std::string& err);

/// Serves the commands of `in` until it closes or `quit`; answers go to `out`. The exit code.
int run_worker(std::FILE* in, std::FILE* out);

}  // namespace basalt::embed
