"""Run ordinary HIP modules, preserving the exact binary16 operands and results."""

import argparse
from contextlib import ExitStack
import csv
import ctypes as C
import hashlib
import os
from pathlib import Path


EXPECTED_CORPUS = "04c40e127216d1c89c7ea36219ad20c49c5c4b371dbe3927ba95126111768638"
CONTROL_CASES = {
    "normal-half-tie": ((0x3C01, 0x1000), (0xBC01, 0x9000), "add"),
    "source-keep": ((0x0001, 0x6400), (0x8001, 0x6400), "multiply"),
    "result-keep": ((0x0400, 0x1400), (0x8400, 0x1400), "multiply"),
}


class Hip:
    def __init__(self, device_index):
        self.lib = C.CDLL("libamdhip64.so.7")
        self.lib.hipGetErrorString.argtypes = [C.c_int]
        self.lib.hipGetErrorString.restype = C.c_char_p
        self.call("hipInit", [C.c_uint], 0)
        count = C.c_int()
        self.call("hipGetDeviceCount", [C.POINTER(C.c_int)], C.byref(count))
        assert 0 <= device_index < count.value
        self.call("hipSetDevice", [C.c_int], device_index)
        name, pci = C.create_string_buffer(128), C.create_string_buffer(32)
        self.call("hipDeviceGetName", [C.c_void_p, C.c_int, C.c_int], name, len(name), device_index)
        self.call("hipDeviceGetPCIBusId", [C.c_void_p, C.c_int, C.c_int], pci, len(pci), device_index)
        version = C.c_int()
        self.call("hipRuntimeGetVersion", [C.POINTER(C.c_int)], C.byref(version))
        print(f"adapter={name.value.decode()} pci={pci.value.decode()} hip_runtime={version.value}")

    def call(self, name, types, *args):
        fn = getattr(self.lib, name)
        fn.argtypes = types
        fn.restype = C.c_int
        error = fn(*args)
        if error:
            reason = self.lib.hipGetErrorString(error).decode()
            raise RuntimeError(f"{name}: HIP error {error}: {reason}")

    def execute(self, module, function, inputs, words_out):
        vp, u32 = C.c_void_p, C.c_uint32
        vpp = C.POINTER(vp)
        count = len(inputs)
        input_count = count * len(inputs[0])
        raw_input = (u32 * input_count)(*(word for row in inputs for word in row))
        raw_output = (u32 * (count * words_out))()
        with ExitStack() as cleanup:
            handle = vp()
            self.call("hipModuleLoad", [vpp, C.c_char_p], C.byref(handle), bytes(module))
            cleanup.callback(self.call, "hipModuleUnload", [vp], handle)
            kernel = vp()
            self.call("hipModuleGetFunction", [vpp, vp, C.c_char_p], C.byref(kernel),
                      handle, function.encode())
            din, dout = vp(), vp()
            for dev, host in ((din, raw_input), (dout, raw_output)):
                self.call("hipMalloc", [vpp, C.c_size_t], C.byref(dev), C.sizeof(host))
                cleanup.callback(self.call, "hipFree", [vp], dev)
            copy_args = [vp, vp, C.c_size_t, C.c_int]
            self.call("hipMemcpy", copy_args, din, raw_input, C.sizeof(raw_input), 1)
            cnt = u32(count)
            args = (vp * 3)(*(C.cast(C.byref(arg), vp) for arg in (din, dout, cnt)))
            self.call("hipModuleLaunchKernel", [vp, *([u32] * 7), vp, vpp, vpp],
                      kernel, (count + 63) // 64, 1, 1, 64, 1, 1, 0, None, args, None)
            self.call("hipDeviceSynchronize", [])
            self.call("hipMemcpy", copy_args, raw_output, dout, C.sizeof(raw_output), 2)
        return [tuple(raw_output[i:i + words_out]) for i in range(0, len(raw_output), words_out)]


def pack(low, high):
    return tuple(a | (b << 16) for a, b in zip(low, high, strict=True))


def save_csv(path, field_names, rows):
    with path.open("w") as stream:
        writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
        writer.writerow(field_names)
        writer.writerows(rows)


def run_mode(hip, src, dest, name, cases, packed_inputs, partners):
    module = src / f"{name}.hsaco"
    control_inputs = [pack(low, high) for low, high, _ in CONTROL_CASES.values()]
    controls = hip.execute(module, "half_controls", control_inputs, 5)
    arithmetic = hip.execute(module, "half_probe", packed_inputs, 4)
    stream = []
    for (label, (_, _, role)), (add, mul, padd, pmul, mode) in zip(CONTROL_CASES.items(), controls, strict=True):
        scalar, packed = (add, padd) if role == "add" else (mul, pmul)
        stream.append((label, f"{mode:03x}", f"{scalar:04x}", f"{packed & 0xffff:04x}", f"{packed >> 16:04x}"))
    save_csv(dest / f"{name}-controls.tsv", ("case", "mode_b10", "scalar", "packed_low", "packed_high"), stream)
    rows = []
    for i, (row, (fma, fmac, packed, mode)) in enumerate(zip(cases, arithmetic, strict=True)):
        a, b, c = row
        rows.append((i, partners[i], f"{a:04x}", f"{b:04x}", f"{c:04x}",
                     f"{fma:04x}", f"{fmac:04x}", f"{packed & 0xffff:04x}", f"{packed >> 16:04x}", f"{mode:03x}"))
    save_csv(dest / f"{name}-readback.tsv",
             ("index", "packed_high_index", "a", "b", "c", "fma", "fmac", "packed_low", "packed_high", "mode_b10"), rows)
    print(name, "mode", ",".join(f"{mode:03x}" for mode in sorted({r[-1] for r in arithmetic})),
          "rows", len(rows), "controls", [(row[0], *row[2:]) for row in stream], flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("objects", type=Path)
    parser.add_argument("fixture", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--device", type=int, default=0)
    args = parser.parse_args()
    if os.environ.get("HSA_OVERRIDE_GFX_VERSION"):
        raise RuntimeError("run with the runtime's actual GPU agent target")
    assert hashlib.sha256(args.fixture.read_bytes()).hexdigest() == EXPECTED_CORPUS
    cases = [tuple(int(bits, 16) for bits in row.split()[:3])
             for row in args.fixture.read_text().splitlines() if not row.startswith("#")]
    assert len(cases) == len(set(cases)) == 3305
    partners = [(i + 997) % len(cases) for i in range(len(cases))]
    packed_inputs = [pack(row, cases[j]) for row, j in zip(cases, partners, strict=True)]
    args.out.mkdir()
    hip = Hip(args.device)
    for denorm in ("keep", "flush", "flush-out", "flush-in"):
        for rounding in ("rne", "rtz"):
            name = f"{rounding}-{denorm}"
            run_mode(hip, args.objects.resolve(), args.out, name, cases, packed_inputs, partners)


if __name__ == "__main__":
    main()
