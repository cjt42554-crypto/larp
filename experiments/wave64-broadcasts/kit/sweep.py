#!/usr/bin/env python3
"""Compare a terminal exchange with individual publications on short dependencies."""

import workloads as bench
from pathlib import Path
import sys, json


def prepare(root):
    root.mkdir()
    kinds = ("opaque", "memory", "mixed")
    depths = (2, 3, 4, 6, 8, 10, 12, 16)
    text = Path(__file__).with_name("clock.rs").read_text()
    for name, ty, a, b in [
        ("DEPTHS", "u32", bench.LENGTHS, depths),
        ("PROGRAMS", "&str", bench.KINDS, kinds),
    ]:

        def line(x):
            return f"const {name}: [{ty}; {len(x)}] = {json.dumps(x)};"

        assert text.count(line(a)) == 1
        text = text.replace(line(a), line(b))
    bench.KINDS = kinds
    bench.LENGTHS = depths
    bench.write(root / "guest")
    (root / "sweep.rs").write_text(text)


if __name__ == "__main__":
    prepare(Path(sys.argv[1]))
