"""Pair two resident audio workers on the same Linux logical CPU."""
import argparse
import csv
import itertools
import os
from pathlib import Path
import platform
import subprocess

from build import HEAD, PARENT

WARMUP_BATCHES = 4
CONDITIONS = (1, 13, 64)
BATCH_FIELDS = ("cpu_ns", "wall_ns", "max_error", "pcm_fnv1a64", "ticket")
READY_FIELDS = ("partitions", "blocks", "avx2", "fma", "input_fnv1a64", "ir_fnv1a64", "ramp_fnv1a64")


class Worker:
    def __init__(self, exe, cpu, partitions):
        self.exe = exe
        self.cpu = cpu
        self.partitions = partitions

    def __enter__(self):
        args = ["taskset", "-c", str(self.cpu), str(self.exe), "--ignored", "--exact", "--nocapture",
                "--test-threads=1", "dsp::stream_timing::measure_reverb"]
        env = {**os.environ, "DSP_TIMING_PARTITIONS": str(self.partitions), "LARP_DSP_REVERB": "1"}
        self.process = subprocess.Popen(args, text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=subprocess.STDOUT, env=env)
        return self

    def __exit__(self, exc_type, exc, traceback):
        if exc_type is not None:
            if self.process.poll() is None:
                self.process.terminate()
            self.process.communicate(timeout=10)
            return
        out, _ = self.process.communicate("exit\n", timeout=10)
        if self.process.returncode or "test result: ok. 1 passed" not in out:
            raise RuntimeError(f"Audio worker did not finish its test. Output: {out}")

    def read(self, marker, fields):
        prefix = marker + "\t"
        lines = []
        while line := self.process.stdout.readline():
            if prefix in line:
                return dict(zip(fields, line.split(prefix, 1)[1].strip().split("\t"), strict=True))
            lines.append(line)
        raise RuntimeError("Worker closed stdout before " + marker + "\n" + "".join(lines))

    def batch(self):
        self.process.stdin.write("batch\n")
        self.process.stdin.flush()
        return self.read("DSP_TIMING", BATCH_FIELDS)


def measure_condition(working, cpu, count, condition, pairs, writer):
    parent = working / "parent/worker"
    alternative = working / ("head/worker" if condition == "AB" else "parent/worker")
    with Worker(parent, cpu, count) as a, Worker(alternative, cpu, count) as b:
        config = a.read("DSP_READY", READY_FIELDS)
        assert b.read("DSP_READY", READY_FIELDS) == config
        assert config["partitions"] == str(count)
        assert config["avx2"] == config["fma"] == "true", config
        nblocks = int(config["blocks"])
        assert nblocks == 512
        for left, right in itertools.islice(itertools.cycle(((a, b), (b, a))), WARMUP_BATCHES):
            left.batch()
            right.batch()
        print(f"{condition}, {count} partitions, {pairs} paired batches", flush=True)
        for pair in range(pairs):
            if pair % 2 == 0:
                data_a, data_b = a.batch(), b.batch()
            else:
                data_b, data_a = b.batch(), a.batch()
            row = {"condition": condition, "pair": pair, "order": "AB" if pair % 2 == 0 else "BA", **config}
            for label, data in (("a", data_a), ("b", data_b)):
                expected_ticket = 64 + nblocks * (WARMUP_BATCHES + pair + 1)
                assert int(data["ticket"]) == expected_ticket
                assert float(data["max_error"]) <= 2e-6
                row.update({f"{label}_{key}": data[key] for key in BATCH_FIELDS})
            writer.writerow(row)


def describe(cpu):
    model = next(line.split(":", 1)[1].strip() for line in Path("/proc/cpuinfo").read_text().splitlines()
                 if line.startswith("model name"))
    syscpu = Path(f"/sys/devices/system/cpu/cpu{cpu}")
    sysfiles = {"thread_siblings": "topology/thread_siblings_list", "governor": "cpufreq/scaling_governor"}
    settings = {"parent": PARENT, "head": HEAD, "kernel": platform.release(), "machine": platform.machine(),
                "cpu_model": model, "logical_cpu": cpu, "warmup_batches": WARMUP_BATCHES,
                "rustc": subprocess.check_output(["rustc", "--version"], text=True).strip()}
    for key, relative in sysfiles.items():
        path = syscpu / relative
        settings[key] = path.read_text().strip() if path.is_file() else "unavailable"
    return settings


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workers", type=Path)
    parser.add_argument("results", type=Path)
    parser.add_argument("--cpu", type=int, required=True)
    parser.add_argument("--pairs", type=int, default=64)
    parser.add_argument("--aa-pairs", type=int, default=32)
    args = parser.parse_args()
    assert platform.system() == "Linux" and platform.machine() == "x86_64"
    assert args.cpu in os.sched_getaffinity(0)
    assert all(n >= 2 and n % 2 == 0 for n in (args.pairs, args.aa_pairs))
    assert (args.workers / "parent/source-sha.txt").read_text().strip() == PARENT
    assert (args.workers / "head/source-sha.txt").read_text().strip() == HEAD
    args.results.mkdir()
    settings = describe(args.cpu)
    settings.update(ab_pairs=args.pairs, aa_pairs=args.aa_pairs)
    (args.results / "settings.tsv").write_text("".join(f"{key}\t{value}\n" for key, value in settings.items()))
    with (args.results / "pairs.tsv").open("w", newline="") as stream:
        row_fields = ["condition", "pair", "order", *READY_FIELDS]
        row_fields.extend(f"{label}_{field}" for label in ("a", "b") for field in BATCH_FIELDS)
        writer = csv.DictWriter(stream, fieldnames=row_fields, delimiter="\t", lineterminator="\n")
        writer.writeheader()
        for condition, npairs in (("AB", args.pairs), ("AA", args.aa_pairs)):
            for partitions in CONDITIONS:
                measure_condition(args.workers.resolve(), args.cpu, partitions, condition, npairs, writer)
                stream.flush()


if __name__ == "__main__":
    main()
