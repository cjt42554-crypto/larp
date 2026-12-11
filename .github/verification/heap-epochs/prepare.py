"""Stage the opt-in D3D12 allocator regression in a disposable source tree."""
import argparse
from hashlib import sha256
from pathlib import Path
import subprocess
import tarfile

HEAD = "6e6357b710cc3edd4afe0978d84558ff99fe45e1"
HEAPS_SHA = "dac64df89540569d5d87f8ea9f61ff838fad0f1b9dd0f81136a67eceffaff98e"
HERE = Path(__file__).resolve().parent
HEAPS = Path("crates/larp-gpu/src/heaps.rs")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path)
    parser.add_argument("checkout", type=Path)
    args = parser.parse_args()
    actual = subprocess.check_output(["git", "-C", str(args.repo), "rev-parse", "HEAD"], text=True).strip()
    assert actual == HEAD, actual
    args.checkout.mkdir()
    command = ["git", "-C", str(args.repo), "-c", "core.autocrlf=false", "archive", HEAD]
    with subprocess.Popen(command, stdout=subprocess.PIPE) as git:
        with tarfile.open(fileobj=git.stdout, mode="r|") as archive:
            archive.extractall(args.checkout, filter="data")
        if git.wait():
            raise RuntimeError("could not archive the pinned source")
    raw = (args.checkout / HEAPS).read_bytes()
    assert sha256(raw).hexdigest() == HEAPS_SHA
    assert b"\r" not in raw, "archive unexpectedly converted to CRLF"
    original = raw.decode("utf-8")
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
