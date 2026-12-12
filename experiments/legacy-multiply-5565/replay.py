"""Exercise isolated shader-cache profile switches with one process per access."""
import argparse
import csv
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

REV = "c49eacc0a87ac759b86f16d808bd4a1ff3fd34f7"
SEQUENCES = ((64, "0110"), (64, "1001"), (32, "0110"))
COLUMNS = ("arm", "max_wave", "gate_order", "step", "gate", "build_equal_first",
           "translation_settings_equal_first", "converted", "served", "correct")


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def receipt(text, rc, wave, gate):
    cache = re.findall(
        rf"CACHE_CHECK wave={wave} gate={gate} build=([a-f0-9]{{64}}) converted=([01]) "
        r"served=(on|off) correct=([01])", text,
    )
    key = re.findall(rf"MANIFEST_CHECK wave={wave} gate={gate} digest=([a-f0-9]{{64}})", text)
    require(len(cache) == len(key) == 1, "missing or duplicate profile receipts")
    digest, miss, value, ok = cache[0]
    if ok == "1":
        require(rc == 0 and "test result: ok. 2 passed; 0 failed;" in text, "incomplete success")
    else:
        require(rc == 101 and "test result: FAILED. 1 passed; 1 failed;" in text,
                "unexpected failure or test count")
        require("the requested profile must get its own result" in text, "unrelated failure")
    return digest, key[0], int(miss), value, int(ok)


def evaluate(arm, wave, order, captures):
    require(len(captures) == len(order), "incomplete sequence")
    first, seen = captures[0], set()
    rows = []
    for index, (gate, values) in enumerate(zip(order, captures)):
        build, settings, converted, served, ok = values
        split = wave == 64 and arm == "fixed"
        same = not split or gate == order[0]
        require((build == first[0]) == same, "incorrect shader-cache key equivalence")
        require((settings == first[1]) == same, "incorrect manifest setting equivalence")
        require(converted == int(build not in seen), "unexpected conversion count")
        seen.add(build)
        expected = "on" if wave == 64 and gate == "1" else "off"
        require(ok == int(served == expected), "wrong payload comparison")
        require(ok == int(arm == "fixed" or wave == 32 or gate == order[0]),
                "unexpected cache behavior")
        rows.append((arm, wave, order, index + 1, gate, int(same), int(same), converted, served, ok))
    return rows


def sequence(command, inputs, arm, wave, order, wine):
    with TemporaryDirectory(prefix="larp-cache-probe-") as temp:
        folder = Path(temp)
        for kind, data in inputs.items():
            (folder / (kind + ".dxil")).write_bytes(data)
        root = "Z:" + folder.as_posix() if wine else str(folder)
        records = []
        for gate in order:
            env = dict(os.environ, CHECK_DIR=root, CHECK_GATE=gate,
                       CHECK_WAVE=str(wave), LARP_HOST_FLOAT="0")
            proc = subprocess.run(command, cwd=folder, env=env, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, timeout=90)
            records.append(receipt(proc.stdout.decode(errors="replace"), proc.returncode, wave, gate))
    return evaluate(arm, wave, order, records)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("original", type=Path)
    parser.add_argument("fixed", type=Path)
    parser.add_argument("dxil", type=Path, help="authored shader outputs from the head probe")
    parser.add_argument("--wine", type=Path, help="Wine executable on Linux")
    args = parser.parse_args()
    if args.wine:
        prefix = os.environ.get("WINEPREFIX")
        if not prefix or not (Path(prefix) / "system.reg").is_file():
            parser.error("Use an initialized, separate WINEPREFIX")
    inputs = {}
    for kind, profile in (("off", "amd-wave64-no-wine"), ("on", "amd-wave64-wine")):
        source = args.dxil / f"{REV}-{profile}-left-negative-constant.dxil"
        data = source.read_bytes()
        require(data[:4] == b"DXBC", "a synthetic DXIL container is required")
        inputs[kind] = data
    require(inputs["off"] != inputs["on"], "the two emitted forms must differ")
    rows = []
    for arm, exe in (("original", args.original), ("fixed", args.fixed)):
        command = [str(args.wine.resolve())] if args.wine else []
        command.extend([str(exe.resolve()), "--test-threads=1", "--nocapture", "--ignored", "cache_probe::"])
        for wave, order in SEQUENCES:
            rows.extend(sequence(command, inputs, arm, wave, order, bool(args.wine)))
    writer = csv.writer(sys.stdout, delimiter="\t", lineterminator="\n")
    writer.writerow(COLUMNS)
    writer.writerows(rows)


if __name__ == "__main__":
    main()
