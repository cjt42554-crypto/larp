#include <windows.h>
#include <d3d12.h>
#include <dxgi1_4.h>
#include <wrl/client.h>

#include <array>
#include <climits>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <iterator>
#include <string>
#include <utility>
#include <vector>

using Microsoft::WRL::ComPtr;
using Shader = std::vector<char>;
using Pixel = std::array<std::uint32_t, 4>;
constexpr UINT width = 8, height = 4;
constexpr DXGI_FORMAT format = DXGI_FORMAT_R32G32B32A32_FLOAT;

[[noreturn]] void fail(const char* message)
{
    std::fprintf(stderr, "%s\n", message);
    std::exit(1);
}

void check(HRESULT status, const char* operation)
{
    if (FAILED(status)) {
        std::fprintf(stderr, "%s failed (0x%08lx)\n", operation, static_cast<unsigned long>(status));
        std::exit(1);
    }
}

Shader read_shader(const std::string& path)
{
    std::ifstream file(path, std::ios::binary);
    if (!file)
        fail(path.c_str());
    Shader bytes((std::istreambuf_iterator<char>(file)), std::istreambuf_iterator<char>());
    if (bytes.empty())
        fail("Empty DXIL module.");
    return bytes;
}

ComPtr<ID3D12Device> device_for(unsigned vendor, unsigned device_id)
{
    ComPtr<IDXGIFactory4> factory;
    check(CreateDXGIFactory1(IID_PPV_ARGS(factory.GetAddressOf())), "CreateDXGIFactory1");
    const bool software = vendor == 0x1414 && device_id == 0x008c;
    ComPtr<IDXGIAdapter1> adapter;
    if (software) {
        ComPtr<IDXGIAdapter> warp;
        check(factory->EnumWarpAdapter(IID_PPV_ARGS(warp.GetAddressOf())), "EnumWarpAdapter");
        check(warp.As(&adapter), "QueryInterface for WARP");
    } else {
        for (UINT i = 0;; ++i) {
            const HRESULT status = factory->EnumAdapters1(i, adapter.ReleaseAndGetAddressOf());
            if (status == DXGI_ERROR_NOT_FOUND)
                fail("Expected physical DXGI adapter is absent.");
            check(status, "EnumAdapters1");
            DXGI_ADAPTER_DESC1 desc = {};
            check(adapter->GetDesc1(&desc), "GetDesc1");
            if (desc.VendorId == vendor && desc.DeviceId == device_id)
                break;
        }
    }
    DXGI_ADAPTER_DESC1 desc = {};
    check(adapter->GetDesc1(&desc), "GetDesc1");
    const bool actual_software = (desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE) != 0;
    if (desc.VendorId != vendor || desc.DeviceId != device_id || actual_software != software)
        fail("Unexpected adapter identity or software flag.");
    ComPtr<ID3D12Device> device;
    check(D3D12CreateDevice(adapter.Get(), D3D_FEATURE_LEVEL_12_0, IID_PPV_ARGS(device.GetAddressOf())),
          "D3D12CreateDevice");
    std::fprintf(stderr, "ADAPTER %04x:%04x FLAGS 0x%x %ls\n",
        desc.VendorId, desc.DeviceId, desc.Flags, desc.Description);
    return device;
}

struct Raster {
    ComPtr<ID3D12Device> device;
    ComPtr<ID3D12RootSignature> root;
    ComPtr<ID3D12CommandQueue> queue;
    ComPtr<ID3D12CommandAllocator> allocator;
    ComPtr<ID3D12GraphicsCommandList> list;
    ComPtr<ID3D12Fence> fence;
    ComPtr<ID3D12DescriptorHeap> heap;
    ComPtr<ID3D12Resource> texture, readback;
    D3D12_PLACED_SUBRESOURCE_FOOTPRINT footprint = {};
    UINT64 bytes = 0, sequence = 0;
    HANDLE event_handle = nullptr;

