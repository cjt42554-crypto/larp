// SPDX-License-Identifier: GPL-3.0-or-later
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <audioclient.h>
#include <mmdeviceapi.h>
#include <mmreg.h>
#include <spatialaudioclient.h>

#include <cstdint>
#include <cstdio>
#include <memory>

struct ReleaseCom {
    void operator()(IUnknown* value) const { value->Release(); }
};

template <typename Interface>
using ComPtr = std::unique_ptr<Interface, ReleaseCom>;

static void print_error(const char* role, const char* query, HRESULT result) {
    std::printf("role=%s query=%s hr=0x%08lx\n", role, query,
                static_cast<unsigned long>(static_cast<std::uint32_t>(result)));
}

static void print_mix_format(IMMDevice& endpoint, const char* role) {
    IAudioClient* raw_client = nullptr;
    const HRESULT activate = endpoint.Activate(__uuidof(IAudioClient), CLSCTX_ALL, nullptr,
                                               reinterpret_cast<void**>(&raw_client));
    const ComPtr<IAudioClient> client(raw_client);
    if (FAILED(activate)) {
        print_error(role, "mix_activate", activate);
        return;
    }
    WAVEFORMATEX* raw_format = nullptr;
    const HRESULT result = client->GetMixFormat(&raw_format);
    const std::unique_ptr<WAVEFORMATEX, decltype(&CoTaskMemFree)> format(raw_format, CoTaskMemFree);
    if (FAILED(result)) {
        print_error(role, "GetMixFormat", result);
        return;
    }
    if (!format) {
        print_error(role, "GetMixFormat", E_UNEXPECTED);
        return;
    }
    std::printf("role=%s mix_channels=%u mix_rate=%lu container_bits=%u", role,
                static_cast<unsigned>(format->nChannels),
                static_cast<unsigned long>(format->nSamplesPerSec),
                static_cast<unsigned>(format->wBitsPerSample));
    if (format->wFormatTag == WAVE_FORMAT_EXTENSIBLE &&
        format->cbSize >= sizeof(WAVEFORMATEXTENSIBLE) - sizeof(WAVEFORMATEX)) {
        const auto* ext = reinterpret_cast<const WAVEFORMATEXTENSIBLE*>(format.get());
        std::printf(" mix_speaker_mask=0x%08lx", static_cast<unsigned long>(ext->dwChannelMask));
    }
    std::putchar('\n');
}

static void print_spatial_capabilities(IMMDevice& endpoint, const char* role) {
    ISpatialAudioClient* raw_client = nullptr;
    const HRESULT activate = endpoint.Activate(__uuidof(ISpatialAudioClient), CLSCTX_ALL, nullptr,
                                               reinterpret_cast<void**>(&raw_client));
    const ComPtr<ISpatialAudioClient> client(raw_client);
    if (FAILED(activate)) {
        print_error(role, "spatial_activate", activate);
        return;
    }

    AudioObjectType mask = AudioObjectType_None;
    const HRESULT mask_result = client->GetNativeStaticObjectTypeMask(&mask);
    if (SUCCEEDED(mask_result)) {
        std::printf("role=%s spatial_static_mask=0x%08lx\n", role, static_cast<unsigned long>(mask));
    } else {
        print_error(role, "GetNativeStaticObjectTypeMask", mask_result);
    }

    UINT32 count = 0;
    const HRESULT count_result = client->GetMaxDynamicObjectCount(&count);
    if (SUCCEEDED(count_result)) {
        std::printf("role=%s spatial_max_dynamic_objects=%u\n", role, static_cast<unsigned>(count));
    } else {
        print_error(role, "GetMaxDynamicObjectCount", count_result);
    }
}

static void print_default_endpoint(IMMDeviceEnumerator& enumerator, ERole role, const char* name) {
    IMMDevice* raw_endpoint = nullptr;
    const HRESULT result = enumerator.GetDefaultAudioEndpoint(eRender, role, &raw_endpoint);
    const ComPtr<IMMDevice> endpoint(raw_endpoint);
    if (FAILED(result)) {
        print_error(name, "GetDefaultAudioEndpoint", result);
        return;
    }
    print_mix_format(*endpoint, name);
    print_spatial_capabilities(*endpoint, name);
}

int main() {
    const HRESULT initialized = CoInitializeEx(nullptr, COINIT_MULTITHREADED);
    if (FAILED(initialized)) {
        print_error("all", "CoInitializeEx", initialized);
        return 1;
    }

    int status = 0;
    {
        IMMDeviceEnumerator* raw_enumerator = nullptr;
        const HRESULT result = CoCreateInstance(__uuidof(MMDeviceEnumerator), nullptr,
                                                CLSCTX_INPROC_SERVER, IID_PPV_ARGS(&raw_enumerator));
        const ComPtr<IMMDeviceEnumerator> enumerator(raw_enumerator);
        if (FAILED(result)) {
            print_error("all", "CoCreateInstance", result);
            status = 1;
        } else {
            print_default_endpoint(*enumerator, eConsole, "console");
            print_default_endpoint(*enumerator, eMultimedia, "multimedia");
        }
    }
    CoUninitialize();
    return status;
}
