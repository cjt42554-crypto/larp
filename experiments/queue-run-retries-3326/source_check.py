"""Reconstruct the two incremental commits and all four test variants in temporary folders."""

from hashlib import sha256
from pathlib import Path
from subprocess import check_output, run
import sys
import tempfile

KIT = Path(__file__).resolve().parent
PARENT = "80f1aad68e17f09d46f2bdb71d6b377487f1c9d1"
SRC = Path("crates/larp-gpu/src/host/sendprep.rs")
STAGES = {
    "reference": ("three-run-retries-test",),
    "early": ("defer-prefix", "three-run-retries-test"),
    "filtered": ("read-filter-test", "three-run-retries-test"),
    "both": ("read-filter-test", "defer-prefix", "three-run-retries-test"),
}


def patched(start, series):
    with tempfile.TemporaryDirectory() as folder:
        dest = Path(folder) / SRC
        dest.parent.mkdir(parents=True)
        dest.write_bytes(start)
        for name in series:
            run(["git","apply","--whitespace=error-all",KIT / (name + ".patch")],
                check=True, cwd=folder)
        return dest.read_bytes()


def main(repo):
    base = check_output(["git", "-C", repo, "show", f"{PARENT}:{SRC}"])
    values = {name: patched(base, series) for name, series in STAGES.items()}
    assert patched(base, ["candidate-early"]) == values["early"]
    assert patched(values["early"], ["candidate-followup"]) == values["both"]
    assert patched(values["early"], ["read-filter-test"]) == values["both"]
    for label, blob in values.items():
        print(label, sha256(blob).hexdigest())
    for role, stage, series in (
        ("early", "early", ["defer-prefix"]),
        ("envelope", "filtered", ["adjacent-envelope"]),
        ("both", "both", ["adjacent-envelope","defer-prefix"]),
    ):
        production = patched(base, series)
        prefix = b"#[cfg(test)]\nmod tests"
        assert prefix in production
        assert production.split(prefix)[0] == values[stage].split(prefix)[0]
        assert f"{role} {sha256(production).hexdigest()}" in (KIT/"identities.txt").read_text().splitlines()
    for name in ("defer-prefix", "adjacent-envelope", "three-run-retries-test"):
        assert (KIT/(name+".patch")).read_bytes() == (KIT/"oracle"/(name+".patch")).read_bytes()


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Use a Python interpreter with assertions enabled")
    main(Path(sys.argv[1]).resolve())
