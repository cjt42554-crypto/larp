#!/usr/bin/env python3
"""Capture paired Larp keyboard CPU measurements under private Wine/Xvfb."""
import argparse
import csv
import json
import os
from pathlib import Path
import queue
import re
import subprocess
import sys
import tempfile
import threading
import time

KIT = Path(__file__).resolve().parent
BASE = "729e24ee4269c150f6ce47afa50681c5b5a286a6"
HEAD = "c4376d31e5f6ace66fb9428edb3ef5560babb16f"
CASES = ["control", "idle", "held", "movement"]
WINDOWS = ["title", "presenter"]
TEST = "modules::gameinput::keyboard_cpu_witness::isolated_keyboard_cpu"
COMMON = ("pair", "order", "role", "window", "case")
CPU_FIELDS = (*COMMON, "polls", "messages", "elapsed_ns", "poll_cpu_ns", "wnd_cpu_ns",
              "poll_wait_ns", "wnd_wait_ns", "poll_slices", "wnd_slices")
POLL_FIELDS = (*COMMON, "sample", "host_keys_wall_ns", "schedule_late_ns")
CALL_FIELDS = (*COMMON, "sample", "wndproc_wall_ns")
CLOCK_FIELDS = ("pair", "order", "role", "instant_positive_ns", "instant_median_ns",
                "get_thread_times_min_delta_ns", "get_thread_times_busy_ns")
KERNEL_FIELDS = ("clock_thread_cputime_res_ns", "schedstat_min_positive_delta_ns",
                 "schedstat_busy_delta_ns", "clock_thread_cputime_busy_delta_ns")


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def schedstat(path):
    values = tuple(map(int, path.read_text().split()))
    require(len(values) == 3 and min(values) >= 0, f"Bad schedstat format for {path.name}")
    return values


def kernel_clock_check():
    wanted, completed = queue.Queue(), queue.Queue()

    def work():
        value = 0
        while (count := wanted.get()) is not None:
            for n in range(count):
                value = (value + n * 31337) & 0xff
            completed.put(value)

    thread = threading.Thread(target=work, name="clock-control")
    thread.start()
    try:
        # Compare both clocks on the same parked native thread. Reading the
        # busy caller's schedstat can miss its latest uncharged CPU slice.
        path = Path(f"/proc/self/task/{thread.native_id}/schedstat")
        clock_id = time.pthread_getcpuclockid(thread.ident)
        time.sleep(.001)
        first = previous = schedstat(path)[0]
        before = time.clock_gettime_ns(clock_id)
        increments = []
        for work_items in [128] * 16 + [80_000] * 8:
            wanted.put(work_items)
            completed.get(timeout=3)
            time.sleep(.001)
            current = schedstat(path)[0]
            require(current > previous, "Scheduler clock failed to advance for measured work")
            increments.append(current - previous)
            previous = current
        after = time.clock_gettime_ns(clock_id)
        delta, compare = previous - first, after - before
        require(delta >= 1_000_000 and 0.97 < delta / compare < 1.03,
                f"Scheduler clock disagrees with thread CPU time: {delta} vs {compare}")
        return [round(time.clock_getres(clock_id) * 1e9), min(increments), delta, compare]
    finally:
        wanted.put(None)
        thread.join()



def descendants(pid):
    pending, visited = [pid], set()
    while pending:
        one = pending.pop()
        if one in visited:
            continue
        visited.add(one)
        directory = Path(f"/proc/{one}")
        if not directory.exists():
            continue
        yield directory
        try:
            threads = list((directory / "task").iterdir())
        except FileNotFoundError:
            continue
        for thread in threads:
            try:
                pending.extend(map(int, (thread / "children").read_text().split()))
            except FileNotFoundError:
                pass


def matching_clients(pid, runtime):
    visited = set()
    for candidate in descendants(pid):
        visited.add(candidate)
        yield candidate
    # Some Wine builds spawn the test through start.exe and wineserver.
    # Accept a detached client only from this trial's private directory.
    for proc in Path("/proc").iterdir():
        if not proc.name.isnumeric() or proc in visited:
            continue
        try:
            if proc.stat().st_uid == os.getuid() and (proc / "cwd").readlink() == runtime:
                yield proc
        except (FileNotFoundError, PermissionError, ProcessLookupError):
            continue


