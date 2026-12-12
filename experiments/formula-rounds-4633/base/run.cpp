// SPDX-License-Identifier: GPL-3.0-or-later
// Run the two unmodified formula PSOs on generated, bounded D3D12 inputs.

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
#include <string>
#include <vector>

using Microsoft::WRL::ComPtr;
using Words = std::vector<uint32_t>;
using Buffer = ComPtr<ID3D12Resource>;
using Shader = ComPtr<ID3D12PipelineState>;

static constexpr unsigned warmup_pairs = 12;
static constexpr unsigned measured_pairs = 64;
static constexpr unsigned query_count = 4 * (warmup_pairs + measured_pairs);
static constexpr D3D12_RESOURCE_STATES read_state = D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE;
static constexpr D3D12_RESOURCE_STATES uav_state = D3D12_RESOURCE_STATE_UNORDERED_ACCESS;

enum Binding { Tables, Workspace, Headers, Constants, Controls, Output, Program, Cb, BindingCount };

[[noreturn]] static void fail(const char *message)
{
    std::fprintf(stderr, "%s\n", message);
    std::exit(1);
}

static void require(bool good, const char *message)
{
    if (!good)
        fail(message);
}

static void check(HRESULT result, const char *context)
{
    if (FAILED(result)) {
        std::fprintf(stderr, "%s failed (HRESULT 0x%08lx)\n", context, static_cast<unsigned long>(result));
        std::exit(1);
    }
}

struct Fixture {
    unsigned groups;
    std::array<uint32_t, 8> constants;
    std::array<Words, BindingCount> input;
    Words work;
    Words output;
};

static void read_exact(std::ifstream &stream, void *data, size_t bytes)
{
    require(static_cast<bool>(stream.read(static_cast<char *>(data), bytes)), "fixture shortened");
}

static Words words(std::ifstream &stream)
{
    uint32_t count;
    read_exact(stream, &count, sizeof(count));
    require(count > 0 && count < 1'000'000, "invalid fixture size");
    Words result(count);
    read_exact(stream, result.data(), result.size() * sizeof(uint32_t));
    return result;
}

static Fixture load_fixture(const std::string &path)
{
    std::ifstream stream(path, std::ios::binary);
    require(static_cast<bool>(stream), "fixture not found");
    uint32_t magic;
    uint32_t groups;
    read_exact(stream, &magic, sizeof(magic));
    read_exact(stream, &groups, sizeof(groups));
    require(magic == 0x46334601 && groups >= 1 && groups <= 8, "unknown fixture");
    Fixture fixture = {};
    fixture.groups = groups;
    read_exact(stream, fixture.constants.data(), sizeof(fixture.constants));
    for (auto &field : fixture.input)
        field = words(stream);
    fixture.work = words(stream);
    fixture.output = words(stream);
    require(fixture.work.size() == fixture.input[Workspace].size(), "workspace size mismatch");
    require(fixture.output.size() == fixture.input[Output].size(), "output size mismatch");
    require(stream.peek() == std::ifstream::traits_type::eof(), "unexpected fixture suffix");
    return fixture;
}

