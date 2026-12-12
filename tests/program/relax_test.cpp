// tests/program/relax_test.cpp - relaxed drafting's rule (src/program/serve/relax.hpp), as the solo and the batch windows use it.
//
//   1. off, or a window that did not ask: the exact rule (drafts kept while they match the picks);
//   2. a draft the target gives probability >= P is kept and replaces the row's pick; below P the window stops there;
//   3. a row whose probability the session did not give (-1) is never relaxed;
//   4. an added token is never relaxed, and nothing inside a tool call, its tags seen in the prompt or in the window;
//   5. on only for a sampled request on a model that names its added tokens.
#include "../../src/program/serve/relax.hpp"

#include <cstdint>
#include <cstdio>
#include <vector>

namespace sv = basalt::program::serve;

namespace {
int g_fail = 0;
void check(bool ok, const char* what) {
    std::printf("  %-74s %s\n", what, ok ? "ok" : "FAIL");
    if (!ok) ++g_fail;
}

basalt::program::CommonOptions options() {
    basalt::program::CommonOptions o;
    o.relax_special_from = 1000;
    o.relax_call_open = 1001;
    o.relax_call_close = 1002;
    return o;
}

sv::Relax on(float p, const basalt::program::CommonOptions& o, std::vector<int64_t> prompt = {5, 6}) {
    sv::Relax r;
    r.begin(p, true, o, prompt.data(), (int64_t) prompt.size());
    return r;
}
}  // namespace

int main() {
    std::printf("relax_test\n");
    const basalt::program::CommonOptions o = options();
    {
        sv::Relax r = on(0.3f, o);
        const std::vector<int32_t> win = {9, 10, 11, 12};
        std::vector<int32_t> out = {10, 20, 12, 13};
        check(r.accept(win.data(), out.data(), 4, o) == 1, "a window that did not ask: drafts kept while they match");
        sv::Relax off;
        off.begin(0.0f, true, o, win.data(), 1);
        check(!off.on() && off.window(4) == nullptr, "P = 0 is off: no buffer asked");
    }
    {
        sv::Relax r = on(0.3f, o);
        const std::vector<int32_t> win = {9, 10, 11, 12};
        std::vector<int32_t> out = {10, 20, 30, 40};
        float* q = r.window(4);
        q[0] = 0.9f; q[1] = 0.35f; q[2] = 0.2f;
        const int a = r.accept(win.data(), out.data(), 4, o);
        check(a == 2 && out[0] == 10 && out[1] == 11 && out[2] == 30 && r.kept == 1,
              "row 1's draft (0.35 >= 0.3) is kept and emitted; row 2's (0.2) stops the window");
    }
    {
        sv::Relax r = on(0.3f, o);
        const std::vector<int32_t> win = {9, 10, 11};
        std::vector<int32_t> out = {20, 30, 40};
        r.window(3);   // the session left -1
        check(r.accept(win.data(), out.data(), 3, o) == 0 && out[0] == 20, "a probability the session did not give is never relaxed");
    }
    {
        sv::Relax r = on(0.3f, o);
        const std::vector<int32_t> win = {9, 1005, 11};
        std::vector<int32_t> out = {20, 30, 40};
        float* q = r.window(3);
        q[0] = 0.99f; q[1] = 0.99f;
        check(r.accept(win.data(), out.data(), 3, o) == 0 && out[0] == 20, "an added token is never relaxed");
    }
    {
        sv::Relax r = on(0.3f, o, {5, 1001, 7});   // the prompt ends inside a tool call
        const std::vector<int32_t> win = {9, 10, 11};
        std::vector<int32_t> out = {20, 30, 40};
        float* q = r.window(3);
        q[0] = 0.99f; q[1] = 0.99f;
        check(r.in_call && r.accept(win.data(), out.data(), 3, o) == 0, "inside a tool call opened in the prompt: exact");
        const std::vector<int32_t> closed = {1002, 50};
        r.emitted(closed.data(), 2, o);
        check(!r.in_call, "the call's closing tag, emitted, ends it");
    }
    {
        sv::Relax r = on(0.3f, o);
        const std::vector<int32_t> win = {9, 1001, 10, 11};   // the window's drafts open a call: the draft after it stays exact
        std::vector<int32_t> out = {1001, 30, 40, 50};
        float* q = r.window(4);
        q[0] = 0.5f; q[1] = 0.99f; q[2] = 0.99f;
        const int a = r.accept(win.data(), out.data(), 4, o);
        r.emitted(out.data(), a + 1, o);
        check(a == 1 && out[1] == 30 && r.in_call, "a call opened in the window: the drafts after its tag are exact");
    }
    {
        sv::Relax greedy, model;
        const std::vector<int64_t> prompt = {5};
        greedy.begin(0.3f, false, o, prompt.data(), 1);
        basalt::program::CommonOptions none;
        model.begin(0.3f, true, none, prompt.data(), 1);
        check(!greedy.on() && !model.on(), "off for a greedy request and on a model that names no added tokens");
    }
    std::printf(g_fail ? "relax_test: %d FAILED\n" : "relax_test: ok\n", g_fail);
    return g_fail ? 1 : 0;
}
