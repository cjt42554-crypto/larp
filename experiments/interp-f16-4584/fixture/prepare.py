"""Lock each production translation and add the same test-only emission helper."""

import argparse
from hashlib import sha256
from pathlib import Path
import subprocess


versions = {
    "base": "9135afc812c1e42a41f1f9ef49b0fd6ad336aa4a",
    "split": "2fbb0d2fadec7af7ac0da98e12ad03df0aed5f16",
    "overlap": "2e7f48ca57c457a10ea4cf59010ea36373713c67",
}
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("repo", type=Path)
parser.add_argument("target", type=Path)
args = parser.parse_args()
module = Path("crates/larp-shader/src/emit/lower.rs")
fixture = Path(__file__).with_name("raster_emit.rs").read_bytes()
declaration = b'\n#[cfg(test)]\n#[path = "raster_emit.rs"]\nmod raster_emit;\n'
for variant, sha in versions.items():
    checkout = args.target / variant
    checkout.mkdir(parents=True, exist_ok=True)
    cmd = ["git", "-C", str(args.repo)]
    archive = subprocess.check_output([*cmd, "archive", "--format", "tar", sha])
    subprocess.run(["tar", "-xf", "-", "-C", str(checkout)], input=archive, check=True)
    lower = checkout / module
    before = lower.read_bytes()
    assert before == subprocess.check_output([*cmd, "show", f"{sha}:{module.as_posix()}"])
    lower.write_bytes(before + declaration)
    lower.with_name("raster_emit.rs").write_bytes(fixture)
    print(variant, sha, sha256(before).hexdigest(), sep="\t")