static ComPtr<ID3D12Device> get_device(unsigned vendor, unsigned device_id)
{
    ComPtr<IDXGIFactory4> factory;
    check(CreateDXGIFactory2(0, IID_PPV_ARGS(&factory)), "CreateDXGIFactory2");
    for (UINT index = 0; ; ++index) {
        ComPtr<IDXGIAdapter1> adapter;
        const HRESULT result = factory->EnumAdapters1(index, &adapter);
        if (result == DXGI_ERROR_NOT_FOUND)
            fail("required physical adapter absent");
        check(result, "EnumAdapters1");
        DXGI_ADAPTER_DESC1 info = {};
        check(adapter->GetDesc1(&info), "GetDesc1");
        if ((info.Flags & DXGI_ADAPTER_FLAG_SOFTWARE) || info.VendorId != vendor || info.DeviceId != device_id)
            continue;
        ComPtr<ID3D12Device> device;
        check(D3D12CreateDevice(adapter.Get(), D3D_FEATURE_LEVEL_12_0, IID_PPV_ARGS(&device)), "D3D12CreateDevice");
        D3D12_FEATURE_DATA_SHADER_MODEL sm = {D3D_SHADER_MODEL_6_6};
        check(device->CheckFeatureSupport(D3D12_FEATURE_SHADER_MODEL, &sm, sizeof(sm)), "shader model");
        require(sm.HighestShaderModel >= D3D_SHADER_MODEL_6_6, "Shader Model 6.6 required");
        D3D12_FEATURE_DATA_D3D12_OPTIONS options = {};
        check(device->CheckFeatureSupport(D3D12_FEATURE_D3D12_OPTIONS, &options, sizeof(options)), "binding options");
        require(options.ResourceBindingTier == D3D12_RESOURCE_BINDING_TIER_3, "tier-three descriptor heap required");
        for (DXGI_FORMAT format : {DXGI_FORMAT_R32_UINT, DXGI_FORMAT_R32G32B32A32_UINT}) {
            D3D12_FEATURE_DATA_FORMAT_SUPPORT support = {format, {}, {}};
            check(device->CheckFeatureSupport(D3D12_FEATURE_FORMAT_SUPPORT, &support, sizeof(support)), "format support");
            const unsigned loads_stores = D3D12_FORMAT_SUPPORT2_UAV_TYPED_LOAD | D3D12_FORMAT_SUPPORT2_UAV_TYPED_STORE;
            require((support.Support2 & loads_stores) == loads_stores, "typed UAV load/store unavailable");
        }
        std::printf("ADAPTER %04x:%04x flags=%x shader_model=%x binding=%d\n",
                    info.VendorId, info.DeviceId, info.Flags, sm.HighestShaderModel, options.ResourceBindingTier);
        return device;
    }
}

static ComPtr<ID3D12RootSignature> root_signature(ID3D12Device *device)
{
    D3D12_ROOT_PARAMETER1 args[2] = {};
    args[0].ParameterType = D3D12_ROOT_PARAMETER_TYPE_32BIT_CONSTANTS;
    args[0].Constants = {0, 0, 8};
    args[1].ParameterType = D3D12_ROOT_PARAMETER_TYPE_SRV;
    args[1].Descriptor = {252, 1, D3D12_ROOT_DESCRIPTOR_FLAG_NONE};
    D3D12_VERSIONED_ROOT_SIGNATURE_DESC desc = {};
    desc.Version = D3D_ROOT_SIGNATURE_VERSION_1_1;
    desc.Desc_1_1.NumParameters = 2;
    desc.Desc_1_1.pParameters = args;
    desc.Desc_1_1.Flags = D3D12_ROOT_SIGNATURE_FLAG_CBV_SRV_UAV_HEAP_DIRECTLY_INDEXED;
    ComPtr<ID3DBlob> root_blob, errors;
    check(D3D12SerializeVersionedRootSignature(&desc, &root_blob, &errors), "serialize root");
    ComPtr<ID3D12RootSignature> root;
    check(device->CreateRootSignature(0, root_blob->GetBufferPointer(), root_blob->GetBufferSize(),
                                      IID_PPV_ARGS(&root)), "CreateRootSignature");
    return root;
}

static Shader shader_from_file(ID3D12Device *device, ID3D12RootSignature *root, const char *path)
{
    std::ifstream stream(path, std::ios::binary);
    std::vector<char> code((std::istreambuf_iterator<char>(stream)), std::istreambuf_iterator<char>());
    require(!code.empty(), "missing DXIL");
    D3D12_COMPUTE_PIPELINE_STATE_DESC desc = {};
    desc.pRootSignature = root;
    desc.CS = {code.data(), code.size()};
    Shader shader;
    check(device->CreateComputePipelineState(&desc, IID_PPV_ARGS(&shader)), "CreateComputePipelineState");
    return shader;
}

