#!/usr/bin/env python3
"""Test the precise idle policy and prove three broken policies fail the expected tests."""
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

PIN = "3535caa608a11ef59cd2a14df3d3b118c0566f84"
MODULE = "crates/larp-hle/src/modules/audio.rs"
HERE = Path(__file__).resolve().parent
LIVE = "real_xma_workers_handle_reallocation_and_unnotified_refill"
WAKE = "indefinite_park_keeps_wakes_before_registration_and_before_park"
POLICY = "worker_poll_tracks_enabled_slots_including_drained_slots"
CHANGES = [
    ("clean", "", "", LIVE, ""),
    ("fixed-timer", "(has_enabled_context || (cfg!", "(true || (cfg!", POLICY, "assertion"),
    ("missing-token", "                thread.unpark();\n            }\n        };",
     "                let _ = thread;\n            }\n        };", WAKE, "worker missed its wake without a timer"),
    ("park-drained", "        let has_enabled_context = !busy.is_empty();",
     "        let has_enabled_context = busy.iter().any(|&slot| self.slots[slot as usize].state.load(Ordering::Acquire) == SLOT_ACTIVE);",
     LIVE, "did not repeat empty drained scans"),
]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def prepare(repo, initial):
    initial.mkdir()
    command = ["git", "-C", repo, "archive", PIN, "Cargo.toml", "crates/larp-formats", MODULE, "tools/audio-tests"]
    with subprocess.Popen(command, stdout=subprocess.PIPE) as proc:
        subprocess.run(["tar", "-xf", "-", "-C", initial], stdin=proc.stdout, check=True)
        assert proc.wait() == 0
    manifest = initial / "Cargo.toml"
    trimmed, replacements = re.subn(r"(?m)^members = \[.*\]$", 'members = ["crates/larp-formats"]', manifest.read_text())
    assert replacements == 1
    manifest.write_text(trimmed)
    for name in ("xma-idle-only-inactive.patch", "xma-idle-lifecycle-smoke.patch"):
        subprocess.run(["git", "apply", "--whitespace=error-all", HERE / name], cwd=initial, check=True)
    assert digest(initial / MODULE) == "2613a0bc54e4270038f107d7fcf9bb73d6117929b21c06284c30659acc0aa2bd"


def test_changes(base, repo, repeats):
    env = dict(os.environ, CARGO_NET_OFFLINE="true", CARGO_INCREMENTAL="0", CARGO_PROFILE_TEST_DEBUG="0",
               CARGO_TARGET_DIR=str(base / "target"))
    for name in ("LARP_XMA_DUMP", "LARP_AUDIO_LOCK", "LARP_VOICE_LOG"):
        env.pop(name, None)
    prepare(repo, base / "initial")
    for role, old, new, test, fragment in CHANGES:
        cwd = base / role
        shutil.copytree(base / "initial", cwd)
        src = cwd / MODULE
        if old:
            contents = src.read_text()
            assert contents.count(old) == 1
            src.write_text(contents.replace(old, new))
        cargo = ["cargo", "+1.100.1", "test", "--manifest-path", "tools/audio-tests/Cargo.toml",
                 "--locked", "--offline", "--lib", "--no-run", "-j", "2", "--message-format=json"]
        report = subprocess.check_output(cargo, cwd=cwd, env=env, text=True)
        lines = map(json.loads, report.splitlines())
        exe, = [x["executable"] for x in lines if x["reason"] == "compiler-artifact" and x.get("executable")
                and x["target"]["name"] == "larp_audio_tests" and not x["fresh"]]
        for selector in ([test] if old else [test, WAKE]):
            count = 1 if old else repeats
            for _ in range(count):
                result = subprocess.run([exe, selector, "--test-threads=1"], env=env, cwd=cwd,
                                        text=True, capture_output=True, timeout=15)
                text = result.stdout + result.stderr
                assert "running 1 test" in text and selector in text, text[-700:]
                if old:
                    assert result.returncode != 0 and "test result: FAILED" in text and fragment in text, text[-700:]
                else:
                    assert result.returncode == 0 and "1 passed; 0 failed;" in text, text[-700:]
            yield role, digest(src), selector, count, "rejected" if old else "passed", fragment or "NA"


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("repo", type=Path)
    cli.add_argument("--repeats", type=int, default=128)
    args = cli.parse_args()
    assert args.repeats >= 1
    writer = csv.writer(sys.stdout, delimiter="\t", lineterminator="\n")
    writer.writerow(["change", "audio_sha256", "test", "processes", "result", "expected_fragment"])
    with tempfile.TemporaryDirectory() as tmp:
        writer.writerows(test_changes(Path(tmp).resolve(), args.repo.resolve(), args.repeats))


if __name__ == "__main__":
    main()
