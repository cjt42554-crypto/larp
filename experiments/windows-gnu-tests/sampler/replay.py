#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Build and verify the old and patched sampler list from a pinned Git tree."""

import argparse
from hashlib import sha256
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parent
BASE = "75d6c439d1cd11e3d6c8bf1c65a15d0207298c8f"
LIST = Path("crates/larp-gpu/src/pipeline/samplers/list.rs")
LIST_SHA256 = "99c9f3eb401aceae5eb4e569e760eaa19cba6a575250851efd634f46ae21596d"
PATCH = ROOT / "sampler-lock-test.patch"

WRAPPERS = """
#[cfg(not(test))]
pub(crate) fn fixture_read(path: &Path) -> Vec<Words> {
    read_list(path)
}

#[cfg(not(test))]
pub(crate) fn fixture_append_locked(file: &mut std::fs::File, text: &str) -> std::io::Result<()> {
    append_locked(file, text)
}

#[cfg(not(test))]
pub(crate) fn fixture_line(value: &Words) -> String {
    line(value)
}
"""


def git_show(repo, path):
    return subprocess.check_output(["git", "-C", str(repo), "show", f"{BASE}:{path.as_posix()}"])


def contract(source):
    words = re.search(r"^type Words = \[u32; 10\];$", source, re.M)[0]
    title = re.search(r"^const TITLE: \[Words; [0-9]+\] = \[\n.*?^\];$", source, re.M | re.S)[0]
    order = re.search(r"^fn every_run\(listed: &\[Words\]\) -> Vec<Words> \{\n.*?^\}$", source, re.M | re.S)[0]
    return "pub " + words + "\n" + title + "\n" + order + "\n"


def stage(tmp, repo):
    base = git_show(repo, LIST)
    if sha256(base).hexdigest() != LIST_SHA256:
        raise ValueError("Unexpected sampler-list blob at the pinned commit")
    contract_source = contract(git_show(repo, LIST.parents[1] / "samplers.rs").decode("utf-8"))
    source = tmp / "patch-check" / LIST
    source.parent.mkdir(parents=True)
    source.write_bytes(base)
    apply_env = dict(os.environ, GIT_CEILING_DIRECTORIES=str(tmp))
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        apply_env.pop(key, None)
    git_apply = ["git", "apply"]
    subprocess.run([*git_apply, "--check", "--whitespace=error", str(PATCH)],
                   cwd=tmp / "patch-check", env=apply_env, check=True)
    subprocess.run([*git_apply, str(PATCH)], cwd=tmp / "patch-check", env=apply_env, check=True)
    candidate = source.read_bytes()
    old = b"            writer.unlock().unwrap();"
    assert base.count(old) == 1 and candidate == base.replace(old, b"            drop(writer);")
    for role, text in (("base", base), ("candidate", candidate)):
        folder = tmp / role
        module = folder / "pipeline/samplers/list.rs"
        module.parent.mkdir(parents=True)
        module.write_bytes(text + WRAPPERS.encode("utf-8"))
        (folder / "samplers-contract.rs").write_text(contract_source, encoding="utf-8")
        shutil.copyfile(ROOT / "fixture.rs", folder / "fixture.rs")


def compile_fixture(folder, rustc, cross, target, test=False):
    executable = folder / (target + (".exe" if cross or os.name == "nt" else ""))
    args = [rustc, "--edition", "2024", "-C", "debuginfo=0", *cross]
    if test:
        args.append("--test")
    subprocess.run([*args, "fixture.rs", "-o", str(executable)], cwd=folder, check=True, timeout=60)
    return executable


def run(command, runtime):
    env = os.environ.copy()
    env["TMPDIR"] = str(runtime)
    if os.name == "nt":
        env["TEMP"] = env["TMP"] = str(runtime)
    return subprocess.run(command, cwd=runtime, env=env, text=True, capture_output=True, timeout=45)


def unit_result(role, executable, runtime, wine):
    result = run([*wine, str(executable), "--test-threads=1"], runtime)
    match = re.search(r"test result: (?:ok|FAILED)\. (\d+) passed; (\d+) failed;", result.stdout)
    assert match is not None, result.stdout + result.stderr
    passed, failed = map(int, match.groups())
    if wine and role == "base" and result.returncode:
        assert result.returncode == 101 and (passed, failed) == (11, 1), result.stdout + result.stderr
        assert "a_read_waits_for_an_append ... FAILED" in result.stdout and "code: 33" in result.stdout
    else:
        assert result.returncode == 0 and (passed, failed) == (12, 0), result.stdout + result.stderr
    print(f"list_tests\t{role}\tpassed={passed}\tfailed={failed}")


def process_result(executable, runtime, wine, windows):
    result = run([*wine, str(executable)], runtime)
    assert result.returncode == 0 and "read without its lock" not in result.stderr, result.stdout + result.stderr
    assert re.fullmatch(
        r"two_process\twriter_locked\tunlock_os_error=(?:0|33)\treader_count=201\s*", result.stdout
    ), result.stdout
    print(result.stdout.strip())
    if windows:
        raw = run([*wine, str(executable), "--raw-unlock"], runtime)
        assert raw.returncode == 0, raw.stdout + raw.stderr
        cases = re.findall(r"^raw_unlock\tappend=(true|false)\treader=(true|false)\tfirst=0\tsecond=(33|158)$", raw.stdout, re.M)
        assert len(cases) == 4 and len({case[:2] for case in cases}) == 4, raw.stdout
        print(raw.stdout.strip())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True, type=Path, help="local LarpCity clone containing the pinned revision")
    parser.add_argument("--rustc", default="rustc")
    parser.add_argument("--windows-gnu", action="store_true", help="cross-compile the fixtures without running them")
    parser.add_argument("--linker", default="x86_64-w64-mingw32-gcc")
    parser.add_argument("--wine", metavar="EXE", help="run Windows GNU fixtures in an existing isolated Wine prefix")
    args = parser.parse_args()
    wine = [args.wine] if args.wine else []
    if wine:
        prefix = os.environ.get("WINEPREFIX")
        if not args.windows_gnu or not prefix or not (Path(prefix) / "system.reg").is_file():
            parser.error("--wine needs --windows-gnu and an initialized, isolated WINEPREFIX")
    cross = ["--target", "x86_64-pc-windows-gnu", "-C", f"linker={args.linker}", "-C", "link-arg=-static"] if args.windows_gnu else []
    with TemporaryDirectory(prefix=".replay-", dir=ROOT) as folder:
        tmp = Path(folder)
        runtime = tmp / "runtime"
        runtime.mkdir()
        stage(tmp, args.repo.resolve())
        print(f"source\t{BASE}\tsha256={LIST_SHA256}")
        print("compiler\t" + subprocess.check_output([args.rustc, "--version"], text=True).strip())
        samples = {role: compile_fixture(tmp / role, args.rustc, cross, "list-test", test=True) for role in ("base", "candidate")}
        witness = compile_fixture(tmp / "base", args.rustc, cross, "process-handoff")
        if args.windows_gnu and not wine:
            print("windows_gnu\tbase_tests=compiled\tcandidate_tests=compiled\tprocess_handoff=compiled")
            return
        print("runtime\t" + ("wine" if wine else sys.platform))
        for role, executable in samples.items():
            unit_result(role, executable, runtime, wine)
        process_result(witness, runtime, wine, windows=bool(wine) or os.name == "nt")


if __name__ == "__main__":
    main()