def named_threads(pid, runtime, cpu):
    matches = []
    seen = []
    for proc in matching_clients(pid, runtime):
        found = {}
        all_names = []
        try:
            for thread in (proc / "task").iterdir():
                name = (thread / "comm").read_text().strip()
                all_names.append(name)
                if name in ("kbdbench-ui", "kbdbench-poll"):
                    require(name not in found, "Multiple threads with the same benchmark identity")
                    require(os.sched_getaffinity(int(thread.name)) == {cpu},
                            "Wine worker may have escaped the requested CPU")
                    found[name] = thread / "schedstat"
        except (FileNotFoundError, ProcessLookupError):
            continue
        if len(found) == 2:
            matches.append((found["kbdbench-poll"], found["kbdbench-ui"]))
        seen.append(all_names)
    require(len(matches) == 1, f"Wine client was not uniquely identified: {seen!r}")
    return matches[0]



def capture_process(command, env, cwd, revision, ticks, reverse, cpu):
    proc = subprocess.Popen(command, env=env, cwd=cwd, stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, encoding="utf-8", errors="replace")
    inbox = queue.Queue()
    diagnostics = []
    lines = []
    seen_revision = None
    completed = False
    passed = False
    active = None
    clock = None
    identities = None
    output = {}
    expected = [(w, k) for w in (WINDOWS[::-1] if reverse else WINDOWS) for k in CASES]

    def read_lines():
        try:
            for line in proc.stdout:
                inbox.put(line.strip())
        finally:
            inbox.put(None)

    def reply():
        proc.stdin.write("continue\n")
        proc.stdin.flush()

    reader = threading.Thread(target=read_lines, name="pipe-reader", daemon=True)
    reader.start()
    try:
        while True:
            line = inbox.get(timeout=20)
            if line is None:
                break
            if "REVISION " in line:
                require(seen_revision is None, "Duplicate source receipt")
                seen_revision = line.split("REVISION ", 1)[1]
                require(seen_revision == revision, "Incorrect source revision in test binary")
            elif line.startswith("CLOCK "):
                clock = list(map(int, line.split()[1:]))
                require(len(clock) == 4 and clock[0] > 0 and clock[2] > 0, "Windows clock probe failed")
            elif line.startswith("BEGIN "):
                _, window, scenario, count, events = line.split()
                key = (window, scenario)
                require(active is None and key not in output and key == expected[len(output)],
                        "Unexpected benchmark phase")
                require(int(count) == ticks and int(events) == (ticks // 4 if scenario == "movement" else 0),
                        "Incorrect count or event plan")
                if identities is None:
                    identities = named_threads(proc.pid, cwd, cpu)
                # The client is waiting for permission to start. Leave the first
                # /proc read until that IPC transition has settled.
                time.sleep(0.001)
                active = (key, int(events), [schedstat(path) for path in identities])
                reply()
            elif line.startswith("END "):
                _, window, scenario, elapsed, events = line.split()
                key = (window, scenario)
                require(active is not None and key == active[0] and int(events) == active[1],
                        "Message count does not match the paired plan")
                time.sleep(0.001)
                ends = [schedstat(path) for path in identities]
                deltas = [[hi - lo for lo, hi in zip(beg, end)] for beg, end in zip(active[2], ends)]
                require(all(cpu > 0 and wait >= 0 and slices >= 0 for cpu, wait, slices in deltas),
                        "Scheduler accounting did not run on both client threads")
                elapsed_ns = int(elapsed)
                require(8_000_000 * ticks <= elapsed_ns <= 9_000_000 * ticks,
                        "Test did not maintain the nominal poll cadence")
                output[key] = {"cpu": [ticks, int(events), elapsed_ns,
                                       deltas[0][0], deltas[1][0], deltas[0][1], deltas[1][1],
                                       deltas[0][2], deltas[1][2]],
                               "poll": [], "call": []}
                active = None
                reply()
            elif line.startswith("POLL "):
                _, w, k, wall, late = line.split()
                output[w, k]["poll"].append([int(wall), int(late)])
            elif line.startswith("CALL "):
                _, w, k, wall = line.split()
                output[w, k]["call"].append(int(wall))
            elif line == "COMPLETE":
                completed = True
            elif line.startswith("test result: ok. 1 passed; 0 failed"):
                passed = True
            elif line:
                diagnostics.append(line)
        require(proc.wait(timeout=10) == 0 and completed and passed and seen_revision and clock,
                "Wine test did not complete with a passing libtest result")
        require(list(output) == expected and not active, "Incomplete paired benchmark")
        for key, sample in output.items():
            require(len(sample["poll"]) == ticks and len(sample["call"]) == sample["cpu"][1],
                    f"Incomplete raw samples in {key}")
            require(max(p for p, _ in sample["poll"]) > 0 and all(p >= 0 and l >= 0 for p, l in sample["poll"]),
                    f"Invalid wall-clock samples in {key}")
            lines.append({"window": key[0], "case": key[1], **sample})
        return {"clock": clock, "cases": lines}
    except Exception:
        for line in diagnostics[-20:]:
            print(line, file=sys.stderr)
        raise
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=8)


