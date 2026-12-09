#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Pair the same bounded Larp heap operations on two warmed D3D12 processes."""

import argparse
from contextlib import ExitStack
import csv
import os
from pathlib import Path
import queue
import subprocess
import threading

LAB = Path(__file__).resolve().parent
TEST = "heaps::fit_bench::healthy_heap_cost_worker"
ADAPTERS = {"radeon": "1002:13c0", "nvidia": "10de:2d59"}
LAYOUTS = ("empty-fit", "fragmented", "grow")


class Worker:
    def __init__(self, name, wine, binary, env, directory):
        self.name = name
        self.directory = directory
        self.messages = queue.Queue()
        self.heaps = None
        self.output = []
        self.err = (directory / f"{name}.stderr").open("w")
        self.process = subprocess.Popen(
            [wine, binary, TEST, "--exact", "--ignored", "--nocapture", "--test-threads=1"],
            env=env, cwd=directory, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=self.err, text=True, encoding="utf-8", errors="replace", bufsize=1,
        )
        self.thread = threading.Thread(target=self.read, daemon=True)
        self.thread.start()

    def read(self):
        try:
            for line in self.process.stdout:
                self.output.append(line)
                self.messages.put(line)
        finally:
            self.messages.put(None)

    def until(self, tag, timeout):
        while True:
            try:
                line = self.messages.get(timeout=timeout)
            except queue.Empty as err:
                raise RuntimeError(f"{self.name} did not print {tag}") from err
            if line is None:
                raise RuntimeError(f"{self.name} exited before {tag}; read {self.name}.stderr")
            if tag + "\t" in line:
                return line.split(tag + "\t", 1)[1].strip().split("\t")

    def ready(self, pci):
        assert self.until("HEAP_DEVICE", 25) == [pci, "0"]
        self.heaps = int(self.until("HEAP_READY", 25)[0])
        assert self.heaps == 128 << 20

    def request(self, layout, steps):
        self.process.stdin.write(f"{layout}\t{steps}\n")
        self.process.stdin.flush()
        actual, n, duration, created = self.until("HEAP_SAMPLE", 15)
        duration, created = int(duration), int(created)
        assert actual == layout and int(n) == steps and duration > 0
        assert created == int(layout == "grow")
        return duration, created

    def finish(self, growth_count):
        self.process.stdin.write("exit\t0\n")
        self.process.stdin.flush()
        assert self.until("HEAP_END", 10) == [str(1 + growth_count), "1"]
        assert self.process.wait(timeout=8) == 0

    def close(self):
        self.process.stdin.close()
        if self.process.poll() is None:
            self.process.terminate()
            self.process.wait(timeout=8)
        self.thread.join(timeout=3)
        (self.directory / f"{self.name}.stdout").write_text("".join(self.output))
        self.err.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("adapter", choices=ADAPTERS)
    parser.add_argument("--wine", type=Path, required=True)
    parser.add_argument("--prefix", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--icd", type=Path)
    parser.add_argument("--cpu", type=int)
    parser.add_argument("--pairs", type=int, default=32)
    parser.add_argument("--steps", type=int, default=100_000)
    parser.add_argument("--warmups", type=int, default=4)
    parser.add_argument("--fits-only", action="store_true",
                        help="hold the first native heap throughout and omit growth timing")
    parser.add_argument("--second", choices=("base", "candidate"), default="candidate",
                        help="use the base executable twice for a measurement control")
    parser.add_argument("--reverse-start", action="store_true",
                        help="start the second worker before the base worker")
    options = parser.parse_args()
    assert options.pairs > 0 and options.pairs % 2 == 0
    cpu = options.cpu if options.cpu is not None else max(os.sched_getaffinity(0))
    os.sched_setaffinity(0, {cpu})
    work = options.output.resolve()
    work.mkdir(parents=True)
    icd = options.icd or Path(f"/usr/share/vulkan/icd.d/{options.adapter}_icd.json")
    pci = ADAPTERS[options.adapter]
    layouts = LAYOUTS[:-1] if options.fits_only else LAYOUTS
    env = {
        key: value for key, value in os.environ.items()
        if not key.startswith(("LARP_", "VKD3D_", "DXVK_", "WINE"))
        and key not in ("DISPLAY", "WAYLAND_DISPLAY", "VK_INSTANCE_LAYERS")
    }
    env.update(
        HEAP_FIT_PCI=pci,
        WINEPREFIX=str(options.prefix.resolve()),
        WINEDEBUG="-all",
        WINEDLLOVERRIDES="d3d12,d3d12core,dxgi=n;mscoree=d;mshtml=d",
        VK_DRIVER_FILES=str(icd.resolve()),
        VKD3D_SHADER_CACHE_PATH="Z:" + str(work),
        VKD3D_SHADER_CACHE="0",
        VKD3D_DEBUG="info",
        DXVK_CONFIG="dxgi.hideNvidiaGpu = False",
        DXVK_LOG_PATH=str(work),
    )
    with ExitStack() as stack:
        workers = {}
        roles = ("candidate", "base") if options.reverse_start else ("base", "candidate")
        for variant in roles:
            executable = "base" if variant == "base" else options.second
            binary = Path((LAB / f"exe-{executable}.txt").read_text().strip()).resolve()
            worker = Worker(variant, options.wine.resolve(), binary, env, work)
            stack.callback(worker.close)
            worker.ready(pci)
            workers[variant] = worker
        (work / "config.txt").write_text(
            f"adapter={pci}\ncpu={cpu}\npairs={options.pairs}\nsteps={options.steps}\n"
            f"warmups={options.warmups}\nmax_simultaneous_bytes={sum(w.heaps for w in workers.values())}\n"
            f"second_executable={options.second}\nfirst_worker={roles[0]}\n"
            f"scenarios={','.join(layouts)}\n"
        )
        for _ in range(options.warmups):
            for layout in layouts:
                for worker in workers.values():
                    worker.request(layout, 1 if layout == "grow" else options.steps)
        with (work / "pairs.tsv").open("w") as file:
            rows = csv.writer(file, delimiter="\t", lineterminator="\n")
            rows.writerow(("pair", "order", "layout", "iterations", "base_ns",
                           "candidate_ns", "base_creations", "candidate_creations"))
            for sample in range(options.pairs):
                order = ("base", "candidate") if sample % 2 == 0 else ("candidate", "base")
                rotation = sample % len(layouts)
                for layout in layouts[rotation:] + layouts[:rotation]:
                    steps = 1 if layout == "grow" else options.steps
                    results = {name: workers[name].request(layout, steps) for name in order}
                    before, after = results["base"], results["candidate"]
                    rows.writerow((sample, "AB" if sample % 2 == 0 else "BA",
                                   layout, steps, before[0], after[0], before[1], after[1]))
                file.flush()
        growth = 0 if options.fits_only else options.warmups + options.pairs
        for worker in workers.values():
            worker.finish(growth)


if __name__ == "__main__":
    main()
