// tests/kernels/pdl_switch_test.cpp - the programmatic-dependent-launch switch (--no-pdl).
//
//   1. on by default: launch_pdl, the decode chain's early dependents and the hand-made launches may use it;
//   2. set_pdl(false), what `basalt --no-pdl` calls: every one of them is the plain launch, and a PdlScope opened on
//      asks for nothing;
//   3. set_pdl(true) gives it back.
#include "basalt/kernels/pdl.hpp"

#include <cstdio>

namespace k = basalt::kernels;

namespace {
int g_fail = 0;
void check(bool ok, const char* what) {
    std::printf("  %-70s %s\n", what, ok ? "ok" : "FAIL");
    if (!ok) ++g_fail;
}
}  // namespace

int main() {
    std::printf("pdl_switch_test\n");
    check(k::pdl_requested() && k::pdl2_requested(), "on by default");
    {
        k::PdlScope scope(true);
        check(k::pdl_state().on, "a scope opened on uses it");
    }
    k::set_pdl(false);
    check(!k::pdl_requested() && !k::pdl2_requested(), "--no-pdl: off, the early dependents too");
    {
        k::PdlScope scope(true);
        check(!k::pdl_state().on, "--no-pdl: a scope opened on asks for nothing");
    }
    k::set_pdl(true);
    check(k::pdl_requested(), "set back on");
    std::printf("%s\n", g_fail == 0 ? "pdl_switch_test: all ok" : "pdl_switch_test: FAILED");
    return g_fail == 0 ? 0 : 1;
}
