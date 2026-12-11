"""Stage the earlier healthy-fit benchmark against the exact PR head and test patch."""
import argparse
from pathlib import Path
import subprocess
import tarfile

HEAD = "bcfdd6225f319fea79d94911047900a781e06d39"
HERE = Path(__file__).resolve().parent
HEAPS = Path("crates/larp-gpu/src/heaps.rs")
BENCH = "heap_fit_cost.rs"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path)
    parser.add_argument("variant", choices=("base", "candidate"))
    args = parser.parse_args()
    source = HERE / f"src-{args.variant}"
    source.mkdir()
    with subprocess.Popen(["git", "-C", str(args.repo), "archive", HEAD], stdout=subprocess.PIPE) as git:
        with tarfile.open(fileobj=git.stdout, mode="r|") as archive:
            archive.extractall(source, filter="data")
        if git.wait():
            raise RuntimeError("could not archive the exact PR head")
    if args.variant == "candidate":
        patch = HERE.parent / "pool-epoch-test.patch"
        subprocess.run(["git", "apply", "--unidiff-zero", str(patch)], cwd=source, check=True)
    heaps = source / HEAPS
    original = heaps.read_text()
    marker = "    let made = unsafe { device.CreateHeap(&desc, &mut heap) };"
    assert original.count(marker) == 1
    instrumented = original.replace(marker, "    #[cfg(test)]\n    fit_bench::count_native_creation();\n" + marker)
    heaps.write_text(instrumented + f'\n#[cfg(test)]\n#[path = "{BENCH}"]\nmod fit_bench;\n')
    heaps.with_name(BENCH).write_bytes((HERE / BENCH).read_bytes())


if __name__ == "__main__":
    main()
