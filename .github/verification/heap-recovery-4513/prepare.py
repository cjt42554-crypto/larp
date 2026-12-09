"""Copy a pinned Larp revision and add the test-only CreateHeap fault hook."""

import argparse
from pathlib import Path
import shutil
import subprocess
import tarfile


BASE = "fa29b64edab86746ee7b1dbbb99984b42e517077"


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("repo", type=Path)
    p.add_argument("checkout", type=Path)
    p.add_argument("--revision", default=BASE)
    p.add_argument("--patch", type=Path)
    args = p.parse_args()
    checkout = args.checkout.resolve()
    checkout.mkdir(parents=True)
    with subprocess.Popen(
        ["git", "-C", str(args.repo.resolve()), "archive", args.revision],
        stdout=subprocess.PIPE,
    ) as archive:
        with tarfile.open(fileobj=archive.stdout, mode="r|") as source:
            source.extractall(checkout, filter="data")
        if archive.wait():
            raise RuntimeError("could not archive the requested revision")
    if args.patch:
        patch = str(args.patch.resolve())
        subprocess.run(["git", "apply", "--check", patch], cwd=checkout, check=True)
        subprocess.run(["git", "apply", patch], cwd=checkout, check=True)

    source = checkout / "crates/larp-gpu/src/heaps.rs"
    original = "    let made = unsafe { device.CreateHeap(&desc, &mut heap) };"
    instrumented = (
        "    #[cfg(not(test))]\n"
        f"{original}\n"
        "    #[cfg(test)]\n"
        "    let made = heap_recovery_fixture::create_heap(device, kind, &desc, &mut heap);"
    )
    text = source.read_text()
    assert text.count(original) == 1, "the CreateHeap site differs on this revision"
    source.write_text(text.replace(original, instrumented) + "\n#[cfg(test)]\n"
                      '#[path = "heap_recovery_fixture.rs"]\nmod heap_recovery_fixture;\n')
    shutil.copyfile(Path(__file__).with_name("heap_recovery_fixture.rs"),
                    source.with_name("heap_recovery_fixture.rs"))


if __name__ == "__main__":
    main()
