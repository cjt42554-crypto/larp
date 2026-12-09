"""Prepare standalone XApu tests from the original and verified candidate source bytes."""
import argparse
from hashlib import sha256
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

REVISION = "26f9a8e2b399cefb8937544d9692dfecd45c3feb"
APU_HASH = "8793bd445b207c894a9f6700d8a1ccb2015d6d6323a1c0188826492b009b5a0c"
PATCHED_APU_HASH = "f2de3797b8b0e3daafb9d92338c54d2697177b81148d502b42997b83c5bdea49"
APU_SOURCE = Path("crates/larp-hle/src/modules/apu.rs")
TEST_MODULE = b'\n#[cfg(test)]\n#[path = "synthetic_pitch.rs"]\nmod synthetic_pitch;\n'


def verify_digest(data, expected, label):
    actual = sha256(data).hexdigest()
    if actual != expected:
        raise ValueError(f"{label}: expected SHA-256 {expected}, got {actual}")
    print(f"XAPU_INPUT {label} SHA256 {actual}", flush=True)


def apply_probe(original, patch_path, output):
    patch = patch_path.read_bytes().replace(b"\r\n", b"\n")
    if b"\r" in patch:
        raise ValueError("The XApu patch contains an unexpected carriage return")
    with TemporaryDirectory(dir=output) as temp:
        file = Path(temp) / APU_SOURCE
        file.parent.mkdir(parents=True)
        file.write_bytes(original)
        subprocess.run(["git", "-c", "core.autocrlf=false", "apply", "--unidiff-zero", "--whitespace=error", "-"],
                       cwd=temp, input=patch, check=True)
        patched = file.read_bytes()
    verify_digest(patched, PATCHED_APU_HASH, "candidate")
    return patched


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--probe", action="store_true")
    args = parser.parse_args()
    root = Path(__file__).resolve().parent
    record = subprocess.check_output(["git", "-C", str(args.checkout), "show", f"{REVISION}:{APU_SOURCE.as_posix()}"])
    verify_digest(record, APU_HASH, "original")
    out = args.output.resolve()
    out.mkdir()
    if args.probe:
        record = apply_probe(record, root / "xapu-pitch-opt-in.patch", out)
    for filename in ("Cargo.toml", "Cargo.lock"):
        shutil.copyfile(root / filename, out / filename)
    shutil.copytree(root / "src", out / "src")
    (out / "src/apu.rs").write_bytes(record + TEST_MODULE)


if __name__ == "__main__":
    main()
