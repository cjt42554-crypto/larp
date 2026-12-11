// SPDX-License-Identifier: MIT
#include <hip/hip_runtime.h>

#include "point.h"

using Words4 = std::uint32_t __attribute__((ext_vector_type(4)));
using Words8 = std::uint32_t __attribute__((ext_vector_type(8)));

static __attribute__((device)) float native_sample(Words8 image, Words4 sampler, Coordinates p) {
    float sample;
    __asm__ volatile(
        "image_sample_l %0, [%3, %4, %5], %1, %2 dmask:0x1 dim:SQ_RSRC_IMG_2D\n\t"
        "s_waitcnt vmcnt(0)"
        : "=v"(sample)
        : "s"(image), "s"(sampler), "v"(p.u), "v"(p.v), "v"(p.lod));
    return sample;
}

extern "C" __attribute__((global)) void probe_point(
    hipTextureObject_t tex, const Coordinates *positions,
    SampleResult *results, Sampler test_sampler, unsigned count) {
    const unsigned i = 64 * __builtin_amdgcn_workgroup_id_x() + __builtin_amdgcn_workitem_id_x();
    if (i >= count) {
        return;
    }
    // This is the ROCm AMD texture object layout used by the public texture
    // functions in this HIP version. The allocation and descriptors stay live.
    using ConstWord = const std::uint32_t __attribute__((address_space(4)));
    using ConstWords8 = const Words8 __attribute__((address_space(4)));
    using ConstWords4 = const Words4 __attribute__((address_space(4)));
    const auto *descriptor = (ConstWord *)tex;
    const Words8 image = *reinterpret_cast<ConstWords8 *>(descriptor);
    const Words4 original = *reinterpret_cast<ConstWords4 *>(descriptor + HIP_SAMPLER_OBJECT_OFFSET_DWORD);
    const Words4 experiment {test_sampler.word[0], test_sampler.word[1], test_sampler.word[2], test_sampler.word[3]};
    const Coordinates p = positions[i];
    const float api = tex2DLod<float>(tex, p.u, p.v, p.lod);
    const float same = native_sample(image, original, p);
    const float tested = native_sample(image, experiment, p);
    results[i] = {api, same, tested, {original[0], original[1], original[2], original[3]}};
}