def sample(args):
    require(re.fullmatch(r":\d+", os.environ.get("DISPLAY", "")), "Missing Xvfb display")
    require(Path(os.environ["XAUTHORITY"]).is_file(), "Missing private Xauthority")
    subprocess.run(["xdpyinfo"], stdout=subprocess.DEVNULL, check=True)
    affinity = os.sched_getaffinity(0)
    require(args.cpu in affinity, "Selected benchmark CPU not available")
    # The reader need not share the CPU assigned to the Wine client.
    spare = affinity - {args.cpu}
    if spare:
        os.sched_setaffinity(0, spare)
    env = {"PATH": os.environ["PATH"], "LANG": "C.UTF-8",
           "HOME": str(args.scratch / "home"), "WINEPREFIX": str(args.scratch / "prefix"),
           "DISPLAY": os.environ["DISPLAY"], "XAUTHORITY": os.environ["XAUTHORITY"],
           "WINEARCH": "win64", "WINEDEBUG": "-all",
           "WINEDLLOVERRIDES": "mscoree=d;mshtml=d;winewayland.drv=d",
           "LARP_CONTROLS": "pad", "LARP_IME_DETACH": "0",
           "KEYBOARD_CPU_PRIVATE": "1", "KEYBOARD_CPU_TICKS": str(args.ticks),
           "KEYBOARD_CPU_REVERSE": "1" if args.reverse else "0"}
    runtime = args.scratch / "runtime"
    runtime.mkdir()
    (args.scratch / "home").mkdir()
    wine = ["taskset", "--cpu-list", str(args.cpu), str(args.wine)]
    server = str(args.wine.with_name("wineserver"))
    try:
        boot = subprocess.run([*wine, "wineboot", "-u"], env=env, cwd=runtime,
                              capture_output=True, text=True, timeout=75)
        require(boot.returncode == 0, f"Wine prefix boot failed: {boot.stderr.strip()}")
        upstream = args.wine.parent / "../lib/vkd3d/x86_64-windows"
        for dll in ("libvkd3d-shader-1.dll", "libvkd3d-utils-1.dll", "libvkd3d-1.dll"):
            original = upstream / dll
            installed = args.scratch / f"prefix/drive_c/windows/system32/{dll}"
            if original.is_file() and not installed.exists():
                installed.symlink_to(original.resolve())
        windows_exe = "Z:" + str(args.exe.resolve()).replace("/", chr(92))
        command = [*wine, windows_exe, "--ignored", "--exact", "--nocapture",
                   "--test-threads=1", TEST]
        result = capture_process(command, env, runtime, args.revision, args.ticks, args.reverse, args.cpu)
        print(json.dumps(result))
    finally:
        subprocess.run([server, "-k"], env=env, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=8, check=False)
        subprocess.run([server, "-w"], env=env, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=8, check=False)


