#!/usr/bin/env python3
"""Collect only numeric readbacks and code digests from the standalone wave-width diagnostic."""
from argparse import ArgumentParser
import csv
from hashlib import sha256
from pathlib import Path
import re
import subprocess
import tempfile


CARDS = {
    "radeon": ("RADV", (32, 64)),
    "nvidia": ("RTX 5060", (32,)),
}


def write(folder, name, fields, rows):
    with (folder / name).open("w", newline="", encoding="utf-8") as file:
        out = csv.writer(file, delimiter="\t", lineterminator="\n")
        out.writerow(fields.split())
        out.writerows(rows)


def collect(args):
    data, physical, signatures, outcomes = [], [], [], []
    by_device = {}
    verified = set()
    args.out.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        for card, (device, widths) in CARDS.items():
            required = {(host, guest) for host in widths for guest in (0, 32, 64)
                        if host != 64 or guest != 32}
            for run in (1, 2, 3):
                for mode in ("rows", "moved"):
                    suffix = "" if run == 1 else f"-{run}"
                    path = args.logs / f"{card}-extra-width-{mode}{suffix}.log"
                    text = path.read_text()
                    assert any(device in l and "Found device:" in l for l in text.splitlines())
                    assert "skipping mbcnt wave-width" not in text
                    assert ("host WaveSize(64) unavailable" in text) == (64 not in widths)
                    key = (card, run, mode)
                    code = {}
                    for line in text.splitlines():
                        if line.startswith("WAVE_CODE "):
                            _, host, guest, payload = line.split()
                            host, guest = int(host), int(guest)
                            assert (host, guest) not in code
                            container = bytes.fromhex(payload)
                            assert container[:4] == b"DXBC"
                            digest = sha256(container).hexdigest()
                            assert by_device.setdefault((card, host, guest), digest) == digest
                            if digest not in verified:
                                src = tmp / "container.dxil"
                                src.write_bytes(container)
                                test = subprocess.run([args.dxv, src, "-o=" + str(tmp / "validated.dxil")],
                                                      capture_output=True, text=True)
                                assert test.returncode == 0 and "Validation succeeded" in test.stdout + test.stderr
                                verified.add(digest)
                            code[host, guest] = digest
                            signatures.append((*key, host, guest, len(container), digest, "passed"))
                        elif line.startswith("WAVE_HOST "):
                            vals = list(map(int, line.split()[1:]))
                            assert len(vals) == 4
                            physical.append((*key, *vals))
                        elif line.startswith("WAVE_ROW "):
                            vals = list(map(int, line.split()[1:]))
                            assert len(vals) == 8
                            host, guest, selected, thread, *outcome = vals
                            actual = selected + (32 if mode == "moved" else 0)
                            data.append((*key, host, guest, selected, actual, thread, *outcome))
                    assert set(code) == required
                    done, = re.findall(r"^WAVE_RESULT (\d+) (\d+)$", text, re.M)
                    status, = re.findall(r"^test result: (\w+)\.", text, re.M)
                    assert status == ("FAILED" if mode == "moved" else "ok")
                    if mode == "moved":
                        assert "unexpected per-thread mbcnt records" in text
                    outcomes.append((*key, *done, status))
    write(args.out, "host.tsv", "card run mode width thread count lane", physical)
    write(args.out, "reads.tsv", "card run mode width guest expected_selection input_selection thread lo hi chain ballot", data)
    write(args.out, "dxv.tsv", "card run mode width guest bytes sha256 validation", signatures)
    write(args.out, "runs.tsv", "card run mode checked mismatches status", outcomes)
    print(f"Checked {len(verified)} distinct DXIL containers across {len(outcomes)} test processes")


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("logs", type=Path)
    cli.add_argument("out", type=Path)
    cli.add_argument("--dxv", default="dxv")
    collect(cli.parse_args())
