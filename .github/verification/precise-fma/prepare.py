"""Install only the WARP readback fixture in the disposable checkout."""

from pathlib import Path
import shutil
import sys

from fp_oracle import cases


source, scratch = (Path(arg).resolve() for arg in sys.argv[1:])
emit = source / "crates/larp-shader/src/emit"
test_source = emit / "buffer_tests.rs"
anchor = "mod gpu {"
text = test_source.read_text(encoding="utf-8")
assert text.count(anchor) == 1 and "mod warp_fma;" not in text
test_source.write_text(text.replace(anchor, anchor + "\n    mod warp_fma;"), encoding="utf-8")

test_module = emit / "buffer_tests/gpu/warp_fma.rs"
test_module.parent.mkdir(parents=True, exist_ok=True)
shutil.copyfile(Path(__file__).with_name("warp_fma.rs"), test_module)

with (scratch / "inputs.tsv").open("w", encoding="ascii") as sample:
    for _, (a, b, c) in cases():
        print(f"{a:08x}\t{b:08x}\t{c:08x}", file=sample)
