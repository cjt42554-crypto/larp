// SPDX-License-Identifier: GPL-3.0-or-later

#include <windows.h>
#include <d3d12.h>
#include <dxgi1_4.h>
#include <wrl/client.h>

#include <algorithm>
#include <array>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <iterator>
#include <vector>

using Microsoft::WRL::ComPtr;

[[noreturn]] static void fail(const char *message)
{
    std::fprintf(stderr, "%s\n", message);
    std::exit(1);
}

static void check(HRESULT status, const char *call)
{
    if (FAILED(status)) {
        std::fprintf(stderr, "%s failed (0x%08lx)\n", call, static_cast<unsigned long>(status));
        std::exit(1);
    }
}

static ComPtr<ID3D12Device> open_device(unsigned vendor, unsigned device_id, unsigned width)
{
    ComPtr<IDXGIFactory4> factory;
    check(CreateDXGIFactory1(IID_PPV_ARGS(factory.GetAddressOf())), "CreateDXGIFactory1");
    for (UINT index = 0;; ++index) {
        ComPtr<IDXGIAdapter1> adapter;
        auto status = factory->EnumAdapters1(index, adapter.GetAddressOf());
        if (status == DXGI_ERROR_NOT_FOUND)
            fail("Expected an exact physical DXGI adapter.");
        check(status, "EnumAdapters1");
        DXGI_ADAPTER_DESC1 desc = {};
        check(adapter->GetDesc1(&desc), "GetDesc1");
        if ((desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE) || desc.VendorId != vendor || desc.DeviceId != device_id)
            continue;
        ComPtr<ID3D12Device> device;
        check(D3D12CreateDevice(adapter.Get(), D3D_FEATURE_LEVEL_11_0, IID_PPV_ARGS(device.GetAddressOf())),
            "D3D12CreateDevice");
        D3D12_FEATURE_DATA_D3D12_OPTIONS1 wave = {};
        check(device->CheckFeatureSupport(D3D12_FEATURE_D3D12_OPTIONS1, &wave, sizeof(wave)), "CheckFeatureSupport options1");
        if (!wave.WaveOps || width < wave.WaveLaneCountMin || width > wave.WaveLaneCountMax)
            fail("Requested wave width is outside the adapter's reported capabilities.");
        std::fprintf(stderr, "ADAPTER %04x:%04x FLAGS 0x%x %ls\n", desc.VendorId, desc.DeviceId, desc.Flags, desc.Description);
        std::fprintf(stderr, "WAVE_REQUEST %u WAVE_CAPS %u..%u\n", width, wave.WaveLaneCountMin, wave.WaveLaneCountMax);
        return device;
    }
}

static ComPtr<ID3D12RootSignature> make_root(ID3D12Device *device)
{
    D3D12_ROOT_PARAMETER parameters[2] = {};
    parameters[0].ParameterType = D3D12_ROOT_PARAMETER_TYPE_32BIT_CONSTANTS;
    parameters[0].Constants = {0, 0, 8};
    parameters[0].ShaderVisibility = D3D12_SHADER_VISIBILITY_ALL;
    parameters[1].ParameterType = D3D12_ROOT_PARAMETER_TYPE_UAV;
    parameters[1].Descriptor = {0, 0};
    parameters[1].ShaderVisibility = D3D12_SHADER_VISIBILITY_ALL;
    D3D12_ROOT_SIGNATURE_DESC desc = {2, parameters, 0, nullptr, D3D12_ROOT_SIGNATURE_FLAG_NONE};
    ComPtr<ID3DBlob> blob;
    check(D3D12SerializeRootSignature(&desc, D3D_ROOT_SIGNATURE_VERSION_1, blob.GetAddressOf(), nullptr),
        "D3D12SerializeRootSignature");
    ComPtr<ID3D12RootSignature> root;
    check(device->CreateRootSignature(0, blob->GetBufferPointer(), blob->GetBufferSize(),
        IID_PPV_ARGS(root.GetAddressOf())), "CreateRootSignature");
    return root;
}

static ComPtr<ID3D12PipelineState> make_pipeline(ID3D12Device *device, ID3D12RootSignature *root, const char *path)
{
    std::ifstream file(path, std::ios::binary);
    if (!file)
        fail("Could not open the requested DXIL.");
    const std::vector<char> shader((std::istreambuf_iterator<char>(file)), std::istreambuf_iterator<char>());
    if (shader.empty())
        fail("Empty DXIL.");
    D3D12_COMPUTE_PIPELINE_STATE_DESC desc = {};
    desc.pRootSignature = root;
    desc.CS = {shader.data(), shader.size()};
    ComPtr<ID3D12PipelineState> pipeline;
    check(device->CreateComputePipelineState(&desc, IID_PPV_ARGS(pipeline.GetAddressOf())), "CreateComputePipelineState");
    return pipeline;
}

