// SPDX-License-Identifier: MIT
#include <windows.h>
#include <d3d12.h>
#include <dxgi1_4.h>
#include <vulkan/vulkan.h>

#include <bit>
#include <cstdio>
#include <stdexcept>

// The initial methods of the vkd3d-proton ID3D12DXVKInteropDevice ABI.
// https://github.com/HansKristian-Work/vkd3d-proton/blob/master/include/vkd3d_device_vkd3d_ext.idl
struct DeviceInterop : IUnknown {
    virtual HRESULT STDMETHODCALLTYPE GetDXGIAdapter(REFIID, void **) = 0;
    virtual HRESULT STDMETHODCALLTYPE GetInstanceExtensions(UINT *, const char **) = 0;
    virtual HRESULT STDMETHODCALLTYPE GetDeviceExtensions(UINT *, const char **) = 0;
    virtual HRESULT STDMETHODCALLTYPE GetDeviceFeatures(const VkPhysicalDeviceFeatures2 **) = 0;
    virtual HRESULT STDMETHODCALLTYPE GetVulkanHandles(VkInstance *, VkPhysicalDevice *, VkDevice *) = 0;
};

static constexpr GUID interop_iid{0x39da4e09, 0xbd1c, 0x4198, {0x9f, 0xae, 0x86, 0xbb, 0xe3, 0xbe, 0x41, 0xfd}};

template<class Interface> struct ComObject {
    Interface *value = nullptr;
    ~ComObject() { if (value) value->Release(); }
    auto operator->() const { return value; }
    void **out() { return reinterpret_cast<void **>(&value); }
};

static void check(HRESULT result, const char *call) {
    if (FAILED(result)) {
        std::fprintf(stderr, "%s failed (HRESULT %#lx)\n", call, static_cast<unsigned long>(result));
        throw std::runtime_error(call);
    }
}

int main() {
    try {
        ComObject<ID3D12Device> device;
        check(D3D12CreateDevice(nullptr, D3D_FEATURE_LEVEL_12_0, __uuidof(ID3D12Device), device.out()),
              "D3D12CreateDevice");
        ComObject<IDXGIFactory4> factory;
        check(CreateDXGIFactory2(0, __uuidof(IDXGIFactory4), factory.out()), "CreateDXGIFactory2");
        ComObject<IDXGIAdapter1> adapter;
        check(factory->EnumAdapterByLuid(device->GetAdapterLuid(), __uuidof(IDXGIAdapter1), adapter.out()),
              "EnumAdapterByLuid");
        DXGI_ADAPTER_DESC1 description{};
        check(adapter->GetDesc1(&description), "GetDesc1");
        ComObject<DeviceInterop> interop;
        const HRESULT result = device->QueryInterface(interop_iid, interop.out());
        if (result == E_NOINTERFACE) {
            std::printf("dxgi=%04x:%04x flags=%#x vulkan_interop=absent\n",
                        description.VendorId, description.DeviceId, description.Flags);
            return 0;
        }
        check(result, "QueryInterface(ID3D12DXVKInteropDevice)");
        VkInstance instance = VK_NULL_HANDLE;
        VkPhysicalDevice physical = VK_NULL_HANDLE;
        VkDevice logical = VK_NULL_HANDLE;
        check(interop->GetVulkanHandles(&instance, &physical, &logical), "GetVulkanHandles");
        auto module = GetModuleHandleW(L"vulkan-1.dll");
        if (!module) module = GetModuleHandleW(L"winevulkan.dll");
        const auto loader = module ? std::bit_cast<PFN_vkGetInstanceProcAddr>(
            GetProcAddress(module, "vkGetInstanceProcAddr")) : nullptr;
        if (!loader || !instance || !physical || !logical) {
            throw std::runtime_error("the Vulkan loader or interop handles are unavailable");
        }
        const auto get_properties = std::bit_cast<PFN_vkGetPhysicalDeviceProperties2>(
            loader(instance, "vkGetPhysicalDeviceProperties2"));
        if (!get_properties) throw std::runtime_error("vkGetPhysicalDeviceProperties2 is unavailable");
        VkPhysicalDeviceDriverProperties driver{};
        driver.sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_DRIVER_PROPERTIES;
        VkPhysicalDeviceProperties2 props{};
        props.sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PROPERTIES_2;
        props.pNext = &driver;
        get_properties(physical, &props);
        if (props.properties.vendorID != description.VendorId || props.properties.deviceID != description.DeviceId) {
            throw std::runtime_error("the actual D3D12 device has mismatched Vulkan and DXGI PCI identifiers");
        }
        std::printf("dxgi=%04x:%04x flags=%#x driver_id=%d version=%#x name=%s info=%s\n",
                    description.VendorId, description.DeviceId, description.Flags, driver.driverID,
                    props.properties.driverVersion, driver.driverName, driver.driverInfo);
    } catch (const std::exception &failure) {
        std::fprintf(stderr, "%s\n", failure.what());
        return 1;
    }
}
