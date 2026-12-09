// SPDX-License-Identifier: MIT
#include <hip/hip_runtime_api.h>

#include "point.h"

#include <algorithm>
#include <bit>
#include <cmath>
#include <cstdio>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <stdexcept>
#include <string>
#include <string_view>
#include <vector>

static void check(hipError_t status, const char *call) {
    if (status != hipSuccess) {
        throw std::runtime_error(std::string(call) + " returned " + hipGetErrorName(status));
    }
}

static void release(hipError_t status, const char *call) noexcept {
    if (status != hipSuccess) {
        std::fprintf(stderr, "%s returned %s\n", call, hipGetErrorName(status));
    }
}

template <class T> struct GpuBuffer {
    T *address = nullptr;
    explicit GpuBuffer(std::size_t size) {
        check(hipMalloc(reinterpret_cast<void **>(&address), size * sizeof(T)), "hipMalloc");
        hipPointerAttribute_t where{};
        check(hipPointerGetAttributes(&where, address), "hipPointerGetAttributes");
        if (where.type != hipMemoryTypeDevice || where.device != 0) {
            throw std::runtime_error("probe buffer is not a HIP device allocation");
        }
    }
    ~GpuBuffer() { release(hipFree(address), "hipFree"); }
    GpuBuffer(const GpuBuffer &) = delete;
};

struct Texture {
    hipArray_t single = nullptr;
    hipMipmappedArray_t pyramid = nullptr;
    hipTextureObject_t handle = nullptr;
    unsigned width;
    unsigned height = 4;
    unsigned mips;

    Texture(unsigned width, unsigned mips) : width(width), mips(mips) {}
    ~Texture() {
        if (handle) release(hipDestroyTextureObject(handle), "hipDestroyTextureObject");
        if (pyramid) release(hipFreeMipmappedArray(pyramid), "hipFreeMipmappedArray");
        if (single) release(hipFreeArray(single), "hipFreeArray");
    }
    Texture(const Texture &) = delete;

    bool initialize() {
        const hipChannelFormatDesc r32{32, 0, 0, 0, hipChannelFormatKindFloat};
        if (mips > 1) {
            hipError_t status = hipMallocMipmappedArray(&pyramid, &r32, {width, height, 0}, mips, 0);
            std::cerr << "hipMallocMipmappedArray " << hipGetErrorName(status) << '\n';
            if (status == hipErrorNotSupported) {
                HIP_ARRAY3D_DESCRIPTOR api_desc{width, height, 0, HIP_AD_FORMAT_FLOAT, 1, 0};
                status = hipMipmappedArrayCreate(&pyramid, &api_desc, mips);
                std::cerr << "hipMipmappedArrayCreate " << hipGetErrorName(status) << '\n';
            }
            if (status != hipSuccess) return false;
        } else {
            check(hipMallocArray(&single, &r32, width, height, 0), "hipMallocArray");
        }

        for (unsigned level = 0; level < mips; ++level) {
            hipArray_t array = single;
            if (pyramid) check(hipGetMipmappedArrayLevel(&array, pyramid, level), "hipGetMipmappedArrayLevel");
            const unsigned w = width >> level;
            const unsigned h = height >> level;
            std::vector<float> data(w * h);
            for (unsigned y = 0; y < h; ++y) {
                for (unsigned x = 0; x < w; ++x) data[y * w + x] = 1024 * level + 128 * y + x;
            }
            const std::size_t pitch = sizeof(float) * w;
            check(hipMemcpy2DToArray(array, 0, 0, data.data(), pitch, pitch, h, hipMemcpyHostToDevice),
                  "hipMemcpy2DToArray");
        }
        const hipError_t status = make_view(&handle, nullptr);
        std::cerr << "hipCreateTextureObject " << width << " x " << height << " mips " << mips << ' '
                  << hipGetErrorName(status) << '\n';
        if (mips == 1) check(status, "hipCreateTextureObject");
        if (status == hipSuccess) {
            hipResourceDesc backed{};
            check(hipGetTextureObjectResourceDesc(&backed, handle), "hipGetTextureObjectResourceDesc");
            if (pyramid ? (backed.resType != hipResourceTypeMipmappedArray || backed.res.mipmap.mipmap != pyramid)
                        : (backed.resType != hipResourceTypeArray || backed.res.array.array != single)) {
                throw std::runtime_error("HIP texture object is not backed by this fixture's array");
            }
        }
        return status == hipSuccess;
    }

