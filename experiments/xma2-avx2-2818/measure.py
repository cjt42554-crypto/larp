"""Verify PCM readback and run paired timing on the production Voice benchmark."""

import argparse
import csv
import hashlib
import itertools
import json
import os
import random
import re
import statistics
import subprocess
from array import array
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
CASES = ("mono6", "mono60", "stereo6", "stereo29", "stereo-loop", "stereo-8")
VARIANTS = ("baseline", "avx2", "portable")
TEST = "audio::voicebench::xma_voice_integration_bench"
STATS = ("wall50", "wall95", "cpu50", "cpu95", "wall_ns", "cpu_ns", "cpu_adjusted_ns")


def trial(variant, case, rings, rounds, cpu, dump=None):
    env = dict(os.environ, VOICEBENCH_CASE=case, VOICEBENCH_FRAMES=str(HERE),
               VOICEBENCH_RING_BLOCKS=str(rings), VOICEBENCH_ROUNDS=str(rounds))
    env.pop("VOICEBENCH_DUMP", None)
    if dump is not None:
        env["VOICEBENCH_DUMP"] = str(dump)
    output = subprocess.run(
        ["taskset", "-c", str(cpu), str(HERE / f"voicebench-{variant}"),
         "--exact", TEST, "--ignored", "--nocapture", "--test-threads=1"],
        env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, check=False,
    )
    if output.returncode:
        raise RuntimeError(output.stdout)
    line = re.search(r"VOICEBENCH (.+)", output.stdout)
    if line is None:
        raise RuntimeError(output.stdout)
    row = {key: (value if key == "case" else int(value))
           for key, value in (field.split("=") for field in line[1].split())}
    row["variant"] = variant
    row["cpu"] = cpu
    row["cpu_adjusted_ns"] = row["cpu_ns"] - row["clock_cpu50"] * row["ticks"]
    return row


def verify(cases, ring_options, variants, cpu, directory):
    path = directory / "pcm"
    summary = {}
    with (directory / "pcm.tsv").open("w", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t")
        writer.writerow(("case", "ring_blocks", "voice", "frames_all_voices",
                         "blocks_all_voices", "pcm_bytes", "peak_i16", "sha256", "matching_variants"))
        for case in cases:
            first_hashes = None
            for rings in ring_options:
                rows = {variant: trial(variant, case, rings, 1, cpu, path / f"{rings}-{variant}")
                        for variant in variants}
                for variant in variants[1:]:
                    for key in ("voices", "frames", "blocks", "ticks"):
                        assert rows["baseline"][key] == rows[variant][key], (case, rings, variant, key)
                counts = rows["baseline"]
                digests = []
                for index in range(counts["voices"]):
                    name = f"{case}-{index}.pcm"
                    baseline = (path / f"{rings}-baseline" / name).read_bytes()
                    for variant in variants[1:]:
                        candidate = (path / f"{rings}-{variant}" / name).read_bytes()
                        assert baseline == candidate, (case, rings, index, variant, "PCM mismatch")
                    assert len(baseline) * counts["voices"] == 256 * counts["blocks"]
                    digest = hashlib.sha256(baseline).hexdigest()
                    pcm = array("h", baseline)
                    peak = max(-min(pcm), max(pcm))
                    assert (peak > 0) == case.startswith("stereo")
                    writer.writerow((case, rings, index, counts["frames"], counts["blocks"],
                                     len(baseline), peak, digest, ",".join(variants)))
                    digests.append(digest)
                if counts["voices"] > 1:
                    assert len(set(digests)) == 2, (case, "expected both phase patterns")
                if first_hashes is None:
                    first_hashes = digests
                assert first_hashes == digests, (case, "PCM changed with ring size")
                summary[case, rings] = counts
                print(f"verified {case} ring={rings}, {counts['voices']} voices, "
                      f"{counts['frames']} frames, {counts['blocks']} blocks", flush=True)
    return summary


def summarize(pairs, variants, path):
    with path.open("w", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t")
        writer.writerow(("case", "ring_blocks", "candidate", "metric", "pairs", "baseline_median_ns",
                         "candidate_median_ns", "paired_delta_median_pct", "delta_q1_pct", "delta_q3_pct"))
        for (case, rings), samples in sorted(pairs.items()):
            for candidate in variants[1:]:
                for stat in STATS:
                    # Report per-playback totals for fixed work regardless of repeat count.
                    replay_metric = stat.endswith("_ns")
                    before = [row["baseline"][stat] / (row["baseline"]["rounds"] if replay_metric else 1)
                              for row in samples]
                    after = [row[candidate][stat] / (row[candidate]["rounds"] if replay_metric else 1)
                             for row in samples]
                    deltas = [100 * (value / baseline - 1) for baseline, value in zip(before, after)]
                    quartiles = statistics.quantiles(deltas, n=4, method="inclusive") if len(deltas) > 1 else deltas * 3
                    writer.writerow((case, rings, candidate, stat, len(samples), f"{statistics.median(before):.1f}",
                                     f"{statistics.median(after):.1f}", f"{statistics.median(deltas):.3f}",
                                     f"{quartiles[0]:.3f}", f"{quartiles[2]:.3f}"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cpu", type=int, default=8)
    parser.add_argument("--pairs", type=int, default=12)
    parser.add_argument("--variants", choices=VARIANTS, nargs="+", default=VARIANTS[:2])
    parser.add_argument("--rounds", type=int, default=8)
    parser.add_argument("--rings", type=int, choices=range(1, 32), nargs="+", default=(2, 31))
    parser.add_argument("--cases", choices=CASES, nargs="+", default=CASES)
    parser.add_argument("--out", type=Path, default=HERE / "results")
    args = parser.parse_args()
    if args.pairs < 0 or args.rounds <= 0:
        parser.error("Need nonnegative pairs and positive rounds")
    if len(args.variants) < 2 or args.variants[0] != "baseline" or len(set(args.variants)) != len(args.variants):
        parser.error("List baseline first, then distinct candidate names")
    args.out.mkdir(parents=True, exist_ok=True)
    checked = verify(args.cases, args.rings, args.variants, args.cpu, args.out)
    if args.pairs == 0:
        return
    rng = random.Random(3828)
    orders = list(itertools.permutations(args.variants))
    rng.shuffle(orders)
    pairs = defaultdict(list)
    with (args.out / "timings.jsonl").open("w", buffering=1) as raw:
        keys = list(checked)
        for pair in range(args.pairs):
            rng.shuffle(keys)
            for case, rings in keys:
                rows = {}
                for position, variant in enumerate(orders[pair % len(orders)]):
                    row = trial(variant, case, rings, args.rounds, args.cpu)
                    for key in ("voices", "frames", "blocks"):
                        assert row[key] == checked[case, rings][key]
                    assert row["ticks"] == checked[case, rings]["ticks"] * args.rounds
                    raw.write(json.dumps(dict(row, pair=pair, position=position), sort_keys=True) + "\n")
                    rows[variant] = row
                pairs[case, rings].append(rows)
            print(f"finished timing pair {pair + 1}/{args.pairs}", flush=True)
    summarize(pairs, args.variants, args.out / "summary.tsv")


if __name__ == "__main__":
    main()
