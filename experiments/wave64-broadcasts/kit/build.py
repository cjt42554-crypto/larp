#!/usr/bin/env python3
"""Compile an instrumented synthetic shader runner without modifying the selected export."""

from hashlib import sha256
from pathlib import Path
import json, os, shutil, subprocess as sp, sys, tempfile

HERE = Path(__file__).resolve().parent
EM = Path("crates/larp-shader/src/emit")


def hash_file(f):
    return sha256(f.read_bytes()).hexdigest()


def build(folder, dest, label, kind):
    win = kind.startswith("win")
    opt = kind.endswith("opt")
    suffix = ".exe" if win else ""
    stem = f"{label}-{kind}"
    binary = dest / (stem + suffix)
    if binary.exists():
        raise FileExistsError(binary)
    with tempfile.TemporaryDirectory(dir=dest, prefix="compile-") as wd:
        source = Path(wd) / "src"
        shutil.copytree(folder, source, ignore=shutil.ignore_patterns(".git", "target"))
        if os.environ.get("LANE_OVERLAY"):
            overlay = Path(os.environ["LANE_OVERLAY"]).resolve(strict=True)
            for path in sorted(overlay.rglob("*.rs")):
                rel = path.relative_to(overlay)
                assert rel.is_relative_to(EM.parent) and not path.is_symlink()
                (source / rel).parent.mkdir(exist_ok=True, parents=True)
                shutil.copyfile(path, source / rel)
        files = [
            EM / "mod.rs",
            EM / "bitcode.rs",
            EM / "sites/plan.rs",
            EM / "lower.rs",
            EM / "partial_wave_tests.rs",
            EM / "alike.rs",
            EM / "made.rs",
            EM / "buffer_tests.rs",
            EM.parent / "lib.rs",
            EM.parent / "ir.rs",
        ]
        files += list(sorted(x.relative_to(source) for x in (source / EM / "lower").glob("*.rs")))
        receipt = {f.as_posix(): hash_file(source / f) for f in files}
        fixture = source / EM / "partial_wave_tests.rs"
        if "suite" not in kind:
            probe = (HERE / "probe.rs").read_text()
            if os.environ.get("LANE_GUARDED"):
                needle = "    super::emit(&c, native, &p, &st, &io, &res)"
                assert probe.count(needle) == 1
                probe = probe.replace(needle, (HERE / "guarded-path.rs").read_text().rstrip())
            fixture.write_bytes(fixture.read_bytes() + b"\n" + probe.encode())
        receipt["instrumented"] = hash_file(fixture)
        if os.environ.get("LANE_CLOCK"):
            target = source / EM / "buffer_tests.rs"
            text = target.read_text()
            assert text.count("mod gpu {\n") == 1
            target.write_text(text.replace("mod gpu {\n", "mod gpu {\n    mod clock;\n"))
            clock = source / EM / "buffer_tests/gpu/clock.rs"
            clock.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(Path(os.environ.get("LANE_INPLACE", HERE / "clock.rs")), clock)
            receipt["clock"] = hash_file(clock)
        for f in (source / "crates/larp-shader/src").rglob("*.rs"):
            f.touch()
        env = os.environ.copy()
        env.update(
            CARGO_TARGET_DIR=str(dest / ("target-windows" if win else "target-native")),
            CARGO_NET_OFFLINE="true",
            CARGO_INCREMENTAL="0",
            CARGO_PROFILE_TEST_DEBUG="0",
            CARGO_PROFILE_RELEASE_DEBUG="0",
        )
        command = [
            "cargo",
            "test",
            "--locked",
            "--offline",
            "--lib",
            "--no-run",
            "-j",
            "2",
            "-p",
            "larp-shader",
            "--message-format=json",
        ]
        if win:
            command.extend(["--target", "x86_64-pc-windows-gnu"])
        if opt:
            command.append("--release")
        with (dest / (stem + ".compile")).open("w") as log:
            run = sp.run(
                command, cwd=source, env=env, stdout=sp.PIPE, stderr=log, timeout=800, text=True
            )
        data = [json.loads(line) for line in run.stdout.splitlines()]
        if run.returncode:
            for m in data:
                if m["reason"] == "compiler-message" and m["message"]["level"] == "error":
                    print(m["message"]["rendered"], file=sys.stderr)
            print((dest / (stem + ".compile")).read_text()[-1200:], file=sys.stderr)
            run.check_returncode()
        (path,) = [
            r["executable"]
            for r in data
            if r["reason"] == "compiler-artifact"
            and r["target"]["name"] == "larp_shader"
            and r["profile"]["test"]
            and not r["fresh"]
        ]
        shutil.copy2(path, binary)
        receipt.update(
            binary=hash_file(binary),
            kind=kind,
            variant=label,
            rustc=sp.check_output(["rustc", "-V"], text=True).strip(),
        )
        (dest / (stem + ".json")).write_text(json.dumps(receipt, sort_keys=True, indent=2) + "\n")
        print(stem, receipt["binary"], flush=True)


if __name__ == "__main__":
    folder, dest, label, kind = sys.argv[1:]
    dest = Path(dest).resolve()
    dest.mkdir(exist_ok=True, parents=True)
    build(Path(folder).resolve(), dest, label, kind)