    explicit Raster(ComPtr<ID3D12Device> selected) : device(std::move(selected))
    {
        const D3D12_ROOT_SIGNATURE_DESC root_desc = {};
        ComPtr<ID3DBlob> signature;
        check(D3D12SerializeRootSignature(&root_desc, D3D_ROOT_SIGNATURE_VERSION_1,
            signature.GetAddressOf(), nullptr), "Serialize root signature");
        check(device->CreateRootSignature(0, signature->GetBufferPointer(), signature->GetBufferSize(),
            IID_PPV_ARGS(root.GetAddressOf())), "CreateRootSignature");
        const D3D12_COMMAND_QUEUE_DESC queue_desc = {};
        check(device->CreateCommandQueue(&queue_desc, IID_PPV_ARGS(queue.GetAddressOf())), "CreateCommandQueue");
        check(device->CreateCommandAllocator(D3D12_COMMAND_LIST_TYPE_DIRECT, IID_PPV_ARGS(allocator.GetAddressOf())),
            "CreateCommandAllocator");
        check(device->CreateCommandList(0, D3D12_COMMAND_LIST_TYPE_DIRECT, allocator.Get(), nullptr,
            IID_PPV_ARGS(list.GetAddressOf())), "CreateCommandList");
        check(list->Close(), "Close initial command list");
        check(device->CreateFence(0, D3D12_FENCE_FLAG_NONE, IID_PPV_ARGS(fence.GetAddressOf())), "CreateFence");
        event_handle = CreateEventW(nullptr, FALSE, FALSE, nullptr);
        if (!event_handle)
            fail("CreateEventW failed.");

        D3D12_RESOURCE_DESC desc = {};
        desc.Dimension = D3D12_RESOURCE_DIMENSION_TEXTURE2D;
        desc.Width = width;
        desc.Height = height;
        desc.DepthOrArraySize = 1;
        desc.MipLevels = 1;
        desc.Format = format;
        desc.SampleDesc.Count = 1;
        desc.Flags = D3D12_RESOURCE_FLAG_ALLOW_RENDER_TARGET;
        const D3D12_HEAP_PROPERTIES default_heap = {
            D3D12_HEAP_TYPE_DEFAULT, D3D12_CPU_PAGE_PROPERTY_UNKNOWN, D3D12_MEMORY_POOL_UNKNOWN, 1, 1,
        };
        check(device->CreateCommittedResource(&default_heap, D3D12_HEAP_FLAG_NONE, &desc,
            D3D12_RESOURCE_STATE_RENDER_TARGET, nullptr, IID_PPV_ARGS(texture.GetAddressOf())), "Create render target");
        device->GetCopyableFootprints(&desc, 0, 1, 0, &footprint, nullptr, nullptr, &bytes);
        if (footprint.Footprint.Width != width || footprint.Footprint.Height != height ||
                footprint.Offset + (height - 1) * footprint.Footprint.RowPitch + width * sizeof(Pixel) > bytes)
            fail("Unexpected render-target copy footprint.");

        D3D12_RESOURCE_DESC back_desc = {};
        back_desc.Dimension = D3D12_RESOURCE_DIMENSION_BUFFER;
        back_desc.Width = bytes;
        back_desc.Height = 1;
        back_desc.DepthOrArraySize = 1;
        back_desc.MipLevels = 1;
        back_desc.SampleDesc.Count = 1;
        back_desc.Layout = D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
        const D3D12_HEAP_PROPERTIES readback_heap = {
            D3D12_HEAP_TYPE_READBACK, D3D12_CPU_PAGE_PROPERTY_UNKNOWN, D3D12_MEMORY_POOL_UNKNOWN, 1, 1,
        };
        check(device->CreateCommittedResource(&readback_heap, D3D12_HEAP_FLAG_NONE, &back_desc,
            D3D12_RESOURCE_STATE_COPY_DEST, nullptr, IID_PPV_ARGS(readback.GetAddressOf())), "Create readback");
        const D3D12_DESCRIPTOR_HEAP_DESC heap_desc = { D3D12_DESCRIPTOR_HEAP_TYPE_RTV, 1 };
        check(device->CreateDescriptorHeap(&heap_desc, IID_PPV_ARGS(heap.GetAddressOf())), "Create RTV heap");
        device->CreateRenderTargetView(texture.Get(), nullptr, heap->GetCPUDescriptorHandleForHeapStart());
    }

