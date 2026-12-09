#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Read mode and MED3 bits on physical gfx1036 from one loaded module."""

import argparse
from contextlib import ExitStack
import csv
import ctypes as C
import hashlib
from itertools import product
from pathlib import Path


HERE = Path(__file__).resolve().parent
ROWS = 128
SENTINEL = 0xa5a5a5a5
NEG, POS = 0xbf800000, 0x3f800000
TRIPLES = tuple(
    (position, sign, numbers[:position] + (nan,) + numbers[position:])
    for sign, nan in (("positive", 0x7f812345), ("negative", 0xff823456))
    for position, numbers in product(range(3), ((NEG, POS), (POS, NEG)))
)
COLUMNS = (
    "symbol", "wave", "initial", "dispatch", "requested", "sign", "nan_position", "a", "b", "c",
    "mode_entry", "mode_before_med3", "sgpr_requested", "group", "workitem", "lane", "index", "tag", "result",
)


def physical_identity(hip_call, device_index):
    bdf, version = C.create_string_buffer(32), C.c_int()
    hip_call("hipDeviceGetPCIBusId", C.c_char_p, C.c_int, C.c_int)(bdf, len(bdf), device_index)
    hip_call("hipRuntimeGetVersion", C.POINTER(C.c_int))(C.byref(version))
    node = Path("/sys/bus/pci/devices") / bdf.value.decode()
    vendor, device, revision = (int((node / key).read_text(), 16) for key in ("vendor", "device", "revision"))
    gc = tuple(int((node / "ip_discovery/die/0/GC/0" / key).read_text()) for key in ("major", "minor", "revision"))
    assert (vendor, device, gc) == (0x1002, 0x13c0, (10, 3, 6)), (vendor, device, gc)
    print(f"HIP {version.value} PCI {vendor:04x}:{device:04x} rev {revision:02x} GC {'.'.join(map(str, gc))}")


def hip_binding():
    hip = C.CDLL("libamdhip64.so.7")
    hip.hipGetErrorString.argtypes = [C.c_int]
    hip.hipGetErrorString.restype = C.c_char_p

    def bind(name, *argtypes):
        function = getattr(hip, name)
        function.argtypes = argtypes
        function.restype = C.c_int

        def check(*values):
            error = function(*values)
            if error:
                raise RuntimeError(f"{name}: {error} ({hip.hipGetErrorString(error).decode()})")

        return check

    return bind


def submit(module, output, device_index):
    call = hip_binding()
    ptr, u32 = C.c_void_p, C.c_uint32
    ptr_ptr = C.POINTER(ptr)
    call("hipInit", u32)(0)
    call("hipSetDevice", C.c_int)(device_index)
    physical_identity(call, device_index)
    allocate = call("hipMalloc", ptr_ptr, C.c_size_t)
    free = call("hipFree", ptr)
    copy = call("hipMemcpy", ptr, ptr, C.c_size_t, C.c_int)
    memset = call("hipMemset", ptr, C.c_int, C.c_size_t)
    load = call("hipModuleLoadData", ptr_ptr, ptr)
    unload = call("hipModuleUnload", ptr)
    get_kernel = call("hipModuleGetFunction", ptr_ptr, ptr, C.c_char_p)
    launch = call("hipModuleLaunchKernel", ptr, *(u32,) * 7, ptr, ptr_ptr, ptr_ptr)
    synchronize = call("hipDeviceSynchronize")

    words_in = (u32 * (4 * ROWS))(*(
        word for i in range(ROWS) for word in (*TRIPLES[i % len(TRIPLES)][-1], 0x46120000 | i)
    ))
    words_out = (u32 * (16 * ROWS))()
    module_bytes = module.read_bytes()
    interface = C.create_string_buffer(module_bytes)
    module_sha = hashlib.sha256(module_bytes).hexdigest()

    with ExitStack() as resources, output.open("w", newline="", encoding="utf-8") as stream:
        handle, inputs, outputs = ptr(), ptr(), ptr()
        for address, size in ((inputs, C.sizeof(words_in)), (outputs, C.sizeof(words_out))):
            allocate(C.byref(address), size)
            resources.callback(free, address)
        copy(inputs, words_in, C.sizeof(words_in), 1)
        load(C.byref(handle), interface)
        resources.callback(unload, handle)
        print(f"loaded once: SHA-256 {module_sha}", flush=True)

        rows = csv.writer(stream, delimiter="\t", lineterminator="\n")
        rows.writerow(COLUMNS)
        for wave, initial in product((32, 64), (0, 1)):
            symbol = f"med3_w{wave}_i{initial}"
            kernel = ptr()
            get_kernel(C.byref(kernel), handle, symbol.encode())
            arg_ieee = u32()
            args = (ptr * 3)(*(C.cast(C.byref(value), ptr) for value in (inputs, outputs, arg_ieee)))
            for dispatch, request in enumerate((0, 1, 0)):
                arg_ieee.value = request
                memset(outputs, 0xa5, C.sizeof(words_out))
                launch(kernel, 2, 1, 1, 64, 1, 1, 0, None, args, None)
                synchronize()
                copy(words_out, outputs, C.sizeof(words_out), 2)
                log_dispatch(rows, words_out, symbol, wave, initial, dispatch, request)

    assert hashlib.sha256(module.read_bytes()).hexdigest() == module_sha


def log_dispatch(rows, words, symbol, wave, initial, dispatch, request):
    entries, effective = set(), set()
    for i in range(ROWS):
        a, b, c, tag, result, mode_start, mode_op, sgpr, lane, local, group, index, *guard = words[16 * i:16 * i + 16]
        position, sign, operands = TRIPLES[i % len(TRIPLES)]
        assert guard == [SENTINEL] * 4, (symbol, dispatch, i)
        assert (a, b, c) == operands and (tag, index) == (0x46120000 | i, i), (symbol, dispatch, i)
        assert (group, local, lane) == (i // 64, i % 64, i % wave), (symbol, dispatch, i)
        entries.add(f"{mode_start:08x}")
        effective.add(f"{mode_op:08x}")
        rows.writerow((symbol, wave, initial, dispatch, request, sign, position,
                       f"{a:08x}", f"{b:08x}", f"{c:08x}", f"{mode_start:08x}", f"{mode_op:08x}",
                       sgpr, group, local, lane, index, f"{tag:08x}", f"{result:08x}"))
    print(f"{symbol} dispatch={dispatch} requested={request}: entry={sorted(entries)} "
          f"before_med3={sorted(effective)} rows={ROWS}", flush=True)


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--module", type=Path, default=HERE / "build/med3-dispatch.hsaco")
    args.add_argument("--output", type=Path, default=HERE / "readback.tsv")
    args.add_argument("--device", type=int, default=0)
    opts = args.parse_args()
    submit(opts.module, opts.output, opts.device)


if __name__ == "__main__":
    main()
