#!/usr/bin/env python3
"""Compare production XMA pumping and PCM by output ring with balanced run order."""
import argparse
import csv
import hashlib
import itertools
import math
import os
from pathlib import Path
import re
import statistics
import struct
import subprocess
import tempfile


ARMS = ("145c1169", "f21a0d60", "4649-preserve-pcm", "count-halves", "parallel-sign")
CASES = ("mono6", "mono60", "stereo6", "stereo29", "stereo-loop", "stereo-8", "mono-live", "mono-live-8", "stereo-midpoint")
SHAPES = tuple(itertools.product(CASES, (2, 31)))
NAME = "audio::voicebench::xma_voice_integration_bench"
PAIRS = ((1, 2), (1, 3), (1, 4), (2, 3), (2, 4), (3, 4))


def run(root, arm, case, size, cpu, cycles, folder=None):
    env = dict(os.environ, VOICEBENCH_CASE=case, VOICEBENCH_FRAMES=str(root / "fixtures"),
               VOICEBENCH_RING_BLOCKS=str(size), VOICEBENCH_ROUNDS=str(cycles))
    env.pop("VOICEBENCH_DUMP", None)
    if folder:
        env["VOICEBENCH_DUMP"] = str(folder)
    bank = os.environ.get("VOICEBENCH_BANK")
    assert bank in (None, "forward", "reverse")
    use_shared = bank and arm != "145c1169"
    env["VOICEBENCH_ARM"] = arm
    cmd = ["taskset", "-c", str(cpu), root / "bin" / (bank if use_shared else arm),
           "--ignored", "--exact", NAME, "--nocapture", "--test-threads=1"]
    proc = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=90)
    assert proc.returncode == 0 and "ok. 1 passed" in proc.stdout, (proc.stdout, proc.stderr)
    if use_shared:
        index = ARMS.index(arm) - 1
        if bank == "reverse":
            index = 3 - index
        assert proc.stdout.count(f"SELECTED_PCM arm={arm} position={index}") == 1
    else:
        assert "SELECTED_PCM" not in proc.stdout
    line = re.search(r"VOICEBENCH (.*)", proc.stdout)[1]
    info = dict(item.split("=") for item in line.split())
    assert info.pop("case") == case
    data = {k: int(v) for k, v in info.items()}
    assert data["rounds"] == cycles and data["rings"] == size
    return data


def inspect(root, cpu, out):
    prior = {}
    shapes = {}
    with (out / "pcm.tsv").open("w", newline="") as stream:
        emit = csv.writer(stream, delimiter="\t", lineterminator="\n")
        emit.writerow(("case", "rings", "arm", "voice", "words", "different_from_main",
                       "max_lsb", "rms_lsb", "nonzero_words", "sha256"))
        for case, size in SHAPES:
            reference = {}
            for arm in ARMS:
                with tempfile.TemporaryDirectory() as tmp:
                    d = Path(tmp)
                    info = run(root, arm, case, size, cpu, 1, d)
                    fingerprint = tuple(info[key] for key in ("voices", "frames", "blocks", "ticks"))
                    assert shapes.setdefault((case, size), fingerprint) == fingerprint
                    for voice in range(info["voices"]):
                        data = (d / f"{case}-{voice}.pcm").read_bytes()
                        digest = hashlib.sha256(data).hexdigest()
                        assert len(data) == info["blocks"] * 256 // info["voices"]
                        assert prior.setdefault((case, arm, voice), digest) == digest
                        baseline = reference.setdefault(voice, data)
                        changed = total = peak = 0
                        if baseline != data:
                            for (aa,), (bb,) in zip(struct.iter_unpack("<h", data), struct.iter_unpack("<h", baseline)):
                                diff = abs(aa - bb)
                                changed += diff != 0
                                peak = max(peak, diff)
                                total += diff*diff
                        words = len(data)//2
                        nz = sum(1 for (sample,) in struct.iter_unpack("<h", data) if sample)
                        assert bool(nz) == (case not in ("mono6", "mono60")), case
                        emit.writerow((case,size,arm,voice,words,changed,peak,f"{math.sqrt(total/words):.7f}",nz,digest))
            print("PCM", case, size, shapes[case,size], flush=True)
    return shapes