    ~Raster()
    {
        if (event_handle)
            CloseHandle(event_handle);
    }

    ComPtr<ID3D12PipelineState> pipeline(const Shader& vs, const Shader* gs, const Shader& ps)
    {
        D3D12_GRAPHICS_PIPELINE_STATE_DESC desc = {};
        desc.pRootSignature = root.Get();
        desc.VS = { vs.data(), vs.size() };
        if (gs)
            desc.GS = { gs->data(), gs->size() };
        desc.PS = { ps.data(), ps.size() };
        auto& blend = desc.BlendState.RenderTarget[0];
        blend.SrcBlend = blend.SrcBlendAlpha = D3D12_BLEND_ONE;
        blend.DestBlend = blend.DestBlendAlpha = D3D12_BLEND_ZERO;
        blend.BlendOp = blend.BlendOpAlpha = D3D12_BLEND_OP_ADD;
        blend.LogicOp = D3D12_LOGIC_OP_NOOP;
        blend.RenderTargetWriteMask = D3D12_COLOR_WRITE_ENABLE_ALL;
        desc.RasterizerState.FillMode = D3D12_FILL_MODE_SOLID;
        desc.RasterizerState.CullMode = D3D12_CULL_MODE_NONE;
        desc.RasterizerState.DepthClipEnable = TRUE;
        desc.DepthStencilState.DepthFunc = D3D12_COMPARISON_FUNC_ALWAYS;
        desc.SampleMask = UINT_MAX;
        desc.NumRenderTargets = 1;
        desc.RTVFormats[0] = format;
        desc.SampleDesc.Count = 1;
        desc.PrimitiveTopologyType = D3D12_PRIMITIVE_TOPOLOGY_TYPE_TRIANGLE;
        ComPtr<ID3D12PipelineState> pso;
        check(device->CreateGraphicsPipelineState(&desc, IID_PPV_ARGS(pso.GetAddressOf())),
            "Create linked graphics pipeline");
        return pso;
    }