static Buffer buffer(ID3D12Device *device, size_t bytes, D3D12_HEAP_TYPE type,
                     D3D12_RESOURCE_STATES state, D3D12_RESOURCE_FLAGS flags = D3D12_RESOURCE_FLAG_NONE)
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
    desc.SampleDesc = {1, 0};
    desc.Layout = D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
    desc.Flags = flags;
    Buffer result;
    check(device->CreateCommittedResource(&heap, D3D12_HEAP_FLAG_NONE, &desc, state, nullptr,
                                          IID_PPV_ARGS(&result)), "CreateCommittedResource");
    return result;
}

static void transition(ID3D12GraphicsCommandList *list, ID3D12Resource *resource,
                       D3D12_RESOURCE_STATES before, D3D12_RESOURCE_STATES after)
{
    D3D12_RESOURCE_BARRIER barrier = {};
    barrier.Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
    barrier.Transition = {resource, D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES, before, after};
    list->ResourceBarrier(1, &barrier);
}

struct Jobs {
    ComPtr<ID3D12CommandQueue> queue;
    ComPtr<ID3D12CommandAllocator> allocator;
    ComPtr<ID3D12GraphicsCommandList> list;
    ComPtr<ID3D12Fence> fence;
    UINT64 submitted = 0;

    explicit Jobs(ID3D12Device *device)
    {
        D3D12_COMMAND_QUEUE_DESC desc = {};
        desc.Type = D3D12_COMMAND_LIST_TYPE_DIRECT;
        check(device->CreateCommandQueue(&desc, IID_PPV_ARGS(&queue)), "CreateCommandQueue");
        check(device->CreateCommandAllocator(desc.Type, IID_PPV_ARGS(&allocator)), "CreateCommandAllocator");
        check(device->CreateCommandList(0, desc.Type, allocator.Get(), nullptr, IID_PPV_ARGS(&list)), "CreateCommandList");
        check(list->Close(), "close empty command list");
        check(device->CreateFence(0, D3D12_FENCE_FLAG_NONE, IID_PPV_ARGS(&fence)), "CreateFence");
    }

    void begin()
    {
        check(allocator->Reset(), "reset allocator");
        check(list->Reset(allocator.Get(), nullptr), "reset command list");
    }

    void submit(ID3D12Device *device)
    {
        check(list->Close(), "close command list");
        ID3D12CommandList *lists[] = {list.Get()};
        queue->ExecuteCommandLists(1, lists);
        check(queue->Signal(fence.Get(), ++submitted), "signal fence");
        const ULONGLONG start = GetTickCount64();
        while (fence->GetCompletedValue() < submitted) {
            check(device->GetDeviceRemovedReason(), "running device");
            require(GetTickCount64() - start < 15000, "ordinary dispatch timed out");
            Sleep(1);
        }
        check(device->GetDeviceRemovedReason(), "completed device");
    }
};

struct Resources {
    std::array<Buffer, BindingCount> gpu, upload;
    Buffer work_back, out_back;
    ComPtr<ID3D12DescriptorHeap> heap;

