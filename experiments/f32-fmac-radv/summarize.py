"""Check resident test inputs, native results and translated readback against exact arithmetic."""

import argparse
import csv
from pathlib import Path

from fp_oracle import cases, equal, model


def read_tsv(path):
    with path.open() as file:
        return list(csv.DictReader(file, delimiter="\t"))


def check_inputs(row, args):
    assert tuple(int(row[k], 16) for k in "abc") == args


def main():
    p = argparse.ArgumentParser()
    p.add_argument("hip", type=Path)
    p.add_argument("larp", type=Path, nargs="+")
    p.add_argument("--vulkan", type=Path)
    options = p.parse_args()
    tests = cases()
    results = read_tsv(options.hip)
    assert len(tests) == len(results) == 131
    for (label, args), row in zip(tests, results, strict=True):
        assert label == row["case"]
        check_inputs(row, args)
        for mode, fused, legacy in [("legacy", True, True), ("regular", True, False), ("separate", False, True)]:
            expected = model(*args, fused=fused, legacy=legacy)
            assert expected == int(row[f"{mode}_model"], 16)
            assert equal(expected, int(row[f"{mode}_gpu"], 16))
    print("Native HIP: 131/131 against each exact operation model")

    for path in options.larp:
        rows = read_tsv(path)
        assert len(rows) == len(tests) * 6
        groups = {}
        for row in rows:
            group = groups.setdefault((row["wave"], row["path"]), {})
            case = int(row["case"])
            assert case not in group
            _, args = tests[case]
            check_inputs(row, args)
            group[case] = int(row["readback"], 16)

        assert len(groups) == 6
        print(path.name)
        for (wave, path_name), observed in groups.items():
            assert len(observed) == len(tests)
            legacy = path_name != "normal"
            fused = path_name != "separate"
            selectors = {
                "finite": (i for i, (label, _) in enumerate(tests) if not label.startswith("zero-")),
                "zero": (i for i, (label, _) in enumerate(tests) if label.startswith("zero-")),
            }
            for group, indexes in selectors.items():
                outcomes = []
                for i in indexes:
                    args = tests[i][1]
                    specified = model(*args, fused=fused, legacy=legacy)
                    split = model(*args, fused=False, legacy=legacy)
                    outcomes.append((equal(specified, observed[i]), equal(split, observed[i])))
                specified, split = map(sum, zip(*outcomes, strict=True))
                print(f"  guest_wave={wave} {path_name:8s} {group:6s} "
                      f"expected={specified}/{len(outcomes)} split={split}/{len(outcomes)}")

    if options.vulkan:
        rows = read_tsv(options.vulkan)
        finite = [(name, args) for name, args in tests if not name.startswith("zero-")]
        assert len(rows) == len(finite) == 51
        print(options.vulkan.name)
        for path in ("glsl_fma", "fma_khr", "separate"):
            votes = []
            for (_, args), row in zip(finite, rows, strict=True):
                check_inputs(row, args)
                actual = int(row[path], 16)
                votes.append(tuple(
                    equal(model(*args, fused=fused, legacy=False), actual) for fused in (True, False)
                ))
            fused, split = map(sum, zip(*votes, strict=True))
            print(f"  {path:8s} fused={fused}/{len(votes)} split={split}/{len(votes)}")


if __name__ == "__main__":
    main()
