#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Assemble, model, and insert the multidimensional first-lane fixtures."""

import argparse
from itertools import product
from pathlib import Path
import re
import subprocess
import sys


HERE = Path(__file__).resolve().parent
SHAPES = ((8, 8, 1), (16, 8, 1), (4, 8, 4))
SEEDS = (0x13570000, 0xEACE0000)
CASES = (("uniform", False), ("varying", True))
ENCODING = re.compile(r"; encoding: \[([^\]]+)\]")


def instructions(shape, varying):
    x, y, z = shape
    rows = [
        "s_waitcnt lgkmcnt(0)",
        f"v_lshlrev_b32_e32 v3, {x.bit_length()-1}, v1",
        "v_add_nc_u32_e32 v3, v0, v3",
    ]
    if z > 1:
        rows += [
            f"v_lshlrev_b32_e32 v4, {(x*y).bit_length()-1}, v2",
            "v_add_nc_u32_e32 v3, v4, v3",
        ]
    if varying:
        rows += ["v_lshlrev_b32_e32 v4, 8, v3", "v_add_nc_u32_e32 v4, s0, v4"]
    else:
        rows += ["v_mov_b32_e32 v4, s0"]
    return rows + [
        "v_readfirstlane_b32 s12, v4",
        "v_add_nc_u32_e32 v4, s12, v3",
        "v_lshlrev_b32_e32 v5, 2, v3",
        "buffer_store_dword v4, v5, s[8:11], 0 offen",
    ]


def assemble(clang, wave, rows):
    command = [clang, "-cc1as", "-triple", "amdgcn-amd-amdhsa", "-target-cpu", "gfx1036",
               "-target-feature", f"+wavefrontsize{wave}", "-show-encoding", "-filetype", "asm", "-o", "-", "-"]
    src = ".text\n" + "\n".join(rows) + "\n"
    result = subprocess.run(command, input=src, text=True, capture_output=True, check=True)
    assert not result.stderr and "Invalid register" not in result.stdout, result.stderr or result.stdout
    encoded = ENCODING.findall(result.stdout)
    assert len(encoded) == len(rows)
    fields = [bytes(int(value, 16) for value in item.split(",")) for item in encoded]
    assert all(len(word) == 4 for word in fields[:-1]) and len(fields[-1]) == 8
    return tuple(int.from_bytes(words[i:i+4], "little") for words in fields for i in range(0, len(words), 4))


def collect(clang):
    for shape, (name, varying) in product(SHAPES, CASES):
        rows = instructions(shape, varying)
        w32, w64 = (assemble(clang, wave, rows) for wave in (32, 64))
        assert w32 == w64, (shape, name, "wave encodings differ")
        yield shape, name, w32


def linear(x, y, z, shape):
    width, height, _ = shape
    return x + width * (y + height * z)


def reference(seed, wave, flat, varying):
    base = flat - flat % wave if varying else 0
    return (seed + (base << 8) + flat) & 0xffffffff


def check_model():
    layouts = []
    tested = 0
    for shape in SHAPES:
        x, y, z = shape
        total = x * y * z
        indices = [linear(gx, gy, gz, shape) for gz, gy, gx in product(range(z), range(y), range(x))]
        assert indices == list(range(total))
        assert {i * 4 for i in indices} == set(range(0, total * 4, 4))
        for wave in (32, 64):
            starts = indices[::wave]
            assert total % wave == 0
            coords = [(i % x, (i // x) % y, i // (x * y)) for i in starts]
            layouts.append(("x".join(str(i) for i in shape), wave, starts, coords))
            for seed, (_, varying) in product(SEEDS, CASES):
                # Select the first source from each adjacent guest-wave slice.
                source = [seed + ((i << 8) if varying else 0) for i in indices]
                values = [source[begin] + lane for begin in starts for lane in indices[begin:begin + wave]]
                assert values == [reference(seed, wave, i, varying) for i in indices]
                assert len(set(values)) == total and all(value & 255 == i for i, value in enumerate(values))
                tested += total
        # If an aligned host32 incorrectly elects its upper half's first thread
        # as a separate guest64 first lane, exactly half the results differ.
        for seed in SEEDS:
            assert sum(reference(seed, 32, i, True) != reference(seed, 64, i, True) for i in indices) == total // 2
            assert all(reference(seed, 32, i, False) == reference(seed, 64, i, False) for i in indices)
    return layouts, tested


def rust_words(cases):
    lines = []
    for (x, y, z), name, words in cases:
        data = ", ".join(f"0x{word:08x}" for word in words)
        lines.append(f'            ([{x}, {y}, {z}], "{name}") => &[{data}],')
    return "\n".join(lines)


def replace_once(text, old, new):
    assert text.count(old) == 1, old
    return text.replace(old, new)


def insert(original, lookup):
    assert "fn firstlane_dimension_probe(" not in original
    name = "fn build_two_view_cs(body: &[u32]) -> HostShader {"
    start = original.index("    " + name)
    stop = original.index("\n    }", start) + 6
    builder = original[start:stop]
    builder = replace_once(builder, name, "fn build_firstlane_dimension_cs(body: &[u32], threads: [u32; 3], wave64: bool) -> HostShader {")
    builder = replace_once(builder, "wave64: false,", "wave64,")
    builder = replace_once(builder, "rsrc2: 5 << 1, threads: [32, 1, 1]", "rsrc2: 5 << 1 | (if threads[2] > 1 { 2 } else { 1 }) << 11, threads")
    probe = replace_once((HERE / "probe.rs").read_text(encoding="utf-8"), "            // TEST_WORDS", lookup)
    return original[:stop] + "\n\n" + builder + "\n\n" + probe.rstrip() + original[stop:]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--clang", default="clang-21")
    parser.add_argument("--emit", choices=("check", "words", "source"), default="check",
                        help="source reads the stock buffer_tests.rs on stdin and writes the staged text on stdout")
    args = parser.parse_args()
    assembled = list(collect(args.clang))
    layouts, total = check_model()
    if args.emit == "check":
        for shape, wave, starts, coords in layouts:
            print(f"{shape} guest{wave}\t{starts}\t{coords}")
        print(f"{len(assembled)} bodies identical across the two LLVM wave targets; {total} oracle words checked")
    elif args.emit == "words":
        print(rust_words(assembled))
    else:
        print(insert(sys.stdin.read(), rust_words(assembled)), end="")


if __name__ == "__main__":
    main()
