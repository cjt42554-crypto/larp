#!/usr/bin/env python3
"""Recreate the three Windows GNU integration inputs outside the working checkout."""

import argparse
import hashlib
from pathlib import Path
import subprocess

MAIN = "869d6b8a650484d2bc2bade5e3d1caccc0dfcc19"
HEAD = "f21a0d60205695cc03ee99715e7e8bba13082cec"
TRIAL = "933322164bee3a409a7911078dffcae398bb9440"
PARENT = "a7c84442d4bd311b4edd44c6224f11aa5c673e06"
CONV = "crates/larp-hle/src/modules/dsp/convolution.rs"
FFT = "crates/larp-hle/src/modules/dsp/fft.rs"
XMA = "crates/larp-formats/src/xma.rs"
EXPECTED = {
    CONV: "df93bb0073340d6898172b2dbddd301bb4da76ebc4a4c83986f5d0b842033e74",
    FFT: "88273d62f17c701a4bd3f61b310c7ef32199612fe2347807b7341c0b4d9bf688",
    XMA: "be327ce30d7158f7909202de820a6e6bf675d36b55ef0b3c616092ab1cb9e02e",
}


def main():
    arg = argparse.ArgumentParser(description=__doc__)
    arg.add_argument("repo", type=Path)
    arg.add_argument("out", type=Path)
    args = arg.parse_args()
    args.out.mkdir()
    git = ["git", "-C", args.repo.resolve()]

    def obj(*args):
        return subprocess.check_output(git + list(args))

    def export(pin, directory):
        directory.mkdir()
        with subprocess.Popen(git + ["archive", pin], stdout=subprocess.PIPE) as child:
            subprocess.run(["tar", "-xf", "-", "-C", directory], stdin=child.stdout, check=True)
            if child.wait():
                raise RuntimeError(f"git archive failed for {pin}")

    if obj("merge-base", MAIN, TRIAL).decode().strip() != PARENT:
        raise ValueError("missing common ancestor")
    if set(obj("diff", "--name-only", PARENT, TRIAL).decode().splitlines()) != set(EXPECTED):
        raise ValueError("unexpected candidate file list")
    export(MAIN, args.out / "original")
    export(HEAD, args.out / "head")
    trial = args.out / "rebased"
    export(MAIN, trial)
    for path, sha in EXPECTED.items():
        src = trial / path
        before = args.out / "parent.rs"
        after = args.out / "trial.rs"
        before.write_bytes(obj("show", f"{PARENT}:{path}"))
        after.write_bytes(obj("show", f"{TRIAL}:{path}"))
        attempt = subprocess.run(
            ["git", "merge-file", "-p", src, before, after], stdout=subprocess.PIPE,
        )
        if path == CONV:
            if not (1 <= attempt.returncode <= 127):
                raise ValueError("expected the convolution conflict")
            merged = after.read_bytes()
            if merged != (args.out / "head" / path).read_bytes():
                raise ValueError("DSP production source drift")
        else:
            attempt.check_returncode()
            merged = attempt.stdout
        if hashlib.sha256(merged).hexdigest() != sha:
            raise ValueError(f"trial source mismatch in {path}")
        src.write_bytes(merged)
        before.unlink()
        after.unlink()
        print(sha, path)


if __name__ == "__main__":
    main()