def ordering(block):
    # Each group of ten blocks contains every cyclic rotation and its exact reverse.
    cut = block//2 % len(ARMS)
    seq = ARMS[cut:] + ARMS[:cut]
    return seq if block % 2 == 0 else seq[::-1]


def measure(root, cpu, out, blocks, cycles):
    out.mkdir(parents=True)
    shapes = inspect(root, cpu, out)
    with (out / "times.tsv").open("w", newline="") as stream:
        writer = None
        for b in range(blocks):
            offset = (5*b) % len(SHAPES)
            for case, size in SHAPES[offset:] + SHAPES[:offset]:
                for order, arm in enumerate(ordering(b)):
                    x = run(root, arm, case, size, cpu, cycles)
                    shape = x["voices"], x["frames"], x["blocks"], x["ticks"] // cycles
                    assert x["ticks"] % cycles == 0 and shape == shapes[case, size]
                    if writer is None:
                        writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
                        writer.writerow(("block", "position", "arm", "case", "cpu", *x.keys()))
                    writer.writerow((b, order, arm, case, cpu, *x.values()))
                stream.flush()
            print("timed block", b+1, "/", blocks, flush=True)


def summarize(out):
    bins = {}
    with (out / "times.tsv").open(newline="") as f:
        for r in csv.DictReader(f, delimiter="\t"):
            b, position, arm = int(r["block"]), int(r["position"]), r["arm"]
            assert ordering(b)[position] == arm
            key = r["case"], int(r["rings"])
            tags = int(r["voices"]), int(r["frames"]), int(r["blocks"]), int(r["rounds"]), int(r["ticks"])
            assert min(tags) > 0 and key in SHAPES
            vals = bins.setdefault(key, {}).setdefault(b, {})
            assert arm not in vals
            vals[arm] = (position, tags, r)
    assert set(bins) == set(SHAPES)
    total = len(bins[SHAPES[0]])
    assert total > 0 and total % (2*len(ARMS)) == 0
    with (out / "deltas.tsv").open("w", newline="") as stream:
        writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
        writer.writerow(("case","rings","reference","candidate","metric","pairs","reference_ns","candidate_ns",
                          "median_pct","q1_pct","q3_pct","ab_pct","ba_pct","lower_pairs"))
        for case, size in SHAPES:
            assert set(bins[case, size]) == set(range(total))
            for left, right in PAIRS:
                for metric in ("cpu_per_frame","wall_per_frame","wall95","cpu95"):
                    aa, bb, all_values, ab, ba = [], [], [], [], []
                    for b, choices in bins[case, size].items():
                        assert set(choices) == set(ARMS)
                        x, y = (choices[ARMS[a]] for a in (left, right))
                        assert x[1] == y[1]
                        def value(record):
                            r = record[2]
                            if metric.endswith("_per_frame"):
                                key = metric.split("_")[0]+"_ns"
                                duration = int(r[key])
                                if key == "cpu_ns":
                                    duration -= int(r["ticks"])*int(r["clock_cpu50"])
                                return duration / (int(r["frames"])*int(r["rounds"]))
                            return int(r[metric])
                        a, z = value(x), value(y)
                        assert min(a, z) > 0
                        pct = 100*(z/a-1)
                        aa.append(a)
                        bb.append(z)
                        all_values.append(pct)
                        (ab if x[0] < y[0] else ba).append(pct)
                    assert len(ab) == len(ba) == total // 2
                    q1, mid, q3 = statistics.quantiles(all_values, n=4, method="inclusive")
                    writer.writerow((case, size, ARMS[left], ARMS[right], metric, total,
                        *(f"{v:.3f}" for v in (statistics.median(aa),statistics.median(bb),mid,q1,q3,
                                             statistics.median(ab),statistics.median(ba))),
                        sum(d < 0 for d in all_values)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--build", type=Path)
    parser.add_argument("--cpu", type=int, default=29)
    parser.add_argument("--blocks", type=int, default=20)
    parser.add_argument("--rounds", type=int, default=6)
    args = parser.parse_args()
    if args.build:
        assert args.blocks > 0 and args.blocks % 10 == 0
        measure(args.build.resolve(), args.cpu, args.out, args.blocks, args.rounds)
    summarize(args.out)