    hipError_t make_view(hipTextureObject_t *out, const hipResourceViewDesc *view) const {
        hipResourceDesc resource{};
        if (pyramid) {
            resource.resType = hipResourceTypeMipmappedArray;
            resource.res.mipmap.mipmap = pyramid;
        } else {
            resource.resType = hipResourceTypeArray;
            resource.res.array.array = single;
        }
        hipTextureDesc sampler{};
        std::fill_n(sampler.addressMode, 3, hipAddressModeClamp);
        sampler.filterMode = hipFilterModePoint;
        sampler.readMode = hipReadModeElementType;
        sampler.normalizedCoords = 1;
        sampler.mipmapFilterMode = hipFilterModePoint;
        sampler.maxMipmapLevelClamp = float(mips - 1);
        return hipCreateTextureObject(out, &resource, &sampler, view);
    }
};

struct Position {
    std::string label;
    Coordinates coordinate;
    unsigned tested_width;
    unsigned tested_edge;
};

// SQ_IMG_SAMP_WORD0-3 for GFX10. Clamp-to-last-texel on all axes,
// normalized coordinates, XY point filtering, and an explicit mip filter.
// Min/max are unsigned 4.8 fixed point; signed bias has eight fractional bits.
static Sampler sampler_words(bool trunc, unsigned min, unsigned max, int bias, unsigned mip_filter,
                             bool linear_xy, bool repeat_u) {
    if (min > max || max > 8 || bias < -512 || bias > 512 || mip_filter > 2) {
        throw std::runtime_error("invalid synthetic sampler configuration");
    }
    const unsigned w0 = (repeat_u ? 0x90u : 0x92u) | (std::uint32_t(trunc) << 27);
    const unsigned spatial = linear_xy ? (1u << 20) | (1u << 22) : 0;
    return {{w0, min << 8 | max << 20,
             mip_filter << 26 | spatial | (std::uint32_t(bias) & 0x3fffu), 0}};
}

static std::vector<SampleResult> execute(hipFunction_t probe, hipTextureObject_t tex, Sampler sampler,
                                         const std::vector<Position> &positions) {
    const unsigned count = positions.size();
    std::vector<Coordinates> coordinates;
    for (const auto &p : positions) coordinates.push_back(p.coordinate);
    std::vector<SampleResult> result(count);
    GpuBuffer<Coordinates> input(count);
    GpuBuffer<SampleResult> output(count);
    check(hipMemcpy(input.address, coordinates.data(), count * sizeof(Coordinates), hipMemcpyHostToDevice),
          "copy coordinates");
    unsigned nargs = count;
    void *params[] = {&tex, &input.address, &output.address, &sampler, &nargs};
    check(hipModuleLaunchKernel(probe, (count + 63) / 64, 1, 1, 64, 1, 1, 0, nullptr, params, nullptr),
          "hipModuleLaunchKernel");
    check(hipDeviceSynchronize(), "hipDeviceSynchronize");
    check(hipMemcpy(result.data(), output.address, count * sizeof(SampleResult), hipMemcpyDeviceToHost),
          "copy sampled values");
    return result;
}

static void emit_rows(hipFunction_t probe, hipTextureObject_t tex, const std::string &group,
                      const std::vector<Position> &positions, unsigned min, unsigned max,
                      int bias = 0, unsigned mip_filter = 1, bool linear_xy = false, bool repeat_u = false) {
    for (bool trunc : {false, true}) {
        const Sampler words = sampler_words(trunc, min, max, bias, mip_filter, linear_xy, repeat_u);
        const auto results = execute(probe, tex, words, positions);
        for (unsigned i = 0; i < positions.size(); ++i) {
            const auto &[label, p, w, n] = positions[i];
            const auto &value = results[i];
            if (std::bit_cast<unsigned>(value.hip_sample) != std::bit_cast<unsigned>(value.same_sampler)) {
                throw std::runtime_error("tex2DLod and the native instruction with the HIP descriptor disagree");
            }
            std::cout << group << '\t' << label << '\t' << w << '\t' << n << '\t' << min << '\t' << max
                      << '\t' << bias << '\t' << mip_filter << '\t' << int(trunc) << '\t'
                      << std::setprecision(17) << double(p.u) * w << '\t' << std::hex << std::setfill('0');
            for (float x : {p.u, p.lod, value.hip_sample, value.same_sampler, value.test_sampler}) {
                std::cout << std::setw(8) << std::bit_cast<unsigned>(x) << '\t';
            }
            for (auto word : words.word) std::cout << std::setw(8) << word << '\t';
            for (unsigned k = 0; k < 4; ++k) {
                std::cout << std::setw(8) << value.hip_words[k] << (k == 3 ? '\n' : '\t');
            }
            std::cout << std::dec;
        }
    }
}

