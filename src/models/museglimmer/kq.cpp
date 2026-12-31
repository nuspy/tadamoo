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

void mmq_product(prefill::mmq::Context& ctx, int type, const void* w, int64_t w_rows, int64_t K, const void* xq, const int32_t* bounds,
                 const int32_t* ids, int rows, float* dst, int64_t ld, void* stream) {
    prefill::mmq::Product p;
    p.w = w;
    p.type = type;
    p.w_rows = w_rows;
    p.w_cols = K;
    p.expert_bytes = prefill::mmq::matrix_bytes(type, w_rows, K);
    p.n = 1;
    p.xq = xq;
    p.bounds = bounds;
    p.ids = ids;
    p.total_rows = rows;
    p.max_rows = rows > kMmqMaxRows ? rows : kMmqMaxRows;   // the grid does not depend on the rows of a window up to kMmqMaxRows
    p.dst = dst;
    p.ld_dst = ld;
    ctx.run(p, stream);
}

}  // namespace basalt::models::museglimmer::kq