    Resources(ID3D12Device *device, Jobs &jobs, const Fixture &fixture, DWORD heap_size)
    {
        D3D12_DESCRIPTOR_HEAP_DESC desc = {};
        desc.Type = D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV;
        desc.NumDescriptors = heap_size;
        desc.Flags = D3D12_DESCRIPTOR_HEAP_FLAG_SHADER_VISIBLE;
        check(device->CreateDescriptorHeap(&desc, IID_PPV_ARGS(&heap)), "CreateDescriptorHeap");
        auto base = heap->GetCPUDescriptorHandleForHeapStart();
        const auto step = device->GetDescriptorHandleIncrementSize(desc.Type);

        jobs.begin();
        for (unsigned i = 0; i < BindingCount; ++i) {
            const bool uav = i != Tables && i != Cb;
            const auto &data = fixture.input[i];
            const size_t bytes = data.size() * sizeof(uint32_t);
            gpu[i] = buffer(device, bytes, D3D12_HEAP_TYPE_DEFAULT, D3D12_RESOURCE_STATE_COPY_DEST,
                            uav ? D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS : D3D12_RESOURCE_FLAG_NONE);
            upload[i] = buffer(device, bytes, D3D12_HEAP_TYPE_UPLOAD, D3D12_RESOURCE_STATE_GENERIC_READ);
            const D3D12_RANGE empty = {0, 0};
            void *mapped = nullptr;
            check(upload[i]->Map(0, &empty, &mapped), "map upload");
            std::memcpy(mapped, data.data(), bytes);
            const D3D12_RANGE written = {0, bytes};
            upload[i]->Unmap(0, &written);

            jobs.list->CopyBufferRegion(gpu[i].Get(), 0, upload[i].Get(), 0, bytes);
            transition(jobs.list.Get(), gpu[i].Get(), D3D12_RESOURCE_STATE_COPY_DEST, uav ? uav_state : read_state);
        }

        const auto add_uav = [&](unsigned index, Binding resource, bool packed) {
            const unsigned components = packed ? 4 : 1;
            const auto count = fixture.input[resource].size();
            require(count % components == 0, "typed buffer width");
            D3D12_UNORDERED_ACCESS_VIEW_DESC view = {};
            view.Format = packed ? DXGI_FORMAT_R32G32B32A32_UINT : DXGI_FORMAT_R32_UINT;
            view.ViewDimension = D3D12_UAV_DIMENSION_BUFFER;
            view.Buffer.NumElements = static_cast<UINT>(count / components);
            device->CreateUnorderedAccessView(gpu[resource].Get(), nullptr, &view, {base.ptr + step * index});
        };
        add_uav(1, Workspace, true);
        add_uav(2, Headers, true);
        add_uav(3, Constants, true);
        add_uav(4, Workspace, false);
        add_uav(5, Controls, true);
        add_uav(6, Output, false);
        add_uav(7, Program, false);
        D3D12_SHADER_RESOURCE_VIEW_DESC view = {};
        view.Format = DXGI_FORMAT_R32_TYPELESS;
        view.ViewDimension = D3D12_SRV_DIMENSION_BUFFER;
        view.Shader4ComponentMapping = D3D12_DEFAULT_SHADER_4_COMPONENT_MAPPING;
        view.Buffer.NumElements = static_cast<UINT>(fixture.input[Cb].size());
        view.Buffer.Flags = D3D12_BUFFER_SRV_FLAG_RAW;
        device->CreateShaderResourceView(gpu[Cb].Get(), &view, {base.ptr + step * 8});
        const auto heap_view_slot = heap_size - 1u - (1u << 17u) - (1u << 18u);
        device->CreateShaderResourceView(gpu[Cb].Get(), &view, {base.ptr + step * heap_view_slot});

        work_back = buffer(device, fixture.work.size() * sizeof(uint32_t), D3D12_HEAP_TYPE_READBACK, D3D12_RESOURCE_STATE_COPY_DEST);
        out_back = buffer(device, fixture.output.size() * sizeof(uint32_t), D3D12_HEAP_TYPE_READBACK, D3D12_RESOURCE_STATE_COPY_DEST);
        jobs.submit(device);
    }

    void bind(ID3D12GraphicsCommandList *list, ID3D12RootSignature *root, const Fixture &fixture)
    {
        ID3D12DescriptorHeap *heaps[] = {heap.Get()};
        list->SetDescriptorHeaps(1, heaps);
        list->SetComputeRootSignature(root);
        list->SetComputeRoot32BitConstants(0, static_cast<UINT>(fixture.constants.size()), fixture.constants.data(), 0);
        list->SetComputeRootShaderResourceView(1, gpu[Tables]->GetGPUVirtualAddress());
    }

