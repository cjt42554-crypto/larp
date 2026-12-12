#!/usr/bin/env python3
"""Build and replay the paired formula scheduling experiment in an isolated directory."""
from argparse import ArgumentParser
import csv
from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import sys

from audit import PROJECTS, STAGES, DEVICES, table, run as audit

ROOT = Path(__file__).resolve().parent
HEAD = "7e1d96cdc2730726d36e0b8fe446b0eaceb92a73"


def run(*args, **kwargs):
    subprocess.run(list(args), check=True, **kwargs)


def prepare(dest, repo):
    dest.mkdir(parents=True, exist_ok=True)
    runner = dest / "formula-mainline"
    shutil.copytree(ROOT / "base", runner)
    run("bash", runner / "build.sh", repo)
    dxc, dxv = os.environ.get("DXC", "dxc"), os.environ.get("DXV", "dxv")
    for kind in ("options", "rounds"):
        path = dest / PROJECTS[kind][0]
        run(sys.executable, "-B", ROOT / (kind + ".py"), repo, "--replay", runner,
            "--out", path, "--dxc", dxc, "--dxv", dxv)
    rounds = dest / PROJECTS["rounds"][0]
    for variant in PROJECTS["confirm"][1]:
        shutil.copytree(rounds / variant, rounds / "confirm" / variant)
    expected = {row["heap_size"]: row["dxil_sha256"] for row in table(ROOT / "base/evidence/dxil.tsv")
                if row["arm"] == "pr"}
    for heap, digest in expected.items():
        baseline = rounds / "compiled" / heap / "baseline.dxil"
        assert sha256(baseline.read_bytes()).hexdigest() == digest
    sys.path.insert(0, str(runner))
    from compile import SHADER, INCLUDE, HEAPS, compile_shader
    proof = dest / "candidate"
    proof.mkdir()
    raw = subprocess.check_output(["git", "-C", repo, "archive", HEAD, SHADER, INCLUDE,
                                   "crates/larp-gpu/src/shader_replace.rs"])
    run("tar", "-C", proof, "-xf", "-", input=raw)
    run("git", "-C", proof, "apply", "--whitespace=error-all", ROOT / "candidate.patch")
    for heap in HEAPS:
        new = proof / (str(heap) + ".dxil")
        compile_shader(dxc, dxv, proof / SHADER, new, heap)
        old = rounds / "compiled" / str(heap) / "ping-join.dxil"
        assert new.read_bytes() == old.read_bytes()
    print("Validated the incumbent and both candidate heap variants.")


def measure(dest):
    env = os.environ.copy()
    env["TMPDIR"] = str(dest / "tmp")
    env["XDG_CACHE_HOME"] = str(dest / "cache")
    for variable in ("TMPDIR", "XDG_CACHE_HOME"):
        Path(env[variable]).mkdir(exist_ok=True)
    jobs = table(ROOT / "evidence/launch-order.tsv")
    assert len(jobs) == len({(r["batch"], r["variant"], r["device"], r["stage"]) for r in jobs}) == 294
    for number, job in enumerate(jobs, 1):
        batch, variant, profile, stage = (job[k] for k in ("batch", "variant", "device", "stage"))
        folder, candidates = PROJECTS[batch]
        assert variant in candidates and profile in DEVICES and stage in STAGES
        arm = dest / folder / variant
        gpu, heap = profile.split("-")
        root = dest / folder / "capture" / variant
        folder = dest / folder
        env["FORMULA_CAPTURE"] = str(root)
        icd = env.get("FORMULA_" + gpu.upper() + "_ICD")
        if icd:
            env["FORMULA_ICD"] = icd
        else:
            env.pop("FORMULA_ICD", None)
        print(f"{number}/{len(jobs)} {batch} {variant} {profile} {stage}", flush=True)
        run("bash", arm / "run.sh", gpu, stage, heap, env=env)
        with (folder / "runs.tsv").open("a", newline="") as series:
            csv.writer(series, delimiter="\t", lineterminator="\n").writerow((variant, profile, stage, 0))
        if stage == "reverse":
            run(sys.executable, "-B", arm / "verify.py", root / gpu / heap,
                folder / "results" / variant / profile)
    raise SystemExit(audit(dest, dest / "verified"))


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("step", choices=("prepare", "measure"))
    cli.add_argument("directory", type=Path)
    cli.add_argument("--repo", type=Path)
    args = cli.parse_args()
    if args.step == "prepare":
        if not args.repo:
            cli.error("prepare requires --repo")
        prepare(args.directory.resolve(), args.repo.resolve())
    else:
        measure(args.directory.resolve())
