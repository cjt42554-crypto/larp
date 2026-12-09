"""Stage the readback probe in an isolated export of the checked Larp revision."""

import argparse
from pathlib import Path
import shutil
import subprocess
import tarfile


REVISION = "1243a7b09f00129114726d15fea8db49b944b666"


def main():
    args = argparse.ArgumentParser()
    args.add_argument("larp_repo", type=Path)
    args.add_argument("new_directory", type=Path)
    opts = args.parse_args()
    root = opts.new_directory.resolve()
    root.mkdir()
    with subprocess.Popen(
        ["git", "-C", str(opts.larp_repo.resolve()), "archive", REVISION],
        stdout=subprocess.PIPE,
    ) as archive:
        with tarfile.open(fileobj=archive.stdout, mode="r|") as stream:
            stream.extractall(root, filter="data")
        if archive.wait():
            raise RuntimeError(f"git archive failed for {REVISION}")

    tests = root / "crates/larp-shader/src/emit/buffer_tests.rs"
    module = tests.parent / "buffer_tests/gpu/larp_probe.rs"
    module.parent.mkdir(parents=True)
    shutil.copyfile(Path(__file__).with_name("larp_probe.rs"), module)
    text = tests.read_text()
    anchor = "mod gpu {"
    assert text.count(anchor) == 1
    tests.write_text(text.replace(anchor, f"{anchor}\n    mod larp_probe;", 1))


if __name__ == "__main__":
    main()
