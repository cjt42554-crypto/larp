// SPDX-License-Identifier: MIT
#pragma once

#include <cstdint>

struct Coordinates {
    float u;
    float v;
    float lod;
};

struct Sampler {
    std::uint32_t word[4];
};

struct SampleResult {
    float hip_sample;
    float same_sampler;
    float test_sampler;
    std::uint32_t hip_words[4];
};
