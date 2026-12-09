#include <windows.h>
#include <d3d12.h>
#include <dxgi1_4.h>
#include <wrl/client.h>

#include <array>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <iterator>
#include <string>
#include <vector>

using Microsoft::WRL::ComPtr;
using Triple = std::array<uint32_t, 3>;

[[noreturn]] static void fail(const char *message)
{
    std::fprintf(stderr, "%s\n", message);
    std::exit(1);
}

static void check(HRESULT status, const char *operation)
{
    if (FAILED(status)) {
        std::fprintf(stderr, "%s failed (0x%08lx)\n", operation, static_cast<unsigned long>(status));
        std::exit(1);
    }
}

static std::vector<Triple> read_inputs(const char *path)
{
    if (std::strcmp(path, "--witness") == 0)
        return {{0x3f800001, 0x3f800001, 0xbf800002}};

    std::ifstream file(path);
    if (!file)
        fail("Cannot open input triples.");
    file >> std::hex;
    std::vector<Triple> cases;
    Triple operand;
    while (file >> operand[0]) {
        if (!(file >> operand[1] >> operand[2]))
            fail("Expected three binary32 words per input.");
        cases.push_back(operand);
    }
    if (!file.eof() || cases.empty() || cases.size() > 4096)
        fail("Expected between 1 and 4096 binary32 triples.");
    return cases;
}

static ComPtr<ID3D12Device> open_device(unsigned vendor)
{
    ComPtr<IDXGIFactory4> factory;
    check(CreateDXGIFactory1(IID_PPV_ARGS(factory.GetAddressOf())), "CreateDXGIFactory1");
    for (UINT index = 0;; ++index) {
        ComPtr<IDXGIAdapter1> adapter;
        HRESULT status = factory->EnumAdapters1(index, adapter.GetAddressOf());
        if (status == DXGI_ERROR_NOT_FOUND)
            fail("No matching physical Direct3D 12 device.");
        check(status, "EnumAdapters1");
        DXGI_ADAPTER_DESC1 desc = {};
        check(adapter->GetDesc1(&desc), "GetDesc1");
        if ((desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE) || (vendor && desc.VendorId != vendor))
            continue;
        ComPtr<ID3D12Device> device;
        if (SUCCEEDED(D3D12CreateDevice(adapter.Get(), D3D_FEATURE_LEVEL_11_0, IID_PPV_ARGS(device.GetAddressOf())))) {
            std::fprintf(stderr, "ADAPTER %04x:%04x FLAGS 0x%x %ls\n",
                desc.VendorId, desc.DeviceId, desc.Flags, desc.Description);
            return device;
        }
    }
}

static void print_module(const char *name)
{
    char path[MAX_PATH];
    HMODULE module = GetModuleHandleA(name);
    DWORD n = module ? GetModuleFileNameA(module, path, MAX_PATH) : 0;
    if (n && n < MAX_PATH)
        std::fprintf(stderr, "MODULE %s %s\n", name, path);
}

static ComPtr<ID3D12RootSignature> make_root(ID3D12Device *device)
{
    D3D12_ROOT_PARAMETER params[2] = {};
    params[0].ParameterType = D3D12_ROOT_PARAMETER_TYPE_32BIT_CONSTANTS;
    params[0].Constants = {0, 0, 4};
    params[0].ShaderVisibility = D3D12_SHADER_VISIBILITY_ALL;
    params[1].ParameterType = D3D12_ROOT_PARAMETER_TYPE_UAV;
    params[1].Descriptor = {0, 0};
    params[1].ShaderVisibility = D3D12_SHADER_VISIBILITY_ALL;
    D3D12_ROOT_SIGNATURE_DESC desc = {2, params, 0, nullptr, D3D12_ROOT_SIGNATURE_FLAG_NONE};

    ComPtr<ID3DBlob> blob;
    check(D3D12SerializeRootSignature(&desc, D3D_ROOT_SIGNATURE_VERSION_1, blob.GetAddressOf(), nullptr),
        "SerializeRootSignature");
    ComPtr<ID3D12RootSignature> root;
    check(device->CreateRootSignature(0, blob->GetBufferPointer(), blob->GetBufferSize(),
        IID_PPV_ARGS(root.GetAddressOf())), "CreateRootSignature");
    return root;
}

static ComPtr<ID3D12PipelineState> make_pipeline(
    ID3D12Device *device, ID3D12RootSignature *root, const std::string &path)
{
    std::ifstream file(path, std::ios::binary);
    if (!file)
        fail(path.c_str());
    const std::vector<char> shader((std::istreambuf_iterator<char>(file)), std::istreambuf_iterator<char>());
    if (shader.empty())
        fail("Empty DXIL file.");
    D3D12_COMPUTE_PIPELINE_STATE_DESC desc = {};
    desc.pRootSignature = root;
    desc.CS = {shader.data(), shader.size()};
    ComPtr<ID3D12PipelineState> pipeline;
    check(device->CreateComputePipelineState(&desc, IID_PPV_ARGS(pipeline.GetAddressOf())),
        "CreateComputePipelineState");
    return pipeline;
}