    void reset(ID3D12GraphicsCommandList *list, const Fixture &fixture)
    {
        for (Binding index : {Workspace, Output}) {
            transition(list, gpu[index].Get(), uav_state, D3D12_RESOURCE_STATE_COPY_DEST);
            list->CopyBufferRegion(gpu[index].Get(), 0, upload[index].Get(), 0, fixture.input[index].size() * sizeof(uint32_t));
            transition(list, gpu[index].Get(), D3D12_RESOURCE_STATE_COPY_DEST, uav_state);
        }
    }

    void copy_back(ID3D12GraphicsCommandList *list, const Fixture &fixture)
    {
        for (Binding index : {Workspace, Output}) {
            transition(list, gpu[index].Get(), uav_state, D3D12_RESOURCE_STATE_COPY_SOURCE);
            list->CopyBufferRegion(index == Workspace ? work_back.Get() : out_back.Get(), 0,
                                   gpu[index].Get(), 0, fixture.input[index].size() * sizeof(uint32_t));
            transition(list, gpu[index].Get(), D3D12_RESOURCE_STATE_COPY_SOURCE, uav_state);
        }
    }
};

template <class T>
static std::vector<T> read_back(ID3D12Resource *resource, size_t count)
{
    const D3D12_RANGE range = {0, count * sizeof(T)};
    void *data = nullptr;
    check(resource->Map(0, &range, &data), "map readback");
    const auto *begin = static_cast<const T *>(data);
    std::vector<T> values(begin, begin + count);
    const D3D12_RANGE empty = {0, 0};
    resource->Unmap(0, &empty);
    return values;
}

static unsigned compare(std::ofstream &rows, const std::string &fixture, const char *role,
                        unsigned iteration, const char *name, const Words &want, const Words &got)
{
    unsigned mismatches = 0;
    size_t first = want.size();
    for (size_t i = 0; i < want.size(); ++i) {
        if (want[i] == got[i])
            continue;
        ++mismatches;
        first = std::min(first, i);
    }
    rows << fixture << '\t' << role << '\t' << iteration << '\t' << name << '\t'
         << want.size() << '\t' << mismatches;
    if (mismatches)
        rows << '\t' << first << '\t' << want[first] << '\t' << got[first];
    else
        rows << "\t-\t-\t-";
    rows << '\n';
    return mismatches;
}

static bool readcheck(ID3D12Device *device, Jobs &jobs, ID3D12RootSignature *root, Resources &resources,
                      const Fixture &fixture, const std::string &name, const char *role, Shader &shader,
                      unsigned iteration, std::ofstream &rows, std::ofstream *raw)
{
    jobs.begin();
    resources.reset(jobs.list.Get(), fixture);
    resources.bind(jobs.list.Get(), root, fixture);
    jobs.list->SetPipelineState(shader.Get());
    jobs.list->Dispatch(fixture.groups, 1, 1);
    resources.copy_back(jobs.list.Get(), fixture);
    jobs.submit(device);
    const auto work = read_back<uint32_t>(resources.work_back.Get(), fixture.work.size());
    const auto output = read_back<uint32_t>(resources.out_back.Get(), fixture.output.size());
    if (raw) {
        raw->write(reinterpret_cast<const char *>(work.data()), work.size() * sizeof(uint32_t));
        raw->write(reinterpret_cast<const char *>(output.data()), output.size() * sizeof(uint32_t));
    }
    const auto work_bad = compare(rows, name, role, iteration, "workspace", fixture.work, work);
    const auto output_bad = compare(rows, name, role, iteration, "output", fixture.output, output);
    return work_bad == 0 && output_bad == 0;
}

static void conversion_probe(ID3D12Device *device, ID3D12RootSignature *root, Shader &shader,
                             Fixture fixture, const std::string &dir, DWORD heap_size)
{
    const std::array<uint32_t, 8> inputs = {0x3f803000, 0xbf803000, 0x3f801000, 0xbf801000,
                                            0x3f802000, 0xbf802000, 0x387bc000, 0xb87bc000};
    fixture.constants = inputs;
    Jobs jobs(device);
    Resources resources(device, jobs, fixture, heap_size);
    jobs.begin();
    resources.bind(jobs.list.Get(), root, fixture);
    jobs.list->SetPipelineState(shader.Get());
    jobs.list->Dispatch(1, 1, 1);
    resources.copy_back(jobs.list.Get(), fixture);
    jobs.submit(device);
    const auto output = read_back<uint32_t>(resources.out_back.Get(), fixture.output.size());
    std::ofstream results(dir + "\\conversion.tsv");
    require(static_cast<bool>(results), "open conversion results");
    results << "binary32\tbinary16\n" << std::hex;
    for (unsigned i = 0; i < inputs.size(); ++i)
        results << inputs[i] << '\t' << output[i + 8] << '\n';
}

