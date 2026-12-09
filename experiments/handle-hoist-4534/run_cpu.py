"""Run paired CPU fixtures and validate each finished DXIL artifact."""

import csv
from pathlib import Path
import os
import subprocess
import sys


SUITES = {
    "emitter": ("hoist-audit", (
        "diamond-uniform", "diamond-nonuniform", "loop-invariant", "loop-mixed", "tile8",
    )),
    "native": ("hoist-native", ("native-diamond", "native-loop", "native-tile8")),
}
REPEATS = 256
ROUNDS = 8


def capture(exe: Path, case: str, wave: int, mask: int, dst: Path) -> list[str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("LARP_")}
    env.update(LARP_SHADER_OPT=str(mask), LARP_HOST_MAX_WAVE=str(wave),
               HOIST_AUDIT_CASE=case, HOIST_AUDIT_WAVE=str(wave),
               HOIST_AUDIT_OUTPUT=str(dst), HOIST_AUDIT_REPEATS=str(REPEATS))
    result = subprocess.run([exe], check=True, capture_output=True, text=True, env=env)
    record = next(line for line in result.stdout.splitlines() if line.startswith("hoist_audit\t"))
    return record.split("\t")[1:]


def measure_suite(binaries: Path, folder: Path, program: str, cases: tuple[str, ...]) -> None:
    folder.mkdir()
    outputs = set()
    with (folder / "timings.tsv").open("w") as f:
        writer = csv.writer(f, delimiter="\t", lineterminator="\n")
        writer.writerow(["round", "mask", "case", "wave", "first_ns", "repeats", "warmed_total_ns",
                         "container_bytes"])
        for round_no in range(ROUNDS):
            masks = (127, 255) if round_no % 2 == 0 else (255, 127)
            for wave in (32, 64):
                for case in cases:
                    for mask in masks:
                        dst = folder / f"{case}-w{wave}-opt{mask}.dxil"
                        writer.writerow([round_no, mask, *capture(binaries / program, case, wave, mask, dst)])
                        outputs.add(dst)

    with (folder / "validation.tsv").open("w") as f:
        writer = csv.writer(f, delimiter="\t", lineterminator="\n")
        writer.writerow(["file", "result", "diagnostic"])
        for dst in sorted(outputs):
            checked = subprocess.run(["dxv", dst], capture_output=True, text=True)
            writer.writerow([dst.name, checked.returncode,
                             " ".join((checked.stdout + checked.stderr).split())])
            disassembly = subprocess.run(["dxc", "-dumpbin", dst], check=True,
                                         capture_output=True, text=True)
            dst.with_suffix(".ll").write_text(disassembly.stdout)
            checked.check_returncode()


def main() -> None:
    binaries, output = map(lambda path: Path(path).resolve(), sys.argv[1:])
    candidates = os.sched_getaffinity(0)
    cpu = int(os.environ.get("HOIST_AUDIT_CPU", max(candidates)))
    os.sched_setaffinity(0, {cpu})
    with (output / "environment.tsv").open("w") as f:
        f.write("tool\tversion\n")
        for tool in ("rustc", "dxc"):
            version = subprocess.check_output([tool, "--version"], text=True).strip()
            f.write(f"{tool}\t{version}\n")
        f.write(f"cpu_affinity\t{cpu}\n")
    for suite, (program, cases) in SUITES.items():
        measure_suite(binaries, output / suite, program, cases)


if __name__ == "__main__":
    main()
