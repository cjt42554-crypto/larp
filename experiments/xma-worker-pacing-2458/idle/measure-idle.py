#!/usr/bin/env python3
"""Compare identical two-worker builds with periodic and inactive-only parking policies."""
from argparse import ArgumentParser
from pathlib import Path
import csv
import hashlib
import json
import os
import subprocess
import sys


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_bins(args):
    paths = {}
    stamps = {}
    for method in ("current", "inactive"):
        root = args.bin / method
        name = "head-plain-" + args.target
        exe = root / (name + (".exe" if "windows" in args.target else ""))
        receipt = json.loads((root / (name + ".json")).read_text())
        for key, expected in receipt["probe_sha256"].items():
            assert digest(args.kit / key) == expected
        assert receipt["idle_role"] == method
        assert receipt["commit"] == "3535caa608a11ef59cd2a14df3d3b118c0566f84"
        assert receipt["upstream_audio_sha256"] == "78c37089f1d18588544e457c872cd9e3ccb4b8817e0ef22a59c192b440c5b530"
        assert digest(exe) == receipt["binary_sha256"]
        assert digest(args.kit / "active-mono.hex") == receipt["fixture_sha256"]
        assert receipt["idle_patch_sha256"] == digest(Path(__file__).with_name("xma-idle-only-inactive.patch"))
        assert (receipt["compiled_audio_sha256"] == receipt["upstream_audio_sha256"]) == (method == "current")
        paths[method] = exe
        stamps[method] = receipt
    for field in ("cargo_lock_sha256","builder_sha256","compiled_probe_sha256","rustc","build_target","switch_source_sha256"):
        assert stamps["current"][field] == stamps["inactive"][field]
    return paths, stamps


def measure(args):
    sys.path.insert(0, str(args.kit.resolve()))
    import matrix
    paths, stamps = verify_bins(args)
    args.out.mkdir()
    commands = []
    for b in range(args.rounds):
        for scenario in args.scenarios:
            first = "inactive" if b % 2 else "current"
            second = "current" if b % 2 else "inactive"
            for position, version in enumerate((first, second)):
                commands.append((b, scenario, position, version))
    with (args.out / "samples.tsv").open("w", newline="") as f:
        writer = None
        for b, scenario, position, version in commands:
            cmd = [str(paths[version].resolve()),scenario,str(args.ticks),str(args.voices),"12","4"]
            if args.wine:
                cmd.insert(0, str(args.wine))
            env = os.environ | {"LARP_AUDIO_LOCK": "0", "LARP_XMA_PRIORITY": "1", "XMA_PROBE_RAW": "0"}
            result = subprocess.run(cmd,capture_output=True,text=True,timeout=20+args.ticks*0.011,env=env)
            name = f"{b+1:02d}-{scenario}-{version}"
            (args.out / (name+".log")).write_text(result.stdout)
            assert result.returncode == 0, (name,result.stderr[-800:])
            trial = matrix.verify(result.stdout,"head",False)
            assert trial["workers"] == "2" and trial["scenario"] == scenario
            assert int(trial["voices"]) == args.voices and int(trial["ticks"]) == args.ticks
            sched = [dict(item.split("=",1) for item in line.split()[1:])
                     for line in result.stdout.splitlines() if line.startswith("SWITCHES ")]
            if args.target == "host":
                assert len(sched)==1
                assert 0 <= int(sched[0]["smaller"]) <= int(sched[0]["larger"])
            else:
                assert not sched
            row = dict(round=b+1,position=position,version=version,
                       binary_sha256=stamps[version]["binary_sha256"],**trial)
            if sched:
                row.update(sched[0])
            if writer is None:
                writer = csv.DictWriter(f,fieldnames=list(row),delimiter="\t",lineterminator="\n")
                writer.writeheader()
            writer.writerow(row)
            f.flush()
            print(name, trial["process_cpu_pct"], trial["missing"], sched, flush=True)


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("kit",type=Path)
    cli.add_argument("bin",type=Path)
    cli.add_argument("out",type=Path)
    cli.add_argument("--wine",type=Path)
    cli.add_argument("--target",default="host")
    cli.add_argument("--ticks",type=int,default=400)
    cli.add_argument("--voices",type=int,default=16)
    cli.add_argument("--rounds",type=int,default=6)
    cli.add_argument("--scenarios",nargs="+",choices=("idle","balanced","even","odd"),default=("idle","balanced","even","odd"))
    args=cli.parse_args()
    assert args.rounds>0 and args.rounds%2==0
    measure(args)
