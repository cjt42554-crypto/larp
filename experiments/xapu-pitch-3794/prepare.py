"""Prepare the standalone XApu tests from a checkout containing the pinned Larp commit."""
import argparse
from hashlib import sha256
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

REVISION = "26f9a8e2b399cefb8937544d9692dfecd45c3feb"
APU_HASH = "8793bd445b207c894a9f6700d8a1ccb2015d6d6323a1c0188826492b009b5a0c"
APU_SOURCE = Path("crates/larp-hle/src/modules/apu.rs")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--probe", action="store_true")
    args = parser.parse_args()
    root = Path(__file__).resolve().parent
    record = subprocess.check_output(["git", "-C", str(args.checkout), "show", f"{REVISION}:{APU_SOURCE.as_posix()}"])
    assert sha256(record).hexdigest() == APU_HASH
    out = args.output.resolve()
    out.mkdir()
    for filename in ("Cargo.toml", "Cargo.lock"):
        shutil.copyfile(root / filename, out / filename)
    shutil.copytree(root / "src", out / "src")
    if args.probe:
        with TemporaryDirectory(dir=out) as temp:
            file = Path(temp) / APU_SOURCE
            file.parent.mkdir(parents=True)
            file.write_bytes(record)
            subprocess.run(["git", "apply", str(root / "xapu-pitch-opt-in.patch")], cwd=temp, check=True)
            record = file.read_bytes()
    (out / "src/apu.rs").write_bytes(record + b'\n#[cfg(test)]\n#[path = "synthetic_pitch.rs"]\nmod synthetic_pitch;\n')


if __name__ == "__main__":
    main()
