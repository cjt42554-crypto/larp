#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Insert the portable numeric probe into a clean production source snapshot."""
from pathlib import Path
import sys


HERE = Path(__file__).resolve().parent
TARGET = "crates/larp-shader/src/emit/lower.rs"
BEGIN = """                let d = self.s.op(c, "getDimensions", Attr::ReadOnly, dims, 72, &[h, mip]);
                let step = self.s.m.f32((1.0f32 / 512.0).to_bits());
                for (k, slot) in cs.iter_mut().enumerate().take(spatial) {
                    let n = self.s.m.extract(c, d, k as u32);
                    let n = self.s.m.cast(c, Cast::UiToFp, n, f32t);
                    let by = self.s.m.bin(c, Bin::SDiv, step, n);
                    *slot = self.s.m.bin(c, Bin::Add, *slot, by);
                }"""
REPLACEMENT = """                let d = self.s.op(c, "getDimensions", Attr::ReadOnly, dims, 72, &[h, mip]);
                for (k, slot) in cs.iter_mut().enumerate().take(spatial) {
                    let n = self.s.m.extract(c, d, k as u32);
                    *slot = self.rounded_point_coordinate(*slot, n);
                }"""
ANCHOR = "    /// The high dword of a 32 × 32-bit product."
DESCRIPTION = """            // For the programs `by_hash::ROUNDED_POINT_SAMPLES` names, choose the n.8 cell
            // from the raw coordinate before passing that cell's center to the host sampler.
            // Getting between adjacent host boundaries avoids quantizing this coordinate twice.
            // The host still applies its sampler addressing mode, offset and named level.
            // The grid of the console's own part is not measured. Unnormalised coordinates,
            // implicit levels, cubes, gathers, linear mip filters and non-immediate samplers
            // retain the standard translation.
"""


def apply(text):
    assert text.count(BEGIN) == text.count(ANCHOR) == 1
    start = text.index("            // For the programs `by_hash::ROUNDED_POINT_SAMPLES`")
    end = text.index("            if op == 62", start)
    text = text[:start] + DESCRIPTION + text[end:]
    text = text.replace(BEGIN, REPLACEMENT).replace(ANCHOR, (HERE / "lower-helper.rs").read_text() + "\n" + ANCHOR)
    # f32t is now used within the coordinate helper only.
    dims_declaration = 'let (i32t, f32t) = (self.s.t.i32, self.s.t.f32);\n                let dims'
    assert text.count(dims_declaration) == 1
    return text.replace(dims_declaration, 'let i32t = self.s.t.i32;\n                let dims')


if __name__ == "__main__":
    dest = Path(sys.argv[1]) / TARGET
    dest.write_text(apply(dest.read_text()))