static void timing(ID3D12Device *device, Jobs &jobs, ID3D12RootSignature *root, Resources &resources,
                   const Fixture &fixture, const std::string &name, std::array<Shader, 2> &shaders,
                   std::ofstream &measured)
{
    D3D12_QUERY_HEAP_DESC desc = {D3D12_QUERY_HEAP_TYPE_TIMESTAMP, query_count, 0};
    ComPtr<ID3D12QueryHeap> queries;
    check(device->CreateQueryHeap(&desc, IID_PPV_ARGS(&queries)), "CreateQueryHeap");
    const auto back = buffer(device, query_count * sizeof(uint64_t), D3D12_HEAP_TYPE_READBACK, D3D12_RESOURCE_STATE_COPY_DEST);
    D3D12_RESOURCE_BARRIER barrier = {};
    barrier.Type = D3D12_RESOURCE_BARRIER_TYPE_UAV; // all mutable resources in this dispatch
    UINT64 hz;
    check(jobs.queue->GetTimestampFrequency(&hz), "GetTimestampFrequency");
    require(hz > 0, "invalid timestamp frequency");

    for (unsigned pass = 0; pass < 2; ++pass) {
        jobs.begin();
        resources.reset(jobs.list.Get(), fixture);
        resources.bind(jobs.list.Get(), root, fixture);
        for (unsigned pair = 0; pair < warmup_pairs + measured_pairs; ++pair) {
            const unsigned first = (pass + pair) % 2;
            for (unsigned item = 0; item < 2; ++item) {
                const unsigned tick = pair * 4 + item * 2;
                jobs.list->SetPipelineState(shaders[first ^ item].Get());
                jobs.list->EndQuery(queries.Get(), D3D12_QUERY_TYPE_TIMESTAMP, tick);
                jobs.list->Dispatch(fixture.groups, 1, 1);
                jobs.list->EndQuery(queries.Get(), D3D12_QUERY_TYPE_TIMESTAMP, tick + 1);
                jobs.list->ResourceBarrier(1, &barrier);
            }
        }
        jobs.list->ResolveQueryData(queries.Get(), D3D12_QUERY_TYPE_TIMESTAMP, 0, query_count, back.Get(), 0);
        resources.copy_back(jobs.list.Get(), fixture);
        jobs.submit(device);
        require(read_back<uint32_t>(resources.work_back.Get(), fixture.work.size()) == fixture.work,
                "timed sequence workspace mismatch");
        require(read_back<uint32_t>(resources.out_back.Get(), fixture.output.size()) == fixture.output,
                "timed sequence output mismatch");

        const auto ticks = read_back<uint64_t>(back.Get(), query_count);
        for (unsigned pair = warmup_pairs; pair < warmup_pairs + measured_pairs; ++pair) {
            const uint64_t *q = &ticks[4 * pair];
            const unsigned first = (pass + pair) % 2;
            const bool valid = q[0] < q[1] && q[1] <= q[2] && q[2] < q[3];
            const uint64_t front = q[1] >= q[0] ? q[1] - q[0] : 0;
            const uint64_t tail = q[3] >= q[2] ? q[3] - q[2] : 0;
            measured << name << '\t' << pass << '\t' << pair - warmup_pairs << '\t'
                     << (first == 0 ? "AB" : "BA") << '\t' << hz << '\t'
                     << (first == 0 ? front : tail) << '\t' << (first == 0 ? tail : front) << '\t'
                     << valid << '\t' << q[0] << '\t' << q[1] << '\t' << q[2] << '\t' << q[3] << '\n';
        }
    }
}