def collect(args):
    require(args.pairs >= 2 and args.pairs % 2 == 0, "Even number of A/B pairs required")
    require(args.ticks >= 32 and args.ticks <= 512 and args.ticks % 8 == 0,
            "Ticks must be divisible by 8 and in 32..512")
    for exe in (args.base, args.head):
        require(exe.is_file(), "Build both test binaries first")
    require(args.cpu in os.sched_getaffinity(0), "Selected CPU is outside this process affinity")
    args.output.mkdir()
    environment = {key: value for key, value in os.environ.items()
                   if key not in {"DISPLAY", "XAUTHORITY", "WAYLAND_DISPLAY"}}
    roles = {"A": (args.base, BASE), "B": (args.head, HEAD)}
    with (args.output / "kernel_clock.tsv").open("w", newline="") as f:
        out = csv.writer(f, delimiter="\t", lineterminator="\n")
        out.writerow(KERNEL_FIELDS)
        out.writerow(kernel_clock_check())

    with (
        (args.output / "cpu.tsv").open("w", newline="") as cpu,
        (args.output / "poll.tsv").open("w", newline="") as poll,
        (args.output / "wndproc.tsv").open("w", newline="") as wnd,
        (args.output / "wine_clock.tsv").open("w", newline="") as clock,
    ):
        c, p, w, clk = [csv.writer(item, delimiter="\t", lineterminator="\n")
                         for item in (cpu, poll, wnd, clock)]
        for writer, fields in ((c, CPU_FIELDS), (p, POLL_FIELDS), (w, CALL_FIELDS), (clk, CLOCK_FIELDS)):
            writer.writerow(fields)
        for pair in range(1, args.pairs + 1):
            order = "AB" if pair % 2 else "BA"
            for role in order:
                exe, revision = roles[role]
                with tempfile.TemporaryDirectory(prefix="keyboard-cpu-", dir=args.scratch) as temp:
                    command = ["xvfb-run", "-a", "-s", "-screen 0 1024x768x24 -nolisten tcp",
                               sys.executable, str(Path(__file__).resolve()), "sample",
                               "--exe", str(exe.resolve()), "--wine", str(args.wine.resolve()),
                               "--scratch", temp, "--cpu", str(args.cpu),
                               "--revision", revision, "--ticks", str(args.ticks)]
                    if (pair - 1) % 4 in {2, 3}:
                        command.append("--reverse")
                    trial = subprocess.run(command, env=environment, text=True, capture_output=True,
                                           timeout=150)
                    require(trial.returncode == 0, f"Pair {pair}/{role}: {trial.stderr}\n{trial.stdout[-1500:]}")
                    data = json.loads(trial.stdout)
                clk.writerow((pair, order, role, *data["clock"]))
                for item in data["cases"]:
                    prefix = (pair, order, role, item["window"], item["case"])
                    c.writerow((*prefix, *item["cpu"]))
                    for i, (wall, late) in enumerate(item["poll"]):
                        p.writerow((*prefix, i, wall, late))
                    for i, wall in enumerate(item["call"]):
                        w.writerow((*prefix, i, wall))
                for f in (cpu, poll, wnd, clock):
                    f.flush()
                print(f"pair {pair:02d} {order} {role} complete", flush=True)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    subs = cli.add_subparsers(dest="mode", required=True)
    run = subs.add_parser("collect")
    run.add_argument("--base", type=Path, required=True)
    run.add_argument("--head", type=Path, required=True)
    run.add_argument("--wine", type=Path, required=True)
    run.add_argument("--scratch", type=Path, required=True)
    run.add_argument("--output", type=Path, required=True)
    run.add_argument("--cpu", type=int, required=True)
    run.add_argument("--pairs", type=int, default=16)
    run.add_argument("--ticks", type=int, default=64)
    arm = subs.add_parser("sample")
    arm.add_argument("--exe", type=Path, required=True)
    arm.add_argument("--wine", type=Path, required=True)
    arm.add_argument("--scratch", type=Path, required=True)
    arm.add_argument("--cpu", type=int, required=True)
    arm.add_argument("--revision", required=True)
    arm.add_argument("--ticks", type=int, required=True)
    arm.add_argument("--reverse", action="store_true")
    args = cli.parse_args()
    (collect if args.mode == "collect" else sample)(args)


if __name__ == "__main__":
    main()