static std::vector<Position> edges(unsigned w, float lod, bool negative = false) {
    std::vector<Position> positions;
    for (unsigned n : {5u, 7u, w / 2}) {
        auto at = [&](const char *label, float u) {
            positions.push_back({label, {u, 0.125f, lod}, w, n});
        };
        auto normal = [=](double x) { return float(x / w - (negative ? 1.0 : 0.0)); };
        const float midpoint = normal(n - 1.0 / 128);
        const float fine_midpoint = normal(n - 1.0 / 512);
        const float edge = normal(n);
        at("center-before", normal(n - 0.5));
        at("below-1/64", normal(n - 1.0 / 64));
        at("midpoint-minus-ulp", std::nextafter(midpoint, -1.0f));
        at("midpoint", midpoint);
        at("midpoint-plus-ulp", std::nextafter(midpoint, 1.0f));
        at("below-1/256", normal(n - 1.0 / 256));
        at("fine-midpoint-minus-ulp", std::nextafter(fine_midpoint, -1.0f));
        at("fine-midpoint", fine_midpoint);
        at("fine-midpoint-plus-ulp", std::nextafter(fine_midpoint, 1.0f));
        at("below-1/1024", normal(n - 1.0 / 1024));
        at("corner-minus-ulp", std::nextafter(edge, -1.0f));
        at("corner-reciprocal", n * (1.0f / float(w)) - (negative ? 1.0f : 0.0f));
        at("corner-plus-ulp", std::nextafter(edge, 1.0f));
        at("above-1/512", normal(n + 1.0 / 512));
        at("above-1/128", normal(n + 1.0 / 128));
        at("center-after", normal(n + 0.5));
        if (w == 20 && n == 10 && !negative) {
            at("requested-3effeccd", std::bit_cast<float>(0x3effeccdu));
            at("requested-3effe99a", std::bit_cast<float>(0x3effe99au));
        }
    }
    return positions;
}

static std::vector<Position> fractional_offsets() {
    std::vector<Position> positions;
    for (unsigned k : {0u, 1u, 2u, 3u}) {
        const float center = float((5.5 + k / 256.0) / 32.0);
        const float tie = float((5.5 + (k + 0.5) / 256.0) / 32.0);
        const auto add = [&](const char *label, float value) {
            positions.push_back({std::string(label) + "-" + std::to_string(k), {value, 0.125f, 0.0f}, 32, 5});
        };
        add("grid", center);
        add("tie-minus-ulp", std::nextafter(tie, 0.0f));
        add("tie", tie);
        add("tie-plus-ulp", std::nextafter(tie, 1.0f));
    }
    return positions;
}

static std::vector<Position> lods(unsigned w) {
    std::vector<Position> positions;
    for (const auto &[name, lod] : std::vector<std::pair<std::string, float>>{
             {"lod0", 0.0f}, {"lod0.25", 0.25f}, {"lod0.5-minus-1/256", 0.5f - 1.0f / 256},
             {"lod0.5-minus-ulp", std::nextafter(0.5f, 0.0f)}, {"lod0.5", 0.5f},
             {"lod0.5-plus-ulp", std::nextafter(0.5f, 1.0f)}, {"lod0.75", 0.75f},
             {"lod1", 1.0f}, {"lod1.5", 1.5f}, {"lod2", 2.0f}, {"lod8", 8.0f}}) {
        positions.push_back({name, {0.34375f, 0.125f, lod}, w, 0});
    }
    return positions;
}

