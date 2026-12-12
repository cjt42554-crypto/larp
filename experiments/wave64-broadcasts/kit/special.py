#!/usr/bin/env python3
"""Prepare inputs and independent expected words for the masked and packed-dot checks."""

from pathlib import Path
from hashlib import sha256
import sys, struct
from math import prod
import fixtures, dots, masked
from capture import tsv, write


def prepare(tag, path):
    mod = {"dots": dots, "masked": masked}[tag]
    if not path.exists():
        fixtures.generate(str(path), mod.inputs())
    expected = path / "expected"
    expected.mkdir(exist_ok=True)
    meta = []
    for t, asm in zip(tsv(path / "fixtures.tsv"), tsv(path / "assembly.tsv"), strict=True):
        key = t["id"]
        assert asm["id"] == key
        family = asm["family"]
        raw = asm["program"].split(" | ")
        dims = tuple(map(int, t["shape"].split("x")))
        wave = int(t["guest"])
        seeds = [tuple(int(v, 16) for v in s.split(",")) for s in t["seeds"].split("/")]
        guest = [int(x, 16) for x in t["code"].split(",")]
        code = struct.pack(f"<{len(guest)}I", *guest)
        meta.append(
            [
                key,
                tag,
                family,
                wave,
                t["profile"],
                t["shape"],
                len(seeds),
                len(raw),
                prod(dims),
                sha256(("\n".join(raw) + "\n").encode()).hexdigest(),
                sha256(code).hexdigest(),
            ]
        )
        for j, seed in enumerate(seeds):
            result = mod.reference(family, dims, wave, seed)
            assert len(result) == prod(dims)
            (expected / f"{key}.{j}.bin").write_bytes(struct.pack(f"<{len(result)}I", *result))
    write(
        path / "programs.tsv",
        "case group family guest profile shape roots instructions words assembly_sha256 code_sha256",
        meta,
    )


if __name__ == "__main__":
    prepare(sys.argv[1], Path(sys.argv[2]))