static ComPtr<ID3D12Resource> make_buffer(
    ID3D12Device *device, UINT64 size, D3D12_HEAP_TYPE type, D3D12_RESOURCE_STATES state)
{
    D3D12_HEAP_PROPERTIES heap = {};
    heap.Type = type;
    heap.CreationNodeMask = 1;
    heap.VisibleNodeMask = 1;
    D3D12_RESOURCE_DESC desc = {};
    desc.Dimension = D3D12_RESOURCE_DIMENSION_BUFFER;
    desc.Width = size;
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

int main(int argc, char **argv)
{
    if (argc != 3 && argc != 4)
        fail("Usage: fma-readback.exe DXIL_DIRECTORY INPUTS_TSV|--witness [VENDOR_HEX]");
    unsigned vendor = argc == 4 ? std::strtoul(argv[3], nullptr, 16) : 0;
    if (argc == 4 && !vendor)
        fail("Expected a nonzero hexadecimal vendor ID.");
    const auto cases = read_inputs(argv[2]);
    auto device = open_device(vendor);
    auto root = make_root(device.Get());
    constexpr std::array names = {"mad", "precise-mad", "precise-separate"};
    std::array<ComPtr<ID3D12PipelineState>, names.size()> pipelines;
    for (size_t k = 0; k < names.size(); ++k)
        pipelines[k] = make_pipeline(device.Get(), root.Get(), std::string(argv[1]) + "/" + names[k] + ".dxil");

    const UINT64 bytes = sizeof(uint32_t) * cases.size() * names.size();
    const auto output = make_buffer(device.Get(), bytes, D3D12_HEAP_TYPE_DEFAULT, D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
    const auto readback = make_buffer(device.Get(), bytes, D3D12_HEAP_TYPE_READBACK, D3D12_RESOURCE_STATE_COPY_DEST);
    D3D12_COMMAND_QUEUE_DESC queue_desc = {};
    queue_desc.Type = D3D12_COMMAND_LIST_TYPE_COMPUTE;
    ComPtr<ID3D12CommandQueue> queue;
    ComPtr<ID3D12CommandAllocator> alloc;
    ComPtr<ID3D12GraphicsCommandList> list;
    ComPtr<ID3D12Fence> fence;
    check(device->CreateCommandQueue(&queue_desc, IID_PPV_ARGS(queue.GetAddressOf())), "CreateCommandQueue");
    check(device->CreateCommandAllocator(queue_desc.Type, IID_PPV_ARGS(alloc.GetAddressOf())), "CreateCommandAllocator");
    check(device->CreateCommandList(0, queue_desc.Type, alloc.Get(), nullptr, IID_PPV_ARGS(list.GetAddressOf())), "CreateCommandList");
    check(device->CreateFence(0, D3D12_FENCE_FLAG_NONE, IID_PPV_ARGS(fence.GetAddressOf())), "CreateFence");

    list->SetComputeRootSignature(root.Get());
    list->SetComputeRootUnorderedAccessView(1, output->GetGPUVirtualAddress());
    for (size_t k = 0; k < names.size(); ++k) {
        list->SetPipelineState(pipelines[k].Get());
        for (size_t i = 0; i < cases.size(); ++i) {
            const auto &a = cases[i];
            const UINT args[4] = {a[0], a[1], a[2], static_cast<UINT>(sizeof(uint32_t) * (k * cases.size() + i))};
            list->SetComputeRoot32BitConstants(0, 4, args, 0);
            list->Dispatch(1, 1, 1);
        }
    }
    D3D12_RESOURCE_BARRIER barrier = {};
    barrier.Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
    barrier.Transition = {output.Get(), D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES,
        D3D12_RESOURCE_STATE_UNORDERED_ACCESS, D3D12_RESOURCE_STATE_COPY_SOURCE};
    list->ResourceBarrier(1, &barrier);
    list->CopyBufferRegion(readback.Get(), 0, output.Get(), 0, bytes);
    check(list->Close(), "Close");
    HANDLE event = CreateEventW(nullptr, FALSE, FALSE, nullptr);
    if (!event)
        fail("Could not create the fence event.");
    ID3D12CommandList *recorded[] = {list.Get()};
    queue->ExecuteCommandLists(1, recorded);
    check(queue->Signal(fence.Get(), 1), "Signal");
    check(fence->SetEventOnCompletion(1, event), "SetEventOnCompletion");
    if (WaitForSingleObject(event, 15000) != WAIT_OBJECT_0)
        fail("The compute queue did not finish in 15 seconds.");
    CloseHandle(event);
    check(device->GetDeviceRemovedReason(), "GetDeviceRemovedReason");

    for (const char *name : {"d3d12.dll", "d3d12core.dll", "dxgi.dll"})
        print_module(name);
    D3D12_RANGE range = {0, static_cast<SIZE_T>(bytes)};
    void *mapped = nullptr;
    check(readback->Map(0, &range, &mapped), "Map");
    const auto *values = static_cast<const uint32_t *>(mapped);
    std::puts("path\tcase\ta\tb\tc\tresult");
    for (size_t k = 0; k < names.size(); ++k)
        for (size_t i = 0; i < cases.size(); ++i)
            std::printf("%s\t%zu\t%08x\t%08x\t%08x\t%08x\n",
                names[k], i, cases[i][0], cases[i][1], cases[i][2], values[k * cases.size() + i]);
    D3D12_RANGE written = {0, 0};
    readback->Unmap(0, &written);
}
