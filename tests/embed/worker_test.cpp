// tests/embed/worker_test.cpp - the embedding worker's encodings (CPU): the float16 values, their base64 and the .npy file the
// vectors leave in, against known values and the file format's own rules.
#include "embed/worker.hpp"

#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <string>
#include <vector>

namespace e = basalt::embed;

namespace {
int g_failures = 0;
void check(bool ok, const char* what) {
    if (!ok) {
        std::printf("FAIL %s\n", what);
        ++g_failures;
    }
}
float from_half(uint16_t h) {
    const int s = h >> 15, e = (h >> 10) & 31, m = h & 1023;
    const float v = e == 0 ? std::ldexp((float) m, -24) : std::ldexp(1.0f + (float) m / 1024.0f, e - 15);
    return s ? -v : v;
}
}  // namespace

int main() {
    check(e::to_half(1.0f) == 0x3c00 && e::to_half(-2.0f) == 0xc000 && e::to_half(0.0f) == 0 && e::to_half(0.5f) == 0x3800, "exact values");
    check(e::to_half(65504.0f) == 0x7bff && e::to_half(65520.0f) == 0x7c00 && e::to_half(1e9f) == 0x7c00 && e::to_half(-1e9f) == 0xfc00, "the top of the range");
    check(e::to_half(1e-9f) == 0 && e::to_half(5.9604645e-8f) == 1 && e::to_half(6.1035156e-5f) == 0x0400, "the bottom: underflow, the smallest subnormal, the smallest normal");
    // 1 + 2^-11 is the tie between 1.0 and 1 + 2^-10: to the even one; 1 + 3 * 2^-11 ties up to 1 + 2^-9
    check(e::to_half(1.0f + 1.0f / 2048) == 0x3c00 && e::to_half(1.0f + 3.0f / 2048) == 0x3c02, "ties to even");
    bool all = true;
    for (int i = -4000; i <= 4000; ++i) {
        const float v = (float) i / 977.0f;
        const float r = from_half(e::to_half(v));
        all = all && (v == 0 || std::fabs(r - v) <= std::fabs(v) * 0.000489f);
    }
    check(all, "a sweep rounds within half a unit of float16's last place");
    const unsigned char f[] = {'f', 'o', 'o', 'b', 'a', 'r'};
    check(e::base64(f, 0) == "" && e::base64(f, 1) == "Zg==" && e::base64(f, 2) == "Zm8=" && e::base64(f, 3) == "Zm9v" && e::base64(f, 6) == "Zm9vYmFy", "base64");
    const std::string path = "embed_worker_test.npy";
    std::vector<uint16_t> v = {0x3c00, 0x4000, 0x4200, 0x4400, 0x4500, 0x4600};
    std::string err;
    check(e::write_npy_f16(path, v, 2, 3, err), "the file is written");
    std::FILE* fp = std::fopen(path.c_str(), "rb");
    std::vector<unsigned char> b(4096);
    const size_t n = fp ? std::fread(b.data(), 1, b.size(), fp) : 0;
    if (fp) std::fclose(fp);
    std::remove(path.c_str());
    const size_t hl = n >= 10 ? (size_t) b[8] | (size_t) b[9] << 8 : 0;
    check(n >= 10 && std::memcmp(b.data(), "\x93NUMPY\x01\x00", 8) == 0 && (10 + hl) % 64 == 0 && n == 10 + hl + 12, ".npy: magic, header padded to 64, 12 bytes of data");
    const std::string head((const char*) b.data() + 10, hl);
    check(head.find("'<f2'") != std::string::npos && head.find("(2, 3)") != std::string::npos && head.back() == '\n' && head.find("'fortran_order': False") != std::string::npos,
          ".npy: float16, C order, the shape");
    check(n >= 10 + hl + 12 && std::memcmp(b.data() + 10 + hl, v.data(), 12) == 0, ".npy: the values");
    if (g_failures == 0) std::printf("embed_worker_test: ok\n");
    return g_failures == 0 ? 0 : 1;
}
