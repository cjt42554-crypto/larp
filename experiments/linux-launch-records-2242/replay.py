#!/usr/bin/env python3
"""Verify fresh child records in the Linux launcher tests on PR 2242."""
from argparse import ArgumentParser
from pathlib import Path
import csv
import shutil
import subprocess

HERE = Path(__file__).resolve().parent
PIN = "616aa6e0f7ba21c7709d7ad220ba4884df6b913c"
OLD = "496e1de90d7caca862964ba46108ed923e35ced6"
TARGET = "linux/tests/options-ini.sh"
CASES = ("clean", "early_23", "silent_0", "partial_rate", "partial_argv", "after_record_25",
         "zero_budget_exit", "wrong_value")
EMPTY = '[[ -v LARP_FRAME_RATE && -z "$LARP_FRAME_RATE" ]]'
HIT = "INJECTED_ONCE"
RUNNER = HERE / "run-isolated-linux-tests.sh"


def replace(path, old, new):
    src = path.read_text()
    assert src.count(old) == 1, old
    path.write_text(src.replace(old, new))


def inject(tree, name):
    """Use inherited FD 9 to prove each intervention executes exactly once."""
    run = tree / "linux/run.sh"
    script = tree / TARGET
    record = f"printf '%s\\n' {HIT} >&9"
    if name == "clean":
        return
    if name == "zero_budget_exit":
        hook = 'OPTIONS_STREAM_BUDGET="$(larp_options_ini "$REPO_ROOT" stream_budget)"'
        replace(run, hook, hook + '\nif [[ "$OPTIONS_STREAM_BUDGET" == 0 ]]; then\n  ' + record + "\n  exit 23\nfi")
        return

    # Only the explicitly empty caller value marks this launch. The previous
    # file-only 25 FPS case should be allowed to write both records.
    hook = 'OPTIONS_FRAME_RATE="$(larp_options_ini "$REPO_ROOT" frame_rate)"'
    act = {"early_23": "exit 23", "silent_0": "exit 0", "wrong_value": "export LARP_FRAME_RATE=30"}
    action = act.get(name, "export TEST_EMPTY_CAP=1")
    prefix = record + "\n  " if name in act else ""
    replace(run, hook, "if " + EMPTY + "; then\n  " + prefix + action + "\nfi\n" + hook)
    if name in act:
        return
    if name.startswith("partial_"):
        field = ".frame_rate" if name == "partial_rate" else ""
        writer = next(line for line in script.read_text().splitlines()
                      if line.endswith('> "$LARP_ARGV_FILE' + field + '"') and line.startswith("printf"))
        replace(script, writer, 'if [[ -v TEST_EMPTY_CAP ]]; then\n  ' + record + "\nelse\n  " + writer + "\nfi")
    else:
        assert name == "after_record_25"
        marker = '"$STUBS/larp.exe" "$@"\nEOF'
        replace(script, marker, '"$STUBS/larp.exe" "$@"\nif [[ -v TEST_EMPTY_CAP ]]; then\n  ' +
                record + "\n  exit 25\nfi\nEOF")


def check(tree, name, version, work):
    cmd = ["bash", RUNNER, tree, "bash", "-c", "exec 9>&1\nbash linux/tests/options-ini.sh"]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=150)
    output = result.stdout + result.stderr
    (work / f"{version}-{name}.log").write_text(output)
    lines = output.splitlines()
    hits = lines.count(HIT)
    assert hits == int(name != "clean"), (version, name, hits)
    passed = sum(line.startswith("ok: ") for line in lines)
    failures = [line[6:] for line in lines if line.startswith("FAIL: ")]
    reject = name == "wrong_value" or (version == "fresh" and name != "clean")
    assert result.returncode == int(reject), (version, name, result.returncode, failures)
    assert bool(failures) == reject
    if not reject:
        assert passed == 42 and "All options.ini tests passed." in lines
    if name == "wrong_value":
        assert failures == ["an empty LARP_FRAME_RATE does not win over options.ini"]
    if version == "fresh" and name not in ("clean", "wrong_value"):
        assert "every launch succeeded and reached the stub" in failures
    return (version, name, hits, result.returncode, passed, len(failures), " | ".join(failures) or "-")


def main(repo, out):
    out.mkdir()
    head = out / "head"
    head.mkdir()
    with subprocess.Popen(["git", "-C", repo, "archive", PIN, "linux"], stdout=subprocess.PIPE) as proc:
        subprocess.run(["tar", "-xf", "-", "-C", head], stdin=proc.stdout, check=True)
        assert proc.wait() == 0
    fixed = out / "fresh"
    shutil.copytree(head, fixed)
    subprocess.run(["git", "-C", fixed, "apply", "--whitespace=error-all", HERE / "fresh-options.patch"], check=True)
    old = out / "old-launcher"
    shutil.copytree(head, old)
    (old / "linux/run.sh").write_bytes(subprocess.check_output(["git", "-C", repo, "show", OLD+":linux/run.sh"]))
    prior = subprocess.run(["bash", RUNNER, old, "bash", TARGET], text=True, capture_output=True, timeout=150)
    failed = [s for s in prior.stderr.splitlines() if s.startswith("FAIL: ")]
    assert prior.returncode == 1 and len(failed) == 7, failed
    (out / "old-failures.txt").write_text("\n".join(failed)+"\n")
    with (out / "matrix.tsv").open("w", newline="") as f:
        table = csv.writer(f, delimiter="\t", lineterminator="\n")
        table.writerow("version intervention hits status passing_checks failed_checks failures".split())
        for name in CASES:
            for version in ("head", "fresh"):
                tree = out / f"{version}-{name}"
                shutil.copytree(out / version, tree)
                inject(tree, name)
                result = check(tree, name, version, out)
                table.writerow(result)
                f.flush()
                print(*result[:6], flush=True)


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("repo", type=Path)
    cli.add_argument("out", type=Path)
    args = cli.parse_args()
    main(args.repo.resolve(), args.out.resolve())