static ComPtr<ID3D12Resource> make_buffer(
    ID3D12Device *device, UINT64 bytes, D3D12_HEAP_TYPE type, D3D12_RESOURCE_STATES state)
{
    D3D12_HEAP_PROPERTIES heap = {};
    heap.Type = type;
    heap.CreationNodeMask = 1;
    heap.VisibleNodeMask = 1;
    D3D12_RESOURCE_DESC desc = {};
    desc.Dimension = D3D12_RESOURCE_DIMENSION_BUFFER;
    desc.Width = bytes;
    desc.Height = 1;
    desc.DepthOrArraySize = 1;
    desc.MipLevels = 1;
    desc.SampleDesc.Count = 1;
    desc.Layout = D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
    if (type == D3D12_HEAP_TYPE_DEFAULT)
        desc.Flags = D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS;
    ComPtr<ID3D12Resource> buffer;
    check(device->CreateCommittedResource(&heap, D3D12_HEAP_FLAG_NONE, &desc, state, nullptr,
        IID_PPV_ARGS(buffer.GetAddressOf())), "CreateCommittedResource");
    return buffer;
}

static void transition(ID3D12GraphicsCommandList *list, ID3D12Resource *buffer,
    D3D12_RESOURCE_STATES before, D3D12_RESOURCE_STATES after)
{
    D3D12_RESOURCE_BARRIER barrier = {};
    barrier.Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
    barrier.Transition = {buffer, D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES, before, after};
    list->ResourceBarrier(1, &barrier);
}

struct Window
{
    uint32_t profile;
    uint32_t rtz;
    int32_t scale;
    uint32_t groups;
    uint32_t capacity;
};

static std::vector<Window> windows(unsigned width)
{
    std::vector<Window> items;
    for (uint32_t profile = 0; profile < 7; ++profile)
        for (uint32_t rtz = 0; rtz < 2; ++rtz)
            for (int32_t scale : {0, 1, 2, -1})
                items.push_back({profile, rtz, scale, 4, 32});
    items.push_back({1, 0, 0, 4, 3});
    const auto full = 128u * (64u / width) * 2u;
    items.push_back({2, 0, 0, 128, full});
    items.push_back({2, 0, 0, 128, full - 1});
    return items;
}

