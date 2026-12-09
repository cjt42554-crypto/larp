"""Check the one-file reporter build and optionally prepare pinned native regression sources."""
import argparse
from hashlib import sha256
from pathlib import Path
import re
import shutil
import subprocess

PARENT = "af5df77ee9574fa08919dda228674cb39be9b319"
V130 = "f2d29fea48a920b608c2e750d25ebfe06e0288c2"
APU = Path("crates/larp-hle/src/modules/apu.rs")
BASE_SHA256 = "8793bd445b207c894a9f6700d8a1ccb2015d6d6323a1c0188826492b009b5a0c"
CANDIDATE_SHA256 = "f2de3797b8b0e3daafb9d92338c54d2697177b81148d502b42997b83c5bdea49"
MANIFEST_SHA256 = "098684397e47cbe7ee61190a1b5ac9696386d8f5650432aacde65c111c30113a"
TEST_MODULE = b'\n#[cfg(test)]\n#[path = "synthetic_pitch.rs"]\nmod synthetic_pitch;\n'


def git(repo, *args):
    return subprocess.check_output(["git", "-C", repo, *args])


def verify_manifest(evidence):
    manifest = (evidence / "SHA256SUMS").read_bytes()
    assert sha256(manifest).hexdigest() == MANIFEST_SHA256
    entries = dict((name, checksum) for checksum, name in (line.split("  ", 1) for line in manifest.decode().splitlines()))
    files = {p.relative_to(evidence).as_posix(): p for p in evidence.rglob("*") if p.is_file() and p.name != "SHA256SUMS"}
    assert len(files) == 14 and files.keys() == entries.keys()
    for name, checksum in entries.items():
        assert not files[name].is_symlink()
        assert sha256(files[name].read_bytes()).hexdigest() == checksum, name
    print(f"XAPU_REGRESSION_MANIFEST SHA256 {MANIFEST_SHA256} entries={len(entries)}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--source-commit", required=True)
    parser.add_argument("--evidence", type=Path)
    parser.add_argument("--fixture-root", type=Path)
    args = parser.parse_args()
    assert re.fullmatch(r"[a-f0-9]{40}", args.source_commit)
    repo = args.source.resolve()
    head = git(repo, "rev-parse", "HEAD").decode().strip()
    assert head == args.source_commit
    assert git(repo, "show", "-s", "--format=%P", head).decode().strip() == PARENT
    assert git(repo, "show", "-s", "--format=%P", PARENT).decode().strip() == V130
    assert git(repo, "diff", "--name-only", PARENT, head).decode().splitlines() == [APU.as_posix()]
    git(repo, "diff", "--check", PARENT, head)
    original = git(repo, "show", f"{PARENT}:{APU.as_posix()}")
    candidate = git(repo, "show", f"{head}:{APU.as_posix()}")
    assert sha256(original).hexdigest() == BASE_SHA256
    assert sha256(candidate).hexdigest() == CANDIDATE_SHA256
    local = repo / APU
    working = local.read_bytes()
    if working != candidate:
        # Git for Windows can expand a tracked LF file to CRLF. The compiler consumes the exact blob bytes.
        assert working.replace(b"\r\n", b"\n") == candidate
        local.write_bytes(candidate)
    assert local.read_bytes() == candidate
    subprocess.run(["git", "-C", repo, "diff", "--quiet", "HEAD", "--"], check=True)
    print(f"XAPU_REPORTER_SOURCE {head} parent={PARENT}", flush=True)
    print(f"XAPU_REPORTER_BASELINE_SHA256 {BASE_SHA256}", flush=True)
    print(f"XAPU_REPORTER_CANDIDATE_SHA256 {CANDIDATE_SHA256}", flush=True)
    if args.evidence is not None:
        verify_manifest(args.evidence)
        assert args.fixture_root is not None
        for role, apu in (("base", original), ("candidate", candidate)):
            fixture = args.fixture_root / role
            fixture.mkdir()
            for filename in ("Cargo.toml", "Cargo.lock"):
                shutil.copyfile(args.evidence / filename, fixture / filename)
            shutil.copytree(args.evidence / "src", fixture / "src")
            (fixture / "src/apu.rs").write_bytes(apu + TEST_MODULE)


if __name__ == "__main__":
    main()
