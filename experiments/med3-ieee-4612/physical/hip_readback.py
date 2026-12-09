#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Launch the finite set of tiny MED3 probes using normal HIP module APIs."""

import argparse
from contextlib import ExitStack
import csv
import ctypes as C
import hashlib
from pathlib import Path

from cases import cases


HERE = Path(__file__).resolve().parent
OUT_WORDS = 8


def bind(hip, name, *types):
    function = getattr(hip, name)
    function.argtypes = types
    function.restype = C.c_int

    def invoke(*values):
        status = function(*values)
        if status:
            raise RuntimeError(f"{name}: {status} ({hip.hipGetErrorString(status).decode()})")

    return invoke


def driver(build, output, device_index, selected, *, probe_cases=None):
    hip = C.CDLL("libamdhip64.so.7")
    hip.hipGetErrorString.argtypes = [C.c_int]
    hip.hipGetErrorString.restype = C.c_char_p
    u32 = C.c_uint32
    ptr = C.c_void_p
    ptr_ptr = C.POINTER(ptr)
    integer_ptr = C.POINTER(C.c_int)
    bind(hip, "hipInit", u32)(0)
    devices, version = C.c_int(), C.c_int()
    bind(hip, "hipGetDeviceCount", integer_ptr)(C.byref(devices))
    bind(hip, "hipRuntimeGetVersion", integer_ptr)(C.byref(version))
    assert 0 <= device_index < devices.value
    bind(hip, "hipSetDevice", C.c_int)(device_index)
    name, bdf = C.create_string_buffer(128), C.create_string_buffer(32)
    bind(hip, "hipDeviceGetName", C.c_char_p, C.c_int, C.c_int)(name, len(name), device_index)
    bind(hip, "hipDeviceGetPCIBusId", C.c_char_p, C.c_int, C.c_int)(bdf, len(bdf), device_index)
    pci = bdf.value.decode()
    path = Path("/sys/bus/pci/devices") / pci
    vendor = int((path / "vendor").read_text(), 16)
    device = int((path / "device").read_text(), 16)
    assert (vendor, device) == (0x1002, 0x13c0), f"unexpected PCI device {vendor:04x}:{device:04x}"
    print(f"HIP {version.value}, {name.value.decode()}, {pci} AMD {vendor:04x}:{device:04x}")

    tests = list(cases() if probe_cases is None else probe_cases)
    num_cases = u32(len(tests))
    in_words = (u32 * (3 * len(tests)))(*(value for _, triple in tests for value in triple))
    out_words = (u32 * (OUT_WORDS * len(tests)))()
    malloc = bind(hip, "hipMalloc", ptr_ptr, C.c_size_t)
    free = bind(hip, "hipFree", ptr)
    copy = bind(hip, "hipMemcpy", ptr, ptr, C.c_size_t, C.c_int)
    load = bind(hip, "hipModuleLoad", ptr_ptr, C.c_char_p)
    unload = bind(hip, "hipModuleUnload", ptr)
    get_kernel = bind(hip, "hipModuleGetFunction", ptr_ptr, ptr, C.c_char_p)
    launch = bind(hip, "hipModuleLaunchKernel", ptr, u32, u32, u32, u32, u32, u32, u32, ptr, ptr_ptr, ptr_ptr)
    sync = bind(hip, "hipDeviceSynchronize")

    with ExitStack() as cleanup, (build / "manifest.tsv").open(encoding="utf-8") as manifest, \
         output.open("w", newline="", encoding="utf-8") as file:
        device_in, device_out = ptr(), ptr()
        for address, size in ((device_in, C.sizeof(in_words)), (device_out, C.sizeof(out_words))):
            malloc(C.byref(address), size)
            cleanup.callback(free, address)
        copy(device_in, in_words, C.sizeof(in_words), 1)
        argv = (ptr * 3)(*(C.cast(C.byref(arg), ptr) for arg in (device_in, device_out, num_cases)))
        writer = csv.writer(file, delimiter="\t", lineterminator="\n")
        writer.writerow(["wave", "requested_ieee", "requested_dx10", "requested_denorm", "mode", "lane", "case",
                         "a", "b", "c", "med3", "min3", "min_ab", "max_ab", "nested_min", "nested_med"])
        count = 0
        for row in csv.DictReader(manifest, delimiter="\t"):
            requested = [int(row[key]) for key in ("wave", "ieee", "dx10", "denorm")]
            wave, ieee, dx10, denorm = requested
            module = build / row["code_object"]
            if selected and module.stem not in selected:
                continue
            assert hashlib.sha256(module.read_bytes()).hexdigest() == row["sha256"]
            with ExitStack() as code_object:
                handle, kernel = ptr(), ptr()
                load(C.byref(handle), bytes(module.resolve()))
                code_object.callback(unload, handle)
                get_kernel(C.byref(kernel), handle, b"med3_probe")
                launch(kernel, (len(tests) + 63) // 64, 1, 1, 64, 1, 1, 0, None, argv, None)
                sync()
                copy(out_words, device_out, C.sizeof(out_words), 2)

                modes = set()
                for index, (name, triple) in enumerate(tests):
                    med, least, lo, hi, nested_min, nested_med, mode, lane = out_words[index * 8:index * 8 + 8]
                    assert lane == index % wave, (module, index, lane)
                    modes.add(mode)
                    writer.writerow([*requested, f"{mode:08x}", lane, name,
                                     *(f"{v:08x}" for v in (*triple, med, least, lo, hi, nested_min, nested_med))])
                mode, = modes
                actual = ((mode >> 9) & 1, (mode >> 8) & 1, (mode >> 4) & 3)
                print(f"{module.stem}: MODE={mode:08x} ieee/dx10/denorm={actual} lane span=0..{wave - 1}", flush=True)
                assert actual == (ieee, dx10, denorm), module
                count += 1
        assert count > 0
        print(f"{count} code objects × {len(tests)} ordered inputs")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, default=HERE / "build")
    parser.add_argument("--output", type=Path, default=HERE / "hip.tsv")
    parser.add_argument("--device", type=int, default=0)
    parser.add_argument("--only", action="append", help="name of one preset without extension")
    args = parser.parse_args()
    driver(args.build, args.output, args.device, args.only)


if __name__ == "__main__":
    main()
