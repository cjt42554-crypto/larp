"""Verify the exact FP16 unit's native WARP and DXV transcript."""

import argparse
import re
from pathlib import Path

FMA = 0xD74B0000
FMAC = 0x6C000501
PACKED = 0xCC0E4000
ROUNDS = {0xBFA40000: "rne", 0xBFA4000C: "rtz"}
OPCODES = {FMA: "fma", FMAC: "fmac", PACKED: "packed"}
WITNESS = (0x38023E00, 0x41003C01, 0x00018001, 0x3D033E01, 0x00013E02)


def is_result(expected, got):
    return got == expected or (expected == 0x7E00 and got & 0x7E00 == 0x7E00)


def parse(text):
    shaders = []
    for line in text.splitlines():
        if "FP16_DXV\t" in line:
            wave, rounding, opcode, digest, size = line.split("FP16_DXV\t", 1)[1].split("\t")
            assert len(digest) == 32 and int(digest, 16) != 0 and int(size) > 0
            shaders.append(
                {
                    "wave": int(wave),
                    "round": ROUNDS[int(rounding, 16)],
                    "op": OPCODES[int(opcode, 16)],
                    "digest": digest,
                    "bytes": int(size),
                    "warp": False,
                    "rows": [],
                }
            )
        elif "FP16_WARP\t" in line:
            fields = line.split("FP16_WARP\t", 1)[1].split("\t")
            assert len(fields) == 4 and fields[0] == "1414:008c"
            assert int(fields[1], 16) & 2
            assert re.fullmatch(r"[0-9]+\.\.=\d+", fields[2])
            assert fields[3] == "native_windows=true"
            assert not shaders[-1]["warp"]
            shaders[-1]["warp"] = True
        elif "FP16_READBACK\t" in line:
            assert shaders[-1]["warp"]
            row = tuple(int(word, 16) for word in line.split("FP16_READBACK\t", 1)[1].split("\t"))
            assert len(row) == 5
            shaders[-1]["rows"].append(row)
    return shaders


def check_candidate(text, status, shaders):
    assert status == 0
    assert "test result: ok. 1 passed; 0 failed" in text
    layout = [(wave, mode, op) for mode in ROUNDS.values() for wave in (32, 64) for op in OPCODES.values()]
    assert [(s["wave"], s["round"], s["op"]) for s in shaders] == layout
    values = 0
    preserved = 0
    for s in shaders:
        assert s["warp"] and len(s["rows"]) == 32
        low_cases = set()
        for a, b, c, expected, got in s["rows"]:
            low_cases.add((a & 0xffff, b & 0xffff, c & 0xffff))
            assert (a & 0xffff, b & 0xffff, c & 0xffff) != (a >> 16, b >> 16, c >> 16)
            assert is_result(expected & 0xffff, got & 0xffff), (s["op"], a, expected, got)
            values += 1
            if s["op"] == "packed":
                assert is_result(expected >> 16, got >> 16), (s["op"], a, expected, got)
                values += 1
            else:
                assert c >> 16 == got >> 16, (s["op"], a, c, got)
                preserved += 1
        assert len(low_cases) == 32
    assert (values, preserved) == (512, 256)
    print(f"FP16_VERIFIED candidate {len(shaders)} DXV checks 384 dispatches {values} arithmetic {preserved} preservation")


def check_baseline(text, status, shaders, wave):
    assert status == 101
    assert "test result: FAILED. 0 passed; 1 failed" in text
    assert (
        f"warp v_fma_f16 wave64={'true' if wave == 64 else 'false'} NearestEven "
        "38023e00 * 41003c01 + 00018001: 00013e02, expected 00013e01"
    ) in text
    layout = [(32, "rne", op) for op in OPCODES.values()] if wave == 64 else []
    layout.append((wave, "rne", "fma"))
    assert [(s["wave"], s["round"], s["op"]) for s in shaders] == layout
    assert all(not s["warp"] and not s["rows"] for s in shaders[:-1])
    assert shaders[-1]["warp"] and shaders[-1]["rows"] == [WITNESS]
    print(f"FP16_VERIFIED baseline guest wave{wave} got 00013e02 expected 00013e01")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", type=Path)
    parser.add_argument("role", choices=("candidate", "baseline-32", "baseline-64"))
    parser.add_argument("status", type=int)
    parser.add_argument("readback", type=Path)
    args = parser.parse_args()
    text = args.log.read_text(encoding="utf-8-sig")
    assert "running 1 test" in text
    assert "fused_half_multiply_add_rounds_once" in text
    shaders = parse(text)
    if args.role == "candidate":
        check_candidate(text, args.status, shaders)
    else:
        check_baseline(text, args.status, shaders, int(args.role.rsplit("-", 1)[-1]))
    with args.readback.open("w", encoding="utf-8", newline="\n") as out:
        out.write("wave\tmode\topcode\tdxil_digest\tdxil_bytes\ta\tb\tc\toracle_packed\treadback\n")
        for s in shaders:
            for row in s["rows"]:
                prefix = [s["wave"], s["round"], s["op"], s["digest"], s["bytes"]]
                values = [*map(str, prefix), *(f"{word:08x}" for word in row)]
                out.write("\t".join(values) + "\n")


if __name__ == "__main__":
    main()
