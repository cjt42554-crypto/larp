#!/usr/bin/env python3
"""Shader timing data. The upper region of a synthetic UAV holds pre-initialized input."""

import sys, csv, struct
from pathlib import Path
from hashlib import sha256
from fixtures import SEEDS, assemble, W
from scenarios import chain, reference

THREADS = 128
GROUPS = (512, 2048)
INPUT = THREADS * 4 * max(GROUPS)
KINDS = ("pure", "opaque", "memory", "mixed", "holes", "control")
LENGTHS = (1, 8, 32, 64)


def value(i):
    return (i * 0x9E3779B1 + 0x37A511CD) & W


def source(kind, n):
    code = [
        "s_mov_b32 s5, 0",
        "s_load_dwordx4 s[16:19], s[4:5], 0",
        "s_waitcnt lgkmcnt(0)",
        "v_mov_b32 v24, v0",
        "v_mov_b32 v27, s8",
        "v_lshlrev_b32 v27, 7, v27",
        "v_add_nc_u32 v27, v24, v27",
        "v_lshlrev_b32 v27, 2, v27",
    ]
    if kind in ("memory", "mixed"):
        code += [f"v_add_nc_u32 v28, {INPUT}, v27", "v_xor_b32 v6, s0, v24"]
        for i in range(n):
            if kind == "memory" or i % 4 == 0:
                code += [
                    f"v_xor_b32 v29, {(11 * i % THREADS) * 4}, v28",
                    "buffer_load_dword v10, v29, s[16:19], 0 offen",
                    "s_waitcnt vmcnt(0)",
                    "v_add_nc_u32 v3, v10, v6",
                ]
            else:
                code += [f"v_add_nc_u32 v3, s{(i + 1) % 4}, v6"]
            code += [
                "v_readfirstlane_b32 s12, v3",
                "v_mov_b32 v7, s12",
                "v_lshlrev_b32 v7, 1, v7",
                "v_add_nc_u32 v6, v7, v6",
            ]
        code += ["v_mov_b32 v3, v6"]
    else:
        body = chain(kind if kind != "control" else "pure", n)
        for ins in body:
            if kind == "control" and ins == "v_mov_b32 v7, s12":
                # One non-vector consumer conservatively keeps the previous path.
                code += ["s_mov_b32 s14, s12", "v_mov_b32 v7, s14"]
            else:
                code.append(ins)
    return tuple(code + ["buffer_store_dword v3, v27, s[16:19], 0 offen", "s_endpgm"])


def oracle(kind, n, seed):
    state = [i ^ seed[0] for i in range(THREADS)]
    for i in range(n):
        use_input = kind == "memory" or kind == "mixed" and i % 4 == 0
        step = [
            (v + (value(j ^ (11 * i % THREADS)) if use_input else seed[(i + 1) % 4])) & W
            for j, v in enumerate(state)
        ]
        state = [(v + 2 * step[(j // 64) * 64]) & W for j, v in enumerate(state)]
    assert len(state) == len(set(state[:64])) + len(set(state[64:])) == 128
    assert 0xA5A5A5A5 not in state
    if kind not in ("memory", "mixed"):
        assert state == reference(
            f"{'pure' if kind == 'control' else kind}-{n}", (THREADS, 1, 1), 64, seed
        )
    return state


def files():
    for kind in KINDS:
        for n in LENGTHS:
            name = f"{kind}-{n}"
            src = source(kind, n)
            words = assemble(64, src)
            encoded = b"".join(struct.pack("<I", v) for v in words)
            cases = [struct.pack("<132I", *seed, *oracle(kind, n, seed)) for seed in SEEDS]
            yield name, encoded, b"".join(cases), "\n".join(src) + "\n"


def write(path):
    path.mkdir()
    with (path / "sources.tsv").open("x") as f:
        wr = csv.writer(f, delimiter="\t", lineterminator="\n")
        wr.writerow(("program", "source", "code", "oracle", "bytes"))
        for name, buf, out, src in files():
            (path / (name + ".s")).write_text(src)
            (path / (name + ".gcn")).write_bytes(buf)
            (path / (name + ".oracle")).write_bytes(out)
            wr.writerow(
                [
                    name,
                    sha256(src.encode()).hexdigest(),
                    sha256(buf).hexdigest(),
                    sha256(out).hexdigest(),
                    len(buf),
                ]
            )
    print("Assembled", len(KINDS) * len(LENGTHS), "time probes with independent expected outputs.")


if __name__ == "__main__":
    write(Path(sys.argv[1]))
