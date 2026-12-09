"""Run a small HIP code object with ordinary module APIs and read back its results."""
import argparse
import ctypes as C
from contextlib import ExitStack
from pathlib import Path

from fp_oracle import SEED, cases, equal, model


def run(path, inputs, device_index):
    hip = C.CDLL("libamdhip64.so.7")
    int_p = C.POINTER(C.c_int)
    void_p = C.c_void_p
    void_pp = C.POINTER(void_p)
    u = C.c_uint
    hip.hipGetErrorString.argtypes = [C.c_int]
    hip.hipGetErrorString.restype = C.c_char_p

    def api(name, *args):
        fn = getattr(hip, name)
        fn.argtypes = args
        fn.restype = C.c_int

        def checked(*values):
            status = fn(*values)
            if status:
                reason = hip.hipGetErrorString(status).decode()
                raise RuntimeError(f"{name} -> {status} ({reason})")

        return checked

    api("hipInit", u)(0)
    device_count = C.c_int()
    api("hipGetDeviceCount", int_p)(C.byref(device_count))
    if not 0 <= device_index < device_count.value:
        raise RuntimeError(f"HIP device {device_index} is unavailable")
    api("hipSetDevice", C.c_int)(device_index)
    name = C.create_string_buffer(128)
    pci = C.create_string_buffer(32)
    api("hipDeviceGetName", C.c_char_p, C.c_int, C.c_int)(name, len(name), device_index)
    api("hipDeviceGetPCIBusId", C.c_char_p, C.c_int, C.c_int)(pci, len(pci), device_index)
    print(f"HIP device={name.value.decode()} BDF={pci.value.decode()} count={device_count.value}")

    with ExitStack() as cleanup:
        mod = void_p()
        api("hipModuleLoad", void_pp, C.c_char_p)(C.byref(mod), bytes(path))
        cleanup.callback(api("hipModuleUnload", void_p), mod)
        func = void_p()
        api("hipModuleGetFunction", void_pp, void_p, C.c_char_p)(C.byref(func), mod, b"fmac_probe")

        count = len(inputs)
        triplet_array = C.c_uint32 * (count * 3)
        host_in = triplet_array(*(x for triple in inputs for x in triple))
        host_out = triplet_array()
        buffer_size = C.sizeof(host_in)
        malloc = api("hipMalloc", void_pp, C.c_size_t)
        free = api("hipFree", void_p)
        device_in, device_out = void_p(), void_p()
        for pointer in [device_in, device_out]:
            malloc(C.byref(pointer), buffer_size)
            cleanup.callback(free, pointer)
        copy = api("hipMemcpy", void_p, void_p, C.c_size_t, C.c_int)
        copy(device_in, host_in, buffer_size, 1)

        n = C.c_uint32(count)
        args = (void_p * 3)(*(C.cast(C.byref(arg), void_p) for arg in [device_in, device_out, n]))
        launch = api("hipModuleLaunchKernel", void_p, u, u, u, u, u, u, u, void_p, void_pp, void_pp)
        launch(func, (count + 63) // 64, 1, 1, 64, 1, 1, 0, None, args, None)
        api("hipDeviceSynchronize")()
        copy(host_out, device_out, buffer_size, 2)
        return [tuple(host_out[i : i + 3]) for i in range(0, count * 3, 3)]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("module", type=Path)
    parser.add_argument("--device", type=int, default=0)
    parser.add_argument("--table", type=Path, required=True)
    parser.add_argument("--larp-inputs", type=Path, required=True)
    opts = parser.parse_args()
    tests = cases()
    data = run(opts.module, [x for _, x in tests], opts.device)
    results = []
    bad = [0, 0, 0]
    differentiate = 0
    for (label, operands), actual in zip(tests, data, strict=True):
        expected = [
            model(*operands, fused=True, legacy=True),
            model(*operands, fused=True, legacy=False),
            model(*operands, fused=False, legacy=True),
        ]
        for i, (got, want) in enumerate(zip(actual, expected, strict=True)):
            bad[i] += not equal(want, got)
        differentiate += not equal(actual[0], actual[2])
        results.append("\t".join([label, *(f"{x:08x}" for x in [*operands, *actual, *expected])]))

    fields = "case a b c legacy_gpu regular_gpu separate_gpu legacy_model regular_model separate_model"
    opts.table.write_text("\t".join(fields.split()) + "\n" + "\n".join(results) + "\n")
    opts.larp_inputs.write_text("\n".join("\t".join(f"{x:08x}" for x in args) for _, args in tests) + "\n")
    print(f"seed={SEED} cases={len(tests)} fused_legacy_vs_separate={differentiate} "
          f"oracle_mismatches_legacy_regular_separate={bad}")
    print("\n".join(results[:3]))


if __name__ == "__main__":
    main()
