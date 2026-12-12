#!/usr/bin/env python3
"""Synthetic replay manifest, including counterexamples and held-out negative controls."""

from pathlib import Path
from hashlib import sha256
from math import prod
import csv, sys, struct
import fixtures, retained, scenarios, roles, offsets, indirect, implicit, identity, edges

GENERATORS = {
    "basic": fixtures.initial,
    "retained": retained.inputs,
    "stress": scenarios.inputs,
    "roles": roles.inputs,
    "offset": offsets.inputs,
    "indirect": indirect.inputs,
    "implicit": implicit.inputs,
    "identity": identity.inputs,
    "edges": edges.inputs,
}


def expected(tag, label, dims, guest, root):
    if tag == "basic":

        def basic(i):
            b = i - i % guest
            return {
                "keep-hi": (b << 16) | 2,
                "keep-lo": (2 << 16) | b,
                "all-bits": root[0] + b,
                "uniform": root[0],
                "both-halves": (3 << 16) | 2,
                "dead": i,
                "reread": root[0] + b,
            }[label] & fixtures.W

        return [basic(i) for i in range(prod(dims))]
    if tag == "retained":
        return [retained.expected(label, i, guest, root) for i in range(prod(dims))]
    module = {
        "stress": scenarios,
        "roles": roles,
        "offset": offsets,
        "indirect": indirect,
        "implicit": implicit,
        "identity": identity,
        "edges": edges,
    }[tag]
    return module.reference(label, dims, guest, root)


def assemble(root):
    root.mkdir()
    seen = set()
    with (
        (root / "fixtures.tsv").open("x") as f,
        (root / "programs.tsv").open("x") as fx,
        (root / "assembly.tsv").open("x") as asm,
    ):

        def tab(handle, fields):
            w = csv.writer(handle, delimiter="\t", lineterminator="\n")
            w.writerow(fields.split())
            return w

        bench = tab(f, "id guest profile shape code seeds iterations")
        sources = tab(
            fx,
            "case group family guest profile shape roots instructions words assembly_sha256 code_sha256",
        )
        programs = tab(asm, "case program")
        for tag, gen in GENERATORS.items():
            for label, guest, cap, dims, body, seeds, it in gen():
                shape = "x".join(map(str, dims))
                name = f"{tag}--{label}-{shape}-{guest}{cap}"
                assert 1 <= prod(dims) <= 1024 and not (tag == "offset" and prod(dims) >= 1024)
                assert name not in seen
                seen.add(name)
                machine = fixtures.assemble(guest, body)
                assert (
                    machine[:3] == (0xBE850380, 0xF4080202, 0xFA000000)
                    and machine[-1] == 0xBF810000
                )
                code = struct.pack(f"<{len(machine)}I", *machine)
                digest = sha256(("\n".join(body) + "\n").encode()).hexdigest()
                words = prod(dims) - int(tag == "offset")
                sources.writerow(
                    [
                        name,
                        tag,
                        label,
                        guest,
                        cap,
                        shape,
                        len(seeds),
                        len(body),
                        words,
                        digest,
                        sha256(code).hexdigest(),
                    ]
                )
                bench.writerow(
                    [
                        name,
                        guest,
                        cap,
                        shape,
                        fixtures.hexwords(machine),
                        "/".join(map(fixtures.hexwords, seeds)),
                        it,
                    ]
                )
                programs.writerow([name, " | ".join(body)])
    print("Assembled", len(seen), "programs.")


def cases(root):
    read = lambda f: csv.DictReader((root / f).open(), delimiter="\t")
    meta = list(read("programs.tsv"))
    groups = {}
    for f, m in zip(read("fixtures.tsv"), meta, strict=True):
        name = f["id"]
        assert m["case"] == name and name not in groups
        assert all(m[k] == f[k] for k in ("guest", "profile", "shape"))
        ints = lambda s: tuple(int(x, 16) for x in s.split(","))
        code = ints(f["code"])
        assert sha256(struct.pack(f"<{len(code)}I", *code)).hexdigest() == m["code_sha256"]
        dims = tuple(map(int, f["shape"].split("x")))
        roots = list(map(ints, f["seeds"].split("/")))
        assert len(roots) == int(m["roots"])
        groups[name] = (m, dims, roots)
    return groups


def oracle(folder, root):
    root.mkdir()
    count = 0
    for name, (m, dims, roots) in cases(folder).items():
        for j, seed in enumerate(roots):
            values = expected(m["group"], m["family"], dims, int(m["guest"]), seed)
            assert len(values) == int(m["words"])
            (root / f"{name}.{j}.bin").write_bytes(struct.pack(f"<{len(values)}I", *values))
            count += len(values)
    print("Reference dwords", count)


if __name__ == "__main__":
    here = Path(sys.argv[1])
    assemble(here)
    oracle(here, here / "expected")
