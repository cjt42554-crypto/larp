"""Stage the opt-in D3D12 allocator regression in a disposable source tree."""
import argparse
from pathlib import Path
import subprocess
import tarfile

HEAD = "bcfdd6225f319fea79d94911047900a781e06d39"
HERE = Path(__file__).resolve().parent
HEAPS = Path("crates/larp-gpu/src/heaps.rs")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path)
    parser.add_argument("checkout", type=Path)
    parser.add_argument("--patch", type=Path)
    args = parser.parse_args()
    args.checkout.mkdir()
    with subprocess.Popen(["git", "-C", str(args.repo), "archive", HEAD], stdout=subprocess.PIPE) as git:
        with tarfile.open(fileobj=git.stdout, mode="r|") as archive:
            archive.extractall(args.checkout, filter="data")
        assert git.wait() == 0
    if args.patch:
        subprocess.run(["git", "apply", "--unidiff-zero", str(args.patch.resolve())], cwd=args.checkout, check=True)
    original = (args.checkout / HEAPS).read_text()
    signature = "#[track_caller]\nfn take(device: "
    assert original.count(signature) == 1
    prefix, tail = original.split(signature, 1)
    body, end = tail.split("\n}\n", 1)
    hook = "    let made = unsafe { device.CreateHeap(&desc, &mut heap) };\n"
    assert body.count("Instant::now") == 2 and body.count(hook) == 1
    body = body.replace("Instant::now", "heap_now").replace(
        hook,
        "    #[cfg(not(test))]\n" + hook
        + "    #[cfg(test)]\n"
        + "    let made = epoch_fixture::create_heap(device, kind, &desc, &mut heap);\n",
    )
    clock = "#[cfg(test)]\nuse epoch_fixture::now as heap_now;\n\n"
    clock += "#[cfg(not(test))]\nfn heap_now() -> Instant { Instant::now() }\n\n"
    module = '\n#[cfg(test)]\n#[path = "epoch_fixture.rs"]\nmod epoch_fixture;\n'
    (args.checkout / HEAPS).write_text(prefix + signature + body + "\n}\n" + end + "\n" + clock + module)
    (args.checkout / HEAPS.with_name("epoch_fixture.rs")).write_bytes((HERE / "epoch_fixture.rs").read_bytes())


if __name__ == "__main__":
    main()
