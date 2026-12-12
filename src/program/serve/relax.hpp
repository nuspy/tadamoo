// src/program/serve/relax.hpp - relaxed drafting (--relaxed-drafting P, a request's relax=P) on the solo and the batch windows.
//
// Under sampling, a draft the target's own draw disagrees with is kept when the target gives it probability >= P; the row then
// emits the draft.  Never inside a tool call (its open tag the last one seen) and never for an added token, so tool calls,
// control tokens and the chat template are sampled exactly.  The model's session gives each row's draft probability
// (DecodeRequest::draft_prob); a session that cannot leaves the -1 placed here, and no draft is relaxed.
#pragma once

#include <cstdint>
#include <vector>

#include "basalt/program/options.hpp"

namespace basalt::program::serve {

struct Relax {
    float p = 0.0f;           ///< 0: exact
    bool in_call = false;     ///< inside a tool call: exact
    int64_t kept = 0;         ///< drafts this request kept by the rule
    std::vector<float> prob;  ///< the last window's draft probabilities, row t for the window's token t + 1
    bool asked = false;       ///< the last window asked for them

    bool on() const { return p > 0.0f; }

    /// The request's setting: on only for a sampled request without a logit_bias, outside the quality gate, on a model that names
    /// its added tokens; the tool-call state follows the prompt's last tag.
    template <class Id>
    void begin(float req_p, bool sampled, const CommonOptions& o, const Id* ids, int64_t n) {
        p = req_p > 0.0f && sampled && o.relax_special_from >= 0 ? req_p : 0.0f;
        kept = 0;
        asked = false;
        in_call = false;
        for (int64_t i = n; i-- > 0;)
            if ((int64_t) ids[i] == o.relax_call_open || (int64_t) ids[i] == o.relax_call_close) {
                in_call = (int64_t) ids[i] == o.relax_call_open;
                break;
            }
    }

    /// The buffer for a window of T rows that drafts (nullptr when the rule is off or the window has no draft).
    float* window(int T) {
        asked = on() && T > 1;
        if (!asked) return nullptr;
        prob.assign((size_t) T - 1, -1.0f);
        return prob.data();
    }

    /// The accepted drafts of the window: win[1..T) are the drafts, out[0..T) the target's picks; a draft kept by the rule
    /// replaces the row's pick.
    int accept(const int32_t* win, int32_t* out, int T, const CommonOptions& o) {
        int a = 0;
        if (!asked) {
            while (a < T - 1 && win[a + 1] == out[a]) ++a;
            return a;
        }
        bool call = in_call;
        while (a < T - 1) {
            const int32_t d = win[a + 1];
            if (d != out[a]) {
                if (call || d >= o.relax_special_from || prob[(size_t) a] < p) break;
                out[a] = d;
                ++kept;
            }
            if (d == o.relax_call_open) call = true;
            else if (d == o.relax_call_close) call = false;
            ++a;
        }
        asked = false;
        return a;
    }

    /// The emitted tokens out[0..n): the tool-call state follows them.
    void emitted(const int32_t* out, int n, const CommonOptions& o) {
        for (int i = 0; i < n; ++i)
            if (out[i] == o.relax_call_open) in_call = true;
            else if (out[i] == o.relax_call_close) in_call = false;
    }
};

}  // namespace basalt::program::serve
