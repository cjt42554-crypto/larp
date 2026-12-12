#!/usr/bin/env python3
"""Recompute cube readbacks and cross-check the explicit LOD operand of each captured shader."""
from argparse import ArgumentParser
import csv
import hashlib
from pathlib import Path
import re
import struct
import subprocess
import tempfile


def table(file, names, items):
    with file.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
        writer.writerow(names.split())
        writer.writerows(items)


def operand(assembly):
    calls = [s.split("  ;")[0].strip() for s in assembly.splitlines() if "call " in s and "@dx.op.sampleLevel.f32(" in s]
    call, = calls
    assert "i32 62," in call
    match = re.search(r", float (\S+)\)$", call)
    last = match[1]
    if last[0] != "%":
        assert float(last) == 0.0
        return "literal_zero", [call]
    defs = {line.strip().split(" = ")[0]: line.strip().split("  ;")[0]
            for line in assembly.splitlines() if line.strip().startswith("%") and " = " in line}
    cast = defs[last]
    value = re.fullmatch(r"%\d+ = bitcast i32 (%\d+) to float", cast)[1]
    scalar = defs[value]
    index = re.fullmatch(r"%\d+ = extractvalue %dx.types.CBufRet.i32 (%\d+), 3", scalar)[1]
    root = defs[index]
    assert "@dx.op.cbufferLoadLegacy.i32(i32 59," in root and root.endswith(", i32 0)")
    return "root_word_3", [root, scalar, cast, call]


def inspect(args):
    pixels, builds, calls = [], [], []
    args.out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as temp:
        for device, name in [("radeon", "RADV"), ("nvidia", "RTX 5060")]:
            for version in ("base", "head", "keep", "main"):
                trace = (args.logs / f"{device}-{version}-trace.log").read_text()
                assert name in trace and "vkd3d-proton" in trace and "cube LOD test skipped" not in trace
                assert ("test result: " + ("FAILED. 0 passed; 2 failed;" if version == "head" else
                                          "ok. 2 passed; 0 failed;")) in trace
                for wave in ("false", "true"):
                    wave_size = 64 if wave == "true" else 32
                    payload, = re.findall(rf"^CUBE_SHADER {wave} ([0-9a-f]+)$", trace, re.M)
                    shader = bytes.fromhex(payload)
                    assert shader[:4] == b"DXBC"
                    digest = hashlib.sha256(shader).hexdigest()
                    src = Path(temp) / "capture.dxil"
                    src.write_bytes(shader)
                    validated = subprocess.run([args.dxv, src, "-o=" + str(Path(temp) / "verified.dxil")],
                                               text=True, capture_output=True)
                    assert validated.returncode == 0 and "Validation succeeded" in validated.stdout + validated.stderr
                    assembly = subprocess.check_output([args.dxc, "-dumpbin", src], text=True)
                    origin, path = operand(assembly)
                    builds.append((device, version, wave_size, len(shader), digest, "pass", origin))
                    calls.extend((device, version, wave_size, i, step) for i, step in enumerate(path))
                    samples = re.findall(rf"^CUBE_PIXEL {wave} (\d+) (\d+) (\d+)$", trace, re.M)
                    assert len(samples) == 4
                    for face, requested, word in samples:
                        face, requested, word = int(face), int(requested), int(word)
                        actual, = struct.unpack("<f", struct.pack("<I", word))
                        physical_mip = 1 + requested
                        expected = 16 * (physical_mip + 1) + face
                        assert int(actual) == actual
                        pixels.append((device, version, wave_size, face, requested, physical_mip, expected,
                                       int(actual), f"0x{word:08x}", "match" if expected == actual else "difference"))
    table(args.out / "readback.tsv", "device version guest_wave face lod physical_mip expected actual bits outcome", pixels)
    table(args.out / "shaders.tsv", "device version guest_wave bytes sha256 dxv level_source", builds)
    table(args.out / "operands.tsv", "device version guest_wave order instruction", calls)


def verify(folder):
    def read(name):
        with (folder / (name + ".tsv")).open(newline="") as stream:
            return list(csv.DictReader(stream, delimiter="\t"))
    shaders, pixels, ir = map(read, ("shaders", "readback", "operands"))
    assert len(shaders) == 16 and len(pixels) == 64 and len(ir) == 52
    for device in ("radeon", "nvidia"):
        for wave in ("32", "64"):
            def part(table, version):
                return [r for r in table if (r["device"], r["version"], r["guest_wave"]) == (device, version, wave)]
            hashes = {}
            for version in ("base", "head", "keep", "main"):
                s, = part(shaders, version)
                assert s["dxv"] == "pass" and int(s["bytes"]) > 0
                assert len(bytes.fromhex(s["sha256"])) == 32
                hashes[version] = s["sha256"]
                chain = part(ir, version)
                assert [int(r["order"]) for r in chain] == list(range(len(chain)))
                args = "\n".join(r["instruction"] for r in chain)
                origin, rebuilt = operand(args)
                assert args == "\n".join(rebuilt)
                assert s["level_source"] == origin == ("literal_zero" if version == "head" else "root_word_3")
                rows = part(pixels, version)
                assert [(r["face"], r["lod"]) for r in rows] == [("0", "0"), ("1", "0"), ("0", "1"), ("1", "1")]
                for i, r in enumerate(rows):
                    assert int(r["physical_mip"]) == (1, 1, 2, 2)[i]
                    assert int(r["expected"]) == (32, 33, 48, 49)[i]
                    v = int(r["actual"])
                    assert v == ((32, 33, 32, 33) if version == "head" else (32, 33, 48, 49))[i]
                    assert int(r["bits"], 16) == struct.unpack("<I", struct.pack("<f", v))[0]
                    assert r["outcome"] == ("match" if v == int(r["expected"]) else "difference")
            assert hashes["base"] == hashes["keep"] != hashes["head"]
    print("Checked 64 readbacks, 16 DXV records, four byte-identical parent/fix pairs and all operand paths.")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Enable assertions")
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("--logs", type=Path)
    cli.add_argument("--dxc", default="dxc")
    cli.add_argument("--dxv", default="dxv")
    cli.add_argument("--out", type=Path, default=Path(__file__).resolve().parent / "evidence")
    options = cli.parse_args()
    if options.logs:
        inspect(options)
    verify(options.out)
