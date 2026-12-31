#include "models/museglimmer/kq.hpp"

#include "basalt/kernels/iq_kernels.hpp"
#include "basalt/kernels/native_mmvq.hpp"
#include "basalt/prefill/moe_mmq.hpp"

namespace basalt::models::museglimmer::kq {

namespace {
// The types museglimmer_kq_products has run in a real pack, both products against a double sum (text_formats.txt's list).
constexpr int kTypes[] = {29, 16, 17, 22, 18, 21, 23, 12, 13, 14};
}  // namespace

bool type_ok(int type) {
    for (int t : kTypes)
        if (t == type) return kernels::native_mmvq_supported(type) && prefill::mmq::supported(type);
    return false;
}

uint64_t bytes(int type, int64_t rows, int64_t K) {
    if (rows <= 0 || K <= 0 || !kernels::iq_supported(type)) return 0;
    const int block = type == 42 ? 64 : type == 6 || type == 7 || type == 8 || type == 20 ? 32 : 256;
    return K % block ? 0 : (uint64_t) rows * kernels::iq_row_bytes(type, K);
}

}  // namespace basalt::models::museglimmer::kq
