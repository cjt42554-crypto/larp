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
             mip_filter << 26 | spatial | (std::uint32_t(bias) & 0x3fffu), 0x80}};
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

static std::vector<Position> coordinates(unsigned width) {
    std::vector<Position> rows;
    auto add = [&](const char *name, unsigned n, float u) {
        rows.push_back({name, {u, 0.5f, 0.0f}, width, n});
    };
    const float inverse = 1.0f / float(width);
    for (unsigned n = 0; n < width; ++n) {
        add("edge", n, float(n) * inverse);
    }
    for (unsigned n = 1; n < width; ++n) {
        for (const auto &[label, d] : std::vector<std::pair<const char *, float>>{
                 {"below1024",1024.0f},{"below560",560.0f},{"below480",480.0f},{"below256",256.0f}}) {
            add(label, n, (float(n) - 1.0f / d) / float(width));
        }
        const float tie = float((double(n) - 1.0 / 512.0) / double(width));
        add("tie_prev", n, std::nextafter(tie, 0.0f));
        add("tie_nearest", n, tie);
        add("tie_next", n, std::nextafter(tie, 1.0f));
        add("center", n, (float(n) - 0.5f) / float(width));
    }
    return rows;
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

        for (unsigned width : {80u, 40u, 20u}) {
            Texture surface(width, 1);
            surface.height = 1;
            if (!surface.initialize()) throw std::runtime_error("expected a one-level 2D texture");
            emit_rows(kernel, surface.handle, std::to_string(width), coordinates(width), 0, 0);
        }
        check(hipModuleUnload(code), "hipModuleUnload");
    } catch (const std::exception &e) {
        std::cerr << e.what() << '\n';
        return 1;
    }
}
