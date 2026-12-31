// src/embed/qwen3.hpp - a Qwen3 decoder (the RAG's Qwen3-Embedding and Qwen3-Reranker, a qwen3dense pack) run over whole
// sequences on one card: the last token's final hidden state of each sequence, and the head's logits of chosen rows there.
// The weights are the checkpoint's BF16 and the activations round to bf16 where the reference rounds, so a sequence's vector
// is the reference's to bf16 noise (tools/convert/checkpoint_qwen3dense.py writes the pack).
#pragma once

#include <cstdint>
#include <memory>
#include <string>
#include <vector>

namespace basalt::embed {

class Qwen3 {
public:
    Qwen3();
    ~Qwen3();
    Qwen3(const Qwen3&) = delete;
    Qwen3& operator=(const Qwen3&) = delete;

    /// Opens the pack and puts its weights on the current device. False with `err`.
    bool load(const std::string& path, std::string& err);
    void unload();
    bool loaded() const;

    int n_embd() const;
    int n_vocab() const;
    /// The token the tokenizer appends to a text (the embedding models' <|endoftext|>), -1: none.
    int append_token() const;
    /// The pack's tokenizer tables (vocab.json, merges.txt, token_type.json).
    bool tokenizer_tables(std::string& vocab, std::string& merges, std::string& types, std::string& err) const;

    /// The most tokens one launch takes (a larger set of sequences runs in several).
    static constexpr int kMaxTokens = 16384;

    /// out [n][n_embd]: sequence i's last token after the final norm, as fp32 holding bf16 values.
    bool last_hidden(const std::vector<std::vector<int32_t>>& seqs, std::vector<float>& out, std::string& err);
    /// out [n][rows.size()]: the head's logits (the tied embedding's rows `rows`) at each sequence's last token, rounded to bf16.
    bool last_logits(const std::vector<std::vector<int32_t>>& seqs, const std::vector<int32_t>& rows, std::vector<float>& out, std::string& err);

private:
    struct Impl;
    std::unique_ptr<Impl> p_;
};

}  // namespace basalt::embed
