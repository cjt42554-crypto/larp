"""Replace the reciprocal split in a disposable PR export with one f32 reciprocal."""

from pathlib import Path
import sys

p = Path(sys.argv[1]) / "crates/larp-shader/src/emit/lower.rs"
s = p.read_text(encoding="utf-8")
start = s.index("    let hi_bits =", s.index("pub(crate) fn norm_quotient_consts("))
end = s.index("\n}", start)
assert "    (hi_bits, lo_f.to_bits())" in s[start:end]
p.write_text(s[:start] + "    ((inv as f32).to_bits(), 0u32)" + s[end:], encoding="utf-8")
