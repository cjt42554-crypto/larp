"""Compare all synthetic shader containers without publishing shader bytes."""
from pathlib import Path
from hashlib import sha256
import csv
import sys

before, after = map(Path, sys.argv[1:])
names = ("ss", "su", "us", "uu", "s-raw", "raw-s", "u-raw", "raw-u",
         "raw", "negative", "positive", "s-negative")
items = {f"{profile}-{name}-{bits}.dxil" for profile in ("amd", "nvidia")
         for name in names for bits in (0, 2, 7)}
for folder in (before, after):
    if {path.name for path in folder.glob("*.dxil")} != items:
        raise ValueError("expected exactly 72 synthetic DXIL files in each directory")

out = csv.writer(sys.stdout, delimiter="\t", lineterminator="\n")
out.writerow(["profile", "program", "float_bits", "stock_bytes", "fix_bytes",
              "changed", "stock_sha256", "fix_sha256"])
for item in sorted(items):
    host, label = Path(item).stem.split("-", 1)
    program, bits = label.rsplit("-", 1)
    old, new = (before / item).read_bytes(), (after / item).read_bytes()
    if old[:4] != b"DXBC" or new[:4] != b"DXBC":
        raise ValueError("missing DXBC container header")
    out.writerow([host, program, bits, len(old), len(new), int(old != new),
                  sha256(old).hexdigest(), sha256(new).hexdigest()])