int main(int argc, char **argv)
{
    require(argc >= 9,
            "usage: formula.exe VENDOR DEVICE HEAP_SIZE MAINLINE_DXIL PR_DXIL OUT_DIR probe|values|diagnostic|time FIXTURE...");
    const auto vendor = std::strtoul(argv[1], nullptr, 16);
    const auto device_id = std::strtoul(argv[2], nullptr, 16);
    const auto heap_size = std::strtoul(argv[3], nullptr, 10);
    require(heap_size == 1'000'000 || heap_size == 2'097'152, "invalid descriptor heap size");
    const std::string dir = argv[6];
    const std::string mode = argv[7];
    require(mode == "probe" || mode == "values" || mode == "diagnostic" || mode == "time", "invalid run type");
    auto device = get_device(vendor, device_id);
    auto root = root_signature(device.Get());
    if (mode == "probe") {
        auto shader = shader_from_file(device.Get(), root.Get(), argv[4]);
        conversion_probe(device.Get(), root.Get(), shader, load_fixture(argv[8]), dir, heap_size);
        std::puts("COMPLETE calibration");
        return 0;
    }
    std::array<Shader, 2> shaders = {shader_from_file(device.Get(), root.Get(), argv[4]),
                                     shader_from_file(device.Get(), root.Get(), argv[5])};
    Jobs jobs(device.Get());
    std::ofstream comparisons(dir + "\\readbacks.tsv");
    std::ofstream measured(dir + "\\timing.tsv");
    require(comparisons && measured, "output path");
    comparisons << "fixture\trole\titeration\tbuffer\twords\tmismatches\tfirst_index\texpected\tactual\n";
    measured << "fixture\tpass\tpair\torder\thz\tmainline_ticks\tpr_ticks\tvalid\tfirst_start\tfirst_stop\tsecond_start\tsecond_stop\n";

    bool okay = true;
    for (int arg = 8; arg < argc; ++arg) {
        const std::string path = argv[arg];
        const size_t slash = path.find_last_of("\\/");
        const std::string stem = path.substr(slash + 1, path.size() - (slash + 1) - 4);
        const bool diagnostic = stem.starts_with("slot-");
        require(diagnostic == (mode == "diagnostic"), "fixture does not match the run type");
        if (mode == "time")
            require(stem.starts_with("short-") || stem.starts_with("long-"), "fixture is not in the timing suite");
        const auto fixture = load_fixture(path);
        Resources resources(device.Get(), jobs, fixture, heap_size);
        const unsigned replicas = diagnostic ? 12 : mode == "values" ? 3 : 1;
        bool fixture_matches = true;
        for (unsigned variant = 0; variant < 2; ++variant) {
            const char *role = variant ? "pr" : "mainline";
            std::ofstream raw(dir + "\\" + stem + "-" + role + ".bin", std::ios::binary);
            require(static_cast<bool>(raw), "open binary readbacks");
            for (unsigned run = 0; run < replicas; ++run) {
                const bool matched = readcheck(device.Get(), jobs, root.Get(), resources, fixture, stem, role,
                                               shaders[variant], run, comparisons, &raw);
                if (variant || !diagnostic)
                    fixture_matches = fixture_matches && matched;
            }
        }
        comparisons.flush();
        if (mode == "time" && fixture_matches) {
            timing(device.Get(), jobs, root.Get(), resources, fixture, stem, shaders, measured);
            measured.flush();
        }
        std::printf("FIXTURE %s groups=%u checked=%s\n", stem.c_str(), fixture.groups, fixture_matches ? "yes" : "mismatch");
        std::fflush(stdout);
        okay = okay && fixture_matches;
    }
    std::printf("COMPLETE %s fixtures=%d checked=%s\n", mode.c_str(), argc - 8, okay ? "yes" : "mismatch");
    return okay ? 0 : 2;
}
