// SPDX-License-Identifier: GPL-3.0-or-later
// Compile the synthetic l0 kernel using the D3D12 test root bindings.

#include <windows.h>
#include <d3d12.h>
#include <dxgi1_4.h>
#include <wrl/client.h>

#include <array>
#include <cstdio>
#include <cstdlib>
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

static ComPtr<ID3D12RootSignature> make_root(ID3D12Device *device)
{
    // The l0 sampler test uses b0, t252 space 1, and static point-clamp s0.
    std::array<D3D12_ROOT_PARAMETER1, 2> parameters = {};
    parameters[0].ParameterType = D3D12_ROOT_PARAMETER_TYPE_32BIT_CONSTANTS;
    parameters[0].Constants = {0, 0, 8};
    parameters[0].ShaderVisibility = D3D12_SHADER_VISIBILITY_ALL;
    for (UINT i = 1; i < parameters.size(); ++i) {
        parameters[i].ParameterType = D3D12_ROOT_PARAMETER_TYPE_SRV;
        parameters[i].Descriptor = {251 + i, 1, D3D12_ROOT_DESCRIPTOR_FLAG_NONE};
        parameters[i].ShaderVisibility = D3D12_SHADER_VISIBILITY_ALL;
    }
    D3D12_STATIC_SAMPLER_DESC sampler = {};
    sampler.Filter = D3D12_FILTER_MIN_MAG_MIP_POINT;
    sampler.AddressU = D3D12_TEXTURE_ADDRESS_MODE_CLAMP;
    sampler.AddressV = sampler.AddressU;
    sampler.AddressW = sampler.AddressU;
    sampler.MaxAnisotropy = 1;
    sampler.ComparisonFunc = D3D12_COMPARISON_FUNC_NEVER;
    sampler.BorderColor = D3D12_STATIC_BORDER_COLOR_TRANSPARENT_BLACK;
    sampler.MaxLOD = 2;
    sampler.ShaderVisibility = D3D12_SHADER_VISIBILITY_ALL;
    D3D12_VERSIONED_ROOT_SIGNATURE_DESC desc = {};
    desc.Version = D3D_ROOT_SIGNATURE_VERSION_1_1;
    desc.Desc_1_1.NumParameters = static_cast<UINT>(parameters.size());
    desc.Desc_1_1.pParameters = parameters.data();
    desc.Desc_1_1.NumStaticSamplers = 1;
    desc.Desc_1_1.pStaticSamplers = &sampler;
    desc.Desc_1_1.Flags = static_cast<D3D12_ROOT_SIGNATURE_FLAGS>(
        D3D12_ROOT_SIGNATURE_FLAG_ALLOW_INPUT_ASSEMBLER_INPUT_LAYOUT
        | D3D12_ROOT_SIGNATURE_FLAG_CBV_SRV_UAV_HEAP_DIRECTLY_INDEXED
        | D3D12_ROOT_SIGNATURE_FLAG_SAMPLER_HEAP_DIRECTLY_INDEXED);
    ComPtr<ID3DBlob> blob;
    check(D3D12SerializeVersionedRootSignature(&desc, blob.GetAddressOf(), nullptr),
        "D3D12SerializeVersionedRootSignature");
    ComPtr<ID3D12RootSignature> root;
    check(device->CreateRootSignature(0, blob->GetBufferPointer(), blob->GetBufferSize(),
        IID_PPV_ARGS(root.GetAddressOf())), "CreateRootSignature");
    return root;
}

int main(int argc, char **argv)
{
    if (argc != 4)
        fail("usage: pso-compile.exe DXIL VENDOR_HEX DEVICE_HEX");
    unsigned vendor = std::strtoul(argv[2], nullptr, 16);
    unsigned device_id = std::strtoul(argv[3], nullptr, 16);
    if (vendor == 0 || device_id == 0)
        fail("Select a physical vendor and device.");

    ComPtr<IDXGIFactory4> factory;
    check(CreateDXGIFactory2(0, IID_PPV_ARGS(factory.GetAddressOf())), "CreateDXGIFactory2");
    ComPtr<ID3D12Device> device;
    check(D3D12CreateDevice(nullptr, D3D_FEATURE_LEVEL_12_0, IID_PPV_ARGS(device.GetAddressOf())), "D3D12CreateDevice");
    ComPtr<IDXGIAdapter1> adapter;
    check(factory->EnumAdapterByLuid(device->GetAdapterLuid(), IID_PPV_ARGS(adapter.GetAddressOf())), "EnumAdapterByLuid");
    DXGI_ADAPTER_DESC1 info = {};
    check(adapter->GetDesc1(&info), "GetDesc1");
    if ((info.Flags & DXGI_ADAPTER_FLAG_SOFTWARE) || info.VendorId != vendor || info.DeviceId != device_id)
        fail("Unexpected physical adapter.");
    std::fprintf(stderr, "ADAPTER %04x:%04x FLAGS 0x%x\n", info.VendorId, info.DeviceId, info.Flags);

    const auto root = make_root(device.Get());
    std::ifstream file(argv[1], std::ios::binary);
    if (!file)
        fail("Could not open DXIL.");
    const std::vector<char> shader((std::istreambuf_iterator<char>(file)), std::istreambuf_iterator<char>());
    if (shader.empty())
        fail("Empty DXIL.");
    D3D12_COMPUTE_PIPELINE_STATE_DESC desc = {};
    desc.pRootSignature = root.Get();
    desc.CS = {shader.data(), shader.size()};
    ComPtr<ID3D12PipelineState> pso;
    check(device->CreateComputePipelineState(&desc, IID_PPV_ARGS(pso.GetAddressOf())), "CreateComputePipelineState");
    std::fprintf(stderr, "PSO_READY %zu DXIL bytes\n", shader.size());
}
