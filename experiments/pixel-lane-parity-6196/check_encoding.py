#!/usr/bin/env python3
"""Validate the fixture against clang's text-only GFX1036 encoding."""

from argparse import ArgumentParser
from pathlib import Path
import re
import shlex
import subprocess
import sys


HERE = Path(__file__).resolve().parent
PROLOGUE = """s_mov_b32 s5, 0
s_load_dwordx4 s[8:11], s[4:5], 0
v_mov_b32_e32 v1, s0
v_mov_b32_e32 v2, s1
v_mov_b32_e32 v3, s2
v_mov_b32_e32 v4, s3
"""
EPILOGUE = """buffer_store_dword v0, off, s[8:11], 0
s_endpgm
"""
HARNESS_PREFIX = (0xbe850380, 0xf4080202, 0xfa000000, 0x7e020200, 0x7e040201, 0x7e060202, 0x7e080203)
HARNESS_SUFFIX = (0xe0700000, 0x80020000, 0xbf810000)
WORD = re.compile(r"\b0x[0-9a-f_]+\b")
ENCODING = re.compile(r"; encoding: \[([^\]]+)\]")
MASK32 = "v_cndmask_b32_e64 v0, v5, v0, s2"
MASK64 = "v_cndmask_b32_e64 v0, v5, v0, s[2:3]"


def fixture_words(fragment):
    array = fragment.split("const ALIAS_BODY: &[u32] = &[", 1)[1].split("];", 1)[0]
    return tuple(int(word, 16) for word in WORD.findall(array))


def replace_one(text, old, new):
    assert text.count(old) == 1, old
    return text.replace(old, new)


def with_vcc_producer(fragment, mask):
    if mask == "original":
        return fragment
    final = "0x01aa_0105" if mask == "vcc" else "0x000a_0105"
    fragment = replace_one(fragment, "    0xd501_0000, 0x000a_0105,\n",
                           f"    0x7d8a_7d05,\n    0xd501_0000, {final},\n")
    if mask == "vcc":
        fragment = replace_one(fragment, "&[V(5), V(0), S(2), S(3)][..]", "&[V(5), V(0), S(106), S(107)][..]")
        fragment = replace_one(fragment, "&[V(5), V(0), S(2)][..]", "&[V(5), V(0), S(106)][..]")
        fragment = replace_one(fragment, "sgpr(2, mask_width)", "sgpr(106, mask_width)")
    return fragment


def wave_source(body, wave, mask):
    scalar = MASK64 if wave == 64 else MASK32
    if mask == "original":
        return replace_one(body, MASK32, scalar)
    vcc = "vcc" if wave == 64 else "vcc_lo"
    producer = f"v_cmp_ne_u32_e32 {vcc}, v5, v62"
    last = f"v_cndmask_b32_e64 v0, v5, v0, {vcc}" if mask == "vcc" else scalar
    return replace_one(body, MASK32, f"{producer}\n{last}")


def assemble(clang, wave, source):
    command = [clang, "-cc1as", "-triple", "amdgcn-amd-amdhsa", "-target-cpu", "gfx1036",
               "-target-feature", f"+wavefrontsize{wave}", "-show-encoding", "-filetype", "asm", "-o", "-", "-"]
    process = subprocess.run(command, input=source, text=True, capture_output=True, check=True)
    assert not process.stderr, process.stderr
    assert "Invalid register" not in process.stdout, process.stdout
    records = []
    for encoded in ENCODING.findall(process.stdout):
        raw = bytes(int(token, 16) for token in encoded.split(","))
        assert len(raw) in (4, 8, 12)
        records.append(tuple(int.from_bytes(raw[i:i + 4], "little") for i in range(0, len(raw), 4)))
    assert records, shlex.join(command)
    return records


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--clang", default="clang-21")
    parser.add_argument("--mask", choices=("original", "sgpr", "vcc"), default="original",
                        help="compare the two defined-mask inputs with a shared VCC producer")
    parser.add_argument("--emit-rust", action="store_true", help="print the verified Rust fragment to stdout")
    args = parser.parse_args()
    source = (HERE / "alias.s").read_text(encoding="utf-8")
    directive, body = source.split("\n", 1)
    assert directive == ".text" and body.count(MASK32) == 1
    fragment = with_vcc_producer((HERE / "perf-parity-extra.rs").read_text(encoding="utf-8"), args.mask)
    expected = fixture_words(fragment)
    for wave in (32, 64):
        variant = wave_source(body, wave, args.mask)
        records = assemble(args.clang, wave, f"{directive}\n{PROLOGUE}{variant}{EPILOGUE}")
        head, fixture, tail = records[:6], records[6:-2], records[-2:]
        flat = lambda seq: tuple(word for inst in seq for word in inst)
        assert len(fixture) == len(variant.splitlines()) == 26 + int(args.mask != "original")
        assert flat(head) == HARNESS_PREFIX and flat(tail) == HARNESS_SUFFIX
        assert flat(fixture) == expected, (wave, flat(fixture), expected)
        assert {len(words) for words in fixture} == {1, 2, 3}
        report = sys.stderr if args.emit_rust else sys.stdout
        print(f"{args.mask} wave{wave}: {len(fixture)} body instructions, {len(expected)} body dwords, "
              "1/2/3-dword encodings", file=report)
    if args.emit_rust:
        print(fragment, end="")


if __name__ == "__main__":
    main()
