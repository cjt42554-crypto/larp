"""Export one exact Larp revision with the timing test in a scratch directory."""

import argparse
from pathlib import Path
import shutil
import subprocess
import tarfile


REVISIONS = {
    "baseline": "1243a7b09f00129114726d15fea8db49b944b666",
    "patch": "e250b7da131b9e05656eef812ea573b579d859ef",
    "latest-baseline": "c63f5980c2b0a03781ec5b8a0fb6079ca1138ec4",
    "latest-patch": "a557e21a4f34e14f40a1d75dbaa6e3c96ad8c4b9",
}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("repo", type=Path)
    parser.add_argument("revision", choices=REVISIONS)
    parser.add_argument("new_source_dir", type=Path)
    args = parser.parse_args()
    root = args.new_source_dir.resolve()
    root.mkdir()
    revision = REVISIONS[args.revision]
    with subprocess.Popen(
        ["git", "-C", str(args.repo.resolve()), "archive", revision],
        stdout=subprocess.PIPE,
    ) as archive:
        with tarfile.open(fileobj=archive.stdout, mode="r|") as stream:
            stream.extractall(root, filter="data")
        if archive.wait():
            raise RuntimeError(f"git archive failed for {revision}")
    test = root / "crates/larp-shader/src/emit/buffer_tests.rs"
    module = test.parent / "buffer_tests/gpu/wave64_timing.rs"
    module.parent.mkdir(parents=True)
    shutil.copyfile(Path(__file__).with_name(module.name), module)
    contents = test.read_text()
    point = "mod gpu {"
    assert contents.count(point) == 1
    test.write_text(contents.replace(point, f"{point}\n    mod wave64_timing;", 1))
    print(revision)


if __name__ == "__main__":
    main()