int main(int argc, char **argv)
{
    if (argc != 7)
        fail("Usage: wave-readback DXIL HOST_WIDTH VENDOR_HEX DEVICE_HEX WINDOWS_TSV RECORDS_TSV");
    const auto width = static_cast<unsigned>(std::strtoul(argv[2], nullptr, 10));
    const auto vendor = static_cast<unsigned>(std::strtoul(argv[3], nullptr, 16));
    const auto device_id = static_cast<unsigned>(std::strtoul(argv[4], nullptr, 16));
    if ((width != 32 && width != 64) || vendor == 0 || device_id == 0)
        fail("Use a host width of 32 or 64 and exact nonzero PCI IDs.");
    const auto batches = windows(width);
    const auto device = open_device(vendor, device_id, width);
    const auto root = make_root(device.Get());
    const auto pipeline = make_pipeline(device.Get(), root.Get(), argv[1]);

    // Each dispatch gets a distinct 256-byte-aligned range. Capacity is at most 512
    // 16-byte rows plus 8 header bytes. The GPU never sees a range in flight reused.
    constexpr UINT64 stride = 33 * 256;
    const UINT64 bytes = stride * batches.size();
    const auto upload = make_buffer(device.Get(), bytes, D3D12_HEAP_TYPE_UPLOAD, D3D12_RESOURCE_STATE_GENERIC_READ);
    const auto output = make_buffer(device.Get(), bytes, D3D12_HEAP_TYPE_DEFAULT, D3D12_RESOURCE_STATE_COPY_DEST);
    const auto readback = make_buffer(device.Get(), bytes, D3D12_HEAP_TYPE_READBACK, D3D12_RESOURCE_STATE_COPY_DEST);
    const D3D12_RANGE no_read = {0, 0};
    const D3D12_RANGE entire = {0, static_cast<SIZE_T>(bytes)};
    void *mapped = nullptr;
    check(upload->Map(0, &no_read, &mapped), "Map upload");
    std::memset(mapped, 0, static_cast<size_t>(bytes));
    upload->Unmap(0, &entire);

    D3D12_COMMAND_QUEUE_DESC queue_desc = {};
    queue_desc.Type = D3D12_COMMAND_LIST_TYPE_COMPUTE;
    ComPtr<ID3D12CommandQueue> queue;
    ComPtr<ID3D12CommandAllocator> allocator;
    ComPtr<ID3D12GraphicsCommandList> list;
    ComPtr<ID3D12Fence> fence;
    check(device->CreateCommandQueue(&queue_desc, IID_PPV_ARGS(queue.GetAddressOf())), "CreateCommandQueue");
    check(device->CreateCommandAllocator(queue_desc.Type, IID_PPV_ARGS(allocator.GetAddressOf())), "CreateCommandAllocator");
    check(device->CreateCommandList(0, queue_desc.Type, allocator.Get(), pipeline.Get(), IID_PPV_ARGS(list.GetAddressOf())),
        "CreateCommandList");
    check(device->CreateFence(0, D3D12_FENCE_FLAG_NONE, IID_PPV_ARGS(fence.GetAddressOf())), "CreateFence");

    list->CopyBufferRegion(output.Get(), 0, upload.Get(), 0, bytes);
    transition(list.Get(), output.Get(), D3D12_RESOURCE_STATE_COPY_DEST, D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
    list->SetComputeRootSignature(root.Get());
    for (size_t i = 0; i < batches.size(); ++i) {
        const auto &item = batches[i];
        // Either hit triple loses the sign of a tiny residual in f32. The
        // RNE witness rounds to the midpoint above half 0x3e01 and the RTZ
        // witness to exactly 1.0. The shared miss stays off both grids.
        const uint32_t hit_ab = item.rtz ? 0x04008400 : 0x3c013e00;
        const uint32_t hit_c = item.rtz ? 0x3c00 : 0x8001;
        const std::array<uint32_t, 8> constants = {
            item.profile, item.rtz, static_cast<uint32_t>(item.scale), item.capacity,
            hit_ab, hit_c, 0x3c013c01, 0,
        };
        list->SetComputeRoot32BitConstants(0, static_cast<UINT>(constants.size()), constants.data(), 0);
        list->SetComputeRootUnorderedAccessView(1, output->GetGPUVirtualAddress() + stride * i);
        list->Dispatch(item.groups, 1, 1);
    }
    transition(list.Get(), output.Get(), D3D12_RESOURCE_STATE_UNORDERED_ACCESS, D3D12_RESOURCE_STATE_COPY_SOURCE);
    list->CopyBufferRegion(readback.Get(), 0, output.Get(), 0, bytes);
    check(list->Close(), "Close");
    HANDLE event = CreateEventW(nullptr, FALSE, FALSE, nullptr);
    if (!event)
        fail("Could not create a fence event.");
    ID3D12CommandList *recorded[] = {list.Get()};
    queue->ExecuteCommandLists(1, recorded);
    check(queue->Signal(fence.Get(), 1), "Signal");
    check(fence->SetEventOnCompletion(1, event), "SetEventOnCompletion");
    if (WaitForSingleObject(event, 15000) != WAIT_OBJECT_0)
        fail("Fence did not complete in 15 seconds.");
    CloseHandle(event);
    check(device->GetDeviceRemovedReason(), "GetDeviceRemovedReason");

    std::ofstream window_file(argv[5]);
    std::ofstream record_file(argv[6]);
    if (!window_file || !record_file)
        fail("Could not create the output tables.");
    check(readback->Map(0, &entire, &mapped), "Map readback");
    window_file << "window\tcapacity\trows\toverflow\tprofile\trounding\tscale_log2\tgroups\texpected_width\n";
    record_file << "window\tsite\twave_width\tactive_lanes\tboundary_lanes\n";
    for (size_t i = 0; i < batches.size(); ++i) {
        const auto *words = reinterpret_cast<const uint32_t *>(static_cast<const char *>(mapped) + stride * i);
        const uint32_t reserved = words[0];
        const uint32_t overflow = words[1];
        const auto &item = batches[i];
        if (reserved > item.capacity || overflow > 1 || (overflow && reserved != item.capacity))
            fail("Invalid readback header.");
        if (!std::all_of(words + 2 + 4 * reserved, words + stride / sizeof(uint32_t),
                [](uint32_t word) { return word == 0; }))
            fail("The GPU wrote outside the reserved records.");
        window_file << i << '\t' << item.capacity << '\t' << reserved << '\t' << overflow << '\t'
            << item.profile << '\t' << (item.rtz ? "rtz" : "rne") << '\t' << item.scale << '\t'
            << item.groups << '\t' << width << '\n';
        for (uint32_t j = 0; j < reserved; ++j) {
            const auto *row = words + 2 + 4 * j;
            record_file << i << '\t' << row[0] << '\t' << row[1] << '\t' << row[2] << '\t' << row[3] << '\n';
        }
    }
    readback->Unmap(0, &no_read);
    window_file.close();
    record_file.close();
    if (!window_file || !record_file)
        fail("Error writing the output tables.");
}
