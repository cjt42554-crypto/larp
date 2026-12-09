"""Generate and validate the exact-head GPU fixture containers."""

import argparse
import hashlib
from itertools import product
import os
from pathlib import Path
import subprocess


CASES = ("diamond-uniform", "diamond-nonuniform", "loop-invariant", "loop-mixed", "tile8")


def emit(executable, validator, output, label, case, wave, mask):
    signed = output / "verified" / f"{label}.dxil"
    raw = output / "raw" / signed.name
    env = dict(os.environ, HOIST_AUDIT_CASE=case, HOIST_AUDIT_WAVE=str(wave),
               HOIST_AUDIT_REPEATS="0", HOIST_AUDIT_OUTPUT=str(raw), LARP_SHADER_OPT=str(mask))
    env.pop("HOIST_AUDIT_REGION", None)
    if label.startswith("region"):
        env["HOIST_AUDIT_REGION"] = "1"
    subprocess.run([executable], env=env, check=True)
    subprocess.run([validator, "-o", signed, raw], check=True)
    return raw, signed


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("emitter", type=Path)
    parser.add_argument("validator", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir()
    (output / "raw").mkdir()
    (output / "verified").mkdir()
    inputs = [(f"{case}-w{wave}-opt{mask}", case, wave, mask)
              for case, wave, mask in product(CASES, [32, 64], [127, 255])]
    inputs += [(f"region-opt{mask}", "diamond-uniform", 32, mask) for mask in (127, 255)]
    paths = []
    for label, case, wave, mask in inputs:
        args_for_emit = (args.emitter.resolve(), args.validator.resolve(), output, label, case, wave, mask)
        paths.extend(emit(*args_for_emit))
    with (output / "shaders.sha256").open("w") as manifest:
        for artifact in sorted(paths):
            digest = hashlib.sha256(artifact.read_bytes()).hexdigest()
            print(digest, artifact.relative_to(output).as_posix(), sep="  ", file=manifest)


if __name__ == "__main__":
    main()
