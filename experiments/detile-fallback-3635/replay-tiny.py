#!/usr/bin/env python3
import argparse
from pathlib import Path
import re
import shutil
import subprocess
import tempfile


DELIVERY = Path(__file__).resolve().parent
COMMIT = "623fb733f559d062fee7aa4575b004fd2f773b86"
CRATE = Path("crates/larp-formats")


def replace_once(source, before, after):
    if source.count(before) != 1:
        raise ValueError(f"expected one injection site for {before!r}")
    return source.replace(before, after)


def instrument(source):
    row_closure = "        let tile_row = |src: &[u8], dst: &mut [u8], dst_at: usize, z: u32, by: usize| {"
    source = replace_once(
        source,
        row_closure,
        f"""        let probe = spawn_probe::current();
{row_closure}
            let unit = z as usize * tile_rows + by;
            if let Some(probe) = &probe {{
                probe.before(unit);
            }}""",
    )
    source = replace_once(
        source,
        "        };\n\n        // A large detile",
        """            if let Some(probe) = &probe {
                probe.after(unit);
            }
        };

        // A large detile""",
    )
    source = replace_once(
        source,
        "std::thread::available_parallelism()\n                .map_or(1, |n| n.get())",
        "spawn_probe::available_threads(probe.as_deref())",
    )
    source = replace_once(
        source,
        "std::thread::Builder::new().spawn_scoped(scope, run).is_err()",
        "spawn_probe::try_spawn(probe.as_deref(), scope, run).is_err()",
    )
    return source + '\n#[cfg(test)]\n#[path = "spawn-probe.rs"]\nmod spawn_probe;\n'


def check_result(binary, filters, passed, failed, ignored=0):
    run = subprocess.run(
        [binary, *filters, "--test-threads=1"],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    print(run.stdout, end="", flush=True)
    expected = f"{passed} passed; {failed} failed; {ignored} ignored"
    if run.returncode != (101 if failed else 0) or not re.search(
        rf"^test result: (?:ok|FAILED)\. {re.escape(expected)};", run.stdout, re.M
    ):
        raise RuntimeError(f"expected {expected} from {filters!r}")


def pressure(rustc, work, patched):
    probe = work / "spawn-pressure.rs"
    binary = work / "spawn-pressure"
    shutil.copyfile(DELIVERY / probe.name, probe)
    subprocess.run([rustc, "--edition", "2024", "-O", probe, "-o", binary], check=True)
    for constrained in (False, True):
        args = [binary]
        if constrained:
            # Affect this synthetic process only. The limit is not inherited by the shell.
            args = ["prlimit", "--nproc=1:1", "--", binary, "constrained"]
        run = subprocess.run(args, capture_output=True, text=True, timeout=60)
        if constrained and "thread probe rejected by Linux:" not in run.stdout:
            raise RuntimeError("Need an unprivileged Linux process with a working RLIMIT_NPROC limit")
        if constrained and not patched:
            if not (run.returncode == 101 and "failed to spawn thread" in run.stderr):
                raise RuntimeError(run.stdout + run.stderr)
            status = "spawn panicked as expected"
        else:
            if run.returncode != 0 or "detile passed for 2048x2048 RGBA8" not in run.stdout:
                raise RuntimeError(run.stdout + run.stderr)
            status = "all pixels matched"
        print(f"patched={patched} constrained={constrained} exit={run.returncode} {status}", flush=True)


def replay(repo, rustc, work, with_pressure):
    tree = work / "main"
    tree.mkdir()
    with subprocess.Popen(
        ["git", "-C", repo, "archive", COMMIT, CRATE], stdout=subprocess.PIPE
    ) as archive:
        subprocess.run(["tar", "-x", "-C", tree], stdin=archive.stdout, check=True)
        archive.stdout.close()
        if archive.wait():
            raise RuntimeError("git archive failed")

    if with_pressure:
        pressure(rustc, work, False)
    patch = DELIVERY / "detile-spawn-fallback-tiny.patch"
    apply = ["git", "-C", tree, "apply", "--whitespace=error"]
    subprocess.run([*apply, "--check", patch], check=True)
    subprocess.run([*apply, patch], check=True)
    if with_pressure:
        pressure(rustc, work, True)
    binary = work / "tests"
    compile_test = [rustc, "--edition", "2024", "-C", "opt-level=1", "-C", "debuginfo=0", "--test"]

    print("Native formats suite", flush=True)
    subprocess.run([*compile_test, tree / CRATE / "src/lib.rs", "-o", binary], check=True)
    check_result(binary, [], passed=88, failed=0, ignored=6)

    print("Synthetic texture edge matrix", flush=True)
    matrix = work / "band-edges.rs"
    shutil.copyfile(DELIVERY / matrix.name, matrix)
    subprocess.run([*compile_test, matrix, "-o", binary], check=True)
    check_result(binary, ["--skip", "texture::tests::"], passed=4, failed=0)

    print("First, second and third spawn failures", flush=True)
    probed = work / "texture.rs"
    shutil.copyfile(DELIVERY / "spawn-probe.rs", work / "spawn-probe.rs")
    instrumented = instrument((tree / CRATE / "src/texture.rs").read_text())
    probed.write_text(instrumented)
    subprocess.run([*compile_test, probed, "-o", binary], check=True)
    check_result(binary, ["spawn_probe::"], passed=3, failed=0)

    print("Mutation: restart completed work after a later spawn failure", flush=True)
    probed.write_text(
        replace_once(
            instrumented,
            "        for u in copied_units..units {",
            """        let copied_units = if copied_units < units { 0 } else { units };
        for u in copied_units..units {""",
        )
    )
    subprocess.run([*compile_test, probed, "-o", binary], check=True)
    check_result(binary, ["spawn_probe::"], passed=1, failed=2)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--rustc", default="rustc")
    parser.add_argument("--pressure", action="store_true",
                        help="also test an unprivileged Linux child process with prlimit")
    args = parser.parse_args()
    rustc = args.rustc
    print(subprocess.check_output([rustc, "--version"], text=True).strip())
    with tempfile.TemporaryDirectory(prefix="tiny-replay.", dir=None) as work:
        replay(args.repo.resolve(strict=True), rustc, Path(work), args.pressure)


if __name__ == "__main__":
    main()
