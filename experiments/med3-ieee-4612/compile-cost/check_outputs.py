"""Check expected byte identity and validate unique production DXIL containers."""

import argparse
import csv
from hashlib import sha256
from pathlib import Path
import subprocess


def main():
    here = Path(__file__).resolve().parent
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--results", type=Path, default=here / "results")
    p.add_argument("--out", type=Path, default=here / "validated")
    p.add_argument("--dxv", default="dxv")
    args = p.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    with (args.results / "summary.tsv").open(newline="") as f:
        cases = list(csv.DictReader(f, delimiter="\t"))
    unique = {}
    identical = 0
    for row in cases:
        relative = f'{row["host_profile"]}-{row["float_mask"]}-{row["case"]}'
        left_path = args.results / relative / "baseline.dxil"
        right_path = args.results / relative / "fixed.dxil"
        left, right = left_path.read_bytes(), right_path.read_bytes()
        assert len(left) == int(row["baseline_bytes"]) and len(right) == int(row["fixed_bytes"])
        for data, path, key in ((left, left_path, "baseline"), (right, right_path, "fixed")):
            dig = sha256(data).hexdigest()
            assert dig == row[f"{key}_sha256"], path
            unique.setdefault(dig, path)
        same = left == right
        assert same == bool(int(row["byte_identical"]))
        expects_difference = row["case"].startswith(("med3-on", "med3-bound-on"))
        assert same == (not expects_difference)
        identical += same
    with (args.out / "verified.tsv").open("w") as f:
        out = csv.writer(f, delimiter="\t", lineterminator="\n")
        out.writerow(["sha256", "bytes", "variant_representative", "result"])
        for digest, path in sorted(unique.items()):
            validated = args.out / f"{digest}.dxil"
            subprocess.run([args.dxv, "-o", validated, path], check=True, capture_output=True)
            out.writerow([digest, path.stat().st_size, path.relative_to(args.results).as_posix(), "pass"])
    print(f"{identical} byte-identical pairs of {len(cases)}; {len(unique)} unique DXIL containers validated")


if __name__ == "__main__":
    main()
