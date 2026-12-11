"""Install the storage ABI check in a scratch archive of either measured revision."""
import argparse
import csv
import hashlib
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("checkout", type=Path)
args = parser.parse_args()
here = Path(__file__).resolve().parent
path = args.checkout / "crates/larp-hle/src/modules/storage.rs"
test = (here / "provider-regression.rs").read_bytes()
with (here / "source-manifest.tsv").open() as stream:
    rows = list(csv.DictReader(stream, delimiter="\t"))
source = path.read_bytes()
if not any(hashlib.sha256(source).hexdigest() == r["storage_sha256"] and
           hashlib.sha256(test).hexdigest() == r["provider_test_sha256"] for r in rows):
    parser.error("The scratch storage module or the supplemental test differs from the measured source.")
path.write_bytes(source + test)