int main(int argc, char **argv) {
    try {
        if (argc != 2) throw std::runtime_error("usage: point-host PATH.hsaco");
        check(hipInit(0), "hipInit");
        check(hipSetDevice(0), "hipSetDevice");
        hipDeviceProp_t properties{};
        check(hipGetDeviceProperties(&properties, 0), "hipGetDeviceProperties");
        int version = 0, images = 0;
        check(hipRuntimeGetVersion(&version), "hipRuntimeGetVersion");
        check(hipDeviceGetAttribute(&images, hipDeviceAttributeImageSupport, 0), "hipDeviceAttributeImageSupport");
        char bdf[64]{};
        check(hipDeviceGetPCIBusId(bdf, sizeof(bdf), 0), "hipDeviceGetPCIBusId");
        const std::string pci_path = std::string("/sys/bus/pci/devices/") + bdf;
        std::string vendor, device;
        std::ifstream(pci_path + "/vendor") >> vendor;
        std::ifstream(pci_path + "/device") >> device;
        std::cerr << "HIP " << version << " AMDGPU " << properties.gcnArchName << " PCI " << vendor << ':'
                  << device << " image_support=" << images << '\n';
        if (vendor != "0x1002" || device != "0x13c0" || std::string_view(properties.gcnArchName) != "gfx1036") {
            throw std::runtime_error("expected genuine AMD gfx1036 device");
        }
        if (!images) throw std::runtime_error("HIP reports no image support");

        hipModule_t code = nullptr;
        hipFunction_t kernel = nullptr;
        check(hipModuleLoad(&code, argv[1]), "hipModuleLoad");
        check(hipModuleGetFunction(&kernel, code, "probe_point"), "hipModuleGetFunction");
        std::cout << "group\tcase\twidth\tedge\tmin_mip\tmax_mip\tbias_over_256\tmip_filter\ttrunc\tscaled_u"
                     "\tu\tlod\thip_sample\tnative_hip_sampler\tnative_fixture_sampler"
                     "\tw0\tw1\tw2\tw3\thip_w0\thip_w1\thip_w2\thip_w3\n";

        Texture power(32, 1);
        power.initialize();
        emit_rows(kernel, power.handle, "width32", edges(32, 0.0f), 0, 0, 0, 0);
        emit_rows(kernel, power.handle, "width32-point-mip", edges(32, 0.0f), 0, 0);
        emit_rows(kernel, power.handle, "width32-repeat-negative", edges(32, 0.0f, true), 0, 0, 0, 0, false, true);
        emit_rows(kernel, power.handle, "width32-spatial-linear", fractional_offsets(), 0, 0, 0, 0, true);
        Texture pyramid(80, 3);
        if (pyramid.initialize()) {
            emit_rows(kernel, pyramid.handle, "named-mip0", edges(80, 0.0f), 0, 2);
            emit_rows(kernel, pyramid.handle, "named-mip1", edges(40, 1.0f), 0, 2);
            emit_rows(kernel, pyramid.handle, "named-mip2", edges(20, 2.0f), 0, 2);
            emit_rows(kernel, pyramid.handle, "positive-bias-edges", edges(20, 0.0f), 0, 2, 512);
            emit_rows(kernel, pyramid.handle, "min-mip-edges", edges(20, 0.0f), 2, 2);
            emit_rows(kernel, pyramid.handle, "max-mip-edges", edges(40, 2.0f), 0, 1);
            const auto where = lods(80);
            emit_rows(kernel, pyramid.handle, "point-lods", where, 0, 2);
            emit_rows(kernel, pyramid.handle, "positive-bias-lods", where, 0, 2, 512);
            emit_rows(kernel, pyramid.handle, "negative-bias-lods", where, 0, 2, -256);
            emit_rows(kernel, pyramid.handle, "linear-lods", where, 0, 2, 0, 2);

            hipTextureObject_t subset = nullptr;
            hipResourceViewDesc view{};
            view.format = hipResViewFormatFloat1;
            view.width = pyramid.width;
            view.height = pyramid.height;
            view.depth = 1;
            view.lastMipmapLevel = 1;
            const hipError_t status = pyramid.make_view(&subset, &view);
            std::cerr << "hipCreateTextureObject limited view " << hipGetErrorName(status) << '\n';
            if (status == hipSuccess) {
                emit_rows(kernel, subset, "limited-view-edges", edges(40, 8.0f), 0, 8);
                emit_rows(kernel, subset, "limited-view-lods", where, 0, 8);
                check(hipDestroyTextureObject(subset), "hipDestroyTextureObject view");
            }
        } else {
            Texture indivisible(20, 1);
            indivisible.initialize();
            if (indivisible.single == power.single) {
                throw std::runtime_error("the two live fixture array handles alias");
            }
            emit_rows(kernel, indivisible.handle, "width20", edges(20, 0.0f), 0, 0, 0, 0);
            emit_rows(kernel, indivisible.handle, "width20-point-mip", edges(20, 0.0f), 0, 0);
        }
        check(hipModuleUnload(code), "hipModuleUnload");
    } catch (const std::exception &e) {
        std::cerr << e.what() << '\n';
        return 1;
    }
}