    std::array<Pixel, width * height> draw(ID3D12PipelineState* pso)
    {
        check(allocator->Reset(), "Reset allocator");
        check(list->Reset(allocator.Get(), pso), "Reset command list");
        list->SetGraphicsRootSignature(root.Get());
        const auto rtv = heap->GetCPUDescriptorHandleForHeapStart();
        const D3D12_VIEWPORT viewport = { 0.0f, 0.0f, float(width), float(height), 0.0f, 1.0f };
        const D3D12_RECT scissor = { 0, 0, width, height };
        const float clear[4] = {-1234.0f, -1234.0f, -1234.0f, -1234.0f};
        list->RSSetViewports(1, &viewport);
        list->RSSetScissorRects(1, &scissor);
        list->OMSetRenderTargets(1, &rtv, FALSE, nullptr);
        list->ClearRenderTargetView(rtv, clear, 0, nullptr);
        list->IASetPrimitiveTopology(D3D_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
        list->DrawInstanced(3, 1, 0, 0);

        D3D12_RESOURCE_BARRIER barrier = {};
        barrier.Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
        barrier.Transition = { texture.Get(), D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES,
            D3D12_RESOURCE_STATE_RENDER_TARGET, D3D12_RESOURCE_STATE_COPY_SOURCE };
        list->ResourceBarrier(1, &barrier);
        D3D12_TEXTURE_COPY_LOCATION src = {}, dst = {};
        src.pResource = texture.Get();
        src.Type = D3D12_TEXTURE_COPY_TYPE_SUBRESOURCE_INDEX;
        src.SubresourceIndex = 0;
        dst.pResource = readback.Get();
        dst.Type = D3D12_TEXTURE_COPY_TYPE_PLACED_FOOTPRINT;
        dst.PlacedFootprint = footprint;
        list->CopyTextureRegion(&dst, 0, 0, 0, &src, nullptr);
        std::swap(barrier.Transition.StateBefore, barrier.Transition.StateAfter);
        list->ResourceBarrier(1, &barrier);
        check(list->Close(), "Close command list");
        ID3D12CommandList* batches[] = { list.Get() };
        queue->ExecuteCommandLists(1, batches);
        check(queue->Signal(fence.Get(), ++sequence), "Signal fence");
        check(fence->SetEventOnCompletion(sequence, event_handle), "SetEventOnCompletion");
        if (WaitForSingleObject(event_handle, 15000) != WAIT_OBJECT_0) {
            check(device->GetDeviceRemovedReason(), "Render device removed");
            fail("Render fence timed out.");
        }
        check(device->GetDeviceRemovedReason(), "Render device");

        const D3D12_RANGE read_range = { 0, static_cast<SIZE_T>(bytes) };
        void* mapped = nullptr;
        check(readback->Map(0, &read_range, &mapped), "Map readback");
        std::array<Pixel, width * height> pixels = {};
        for (UINT y = 0; y < height; ++y) {
            const auto* row = static_cast<char*>(mapped) + footprint.Offset + y * footprint.Footprint.RowPitch;
            std::memcpy(pixels.data() + y * width, row, width * sizeof(Pixel));
        }
        const D3D12_RANGE written = {};
        readback->Unmap(0, &written);
        return pixels;
    }
};

int main(int argc, char** argv)
{
    if (argc != 5)
        fail("Usage: interp-raster.exe GUEST_MODULES CONTROL_MODULES CASES_TSV VENDOR:DEVICE");
    unsigned vendor = 0, ident = 0;
    if (std::sscanf(argv[4], "%x:%x", &vendor, &ident) != 2)
        fail("Expected an adapter PCI ID.");
    const std::string guest_dir = argv[1], control_dir = argv[2];
    std::ifstream cases(argv[3]);
    std::string name;
    if (!std::getline(cases, name))
        fail("Expected cases.tsv.");
    Raster raster(device_for(vendor, ident));
    const Shader gs = read_shader(control_dir + "/geometry.dxil");
    const std::array<Shader, 3> vertex = {
        read_shader(control_dir + "/vertex-0.dxil"),
        read_shader(control_dir + "/vertex-1.dxil"),
        read_shader(control_dir + "/vertex-2.dxil"),
    };
    std::puts("case\tfield\tlinkage\tpath\tx\ty\tlo_bits\thi_bits\taux0_bits\taux1_bits");
    unsigned hi, clamp, omod;
    while (cases >> name >> hi >> clamp >> omod) {
        const Shader guest = read_shader(guest_dir + "/guest-" + name + ".dxil");
        const Shader control = read_shader(control_dir + "/control-" + name + ".dxil");
        for (unsigned field = 0; field < vertex.size(); ++field) {
            for (const Shader* geometry : {static_cast<const Shader*>(nullptr), &gs}) {
                for (const Shader* ps : {&guest, &control}) {
                    const auto pso = raster.pipeline(vertex[field], geometry, *ps);
                    const auto pixels = raster.draw(pso.Get());
                    for (unsigned i = 0; i < pixels.size(); ++i) {
                        const auto& row = pixels[i];
                        std::printf("%s\t%u\t%s\t%s\t%u\t%u\t%08x\t%08x\t%08x\t%08x\n",
                            name.c_str(), field, geometry ? "vs-gs-ps" : "vs-ps", ps == &guest ? "guest" : "dxc",
                            i % width, i / width, row[0], row[1], row[2], row[3]);
                    }
                }
            }
        }
    }
    if (!cases.eof())
        fail("Incomplete or invalid case line.");
}
