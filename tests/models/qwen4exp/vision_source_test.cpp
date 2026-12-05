// tests/models/qwen4exp/vision_source_test.cpp - where the image encoder reads its projector from (--vision-mmproj).
//
//   1. no --vision-mmproj: the model file's own vision section, unchanged;
//   2. --vision-mmproj FILE: that file, whole, from its first byte;
//   3. --vision-release is off until asked for.
#include "../../../src/models/qwen4exp/cli/vision_source.hpp"

#include <cstdio>
#include <filesystem>
#include <fstream>
#include <string>

namespace {
int g_fail = 0;
void check(bool ok, const char* what) {
    std::printf("  %-70s %s\n", what, ok ? "ok" : "FAIL");
    if (!ok) ++g_fail;
}
}  // namespace

int main() {
    std::printf("vision_source_test\n");
    using basalt::core::FileRange;
    basalt::models::qwen4exp::Options o;
    const FileRange pack("model.basalt", 4096, 1000);
    {
        const FileRange r = basalt::models::qwen4exp::cli::vision_source(o, pack);
        check(r.path == "model.basalt" && r.offset == 4096 && r.bytes == 1000, "no --vision-mmproj: the pack's section");
    }
    const std::filesystem::path f = std::filesystem::temp_directory_path() / "vision_source_test.gguf";
    {
        std::ofstream out(f, std::ios::binary);
        out << std::string(777, 'x');
    }
    o.vision_mmproj = f.string();
    {
        const FileRange r = basalt::models::qwen4exp::cli::vision_source(o, pack);
        check(r.path == f.string() && r.offset == 0 && r.bytes == 777, "--vision-mmproj: the whole named file");
    }
    std::filesystem::remove(f);
    check(!basalt::models::qwen4exp::Options{}.vision_release, "--vision-release is off by default");
    std::printf("%s\n", g_fail == 0 ? "vision_source_test: all ok" : "vision_source_test: FAILED");
    return g_fail == 0 ? 0 : 1;
}
