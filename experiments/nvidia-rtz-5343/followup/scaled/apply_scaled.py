#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Use a scaled, bounded unsigned conversion for the subnormal part of the bit-based RTZ path."""

from pathlib import Path
import argparse

LOWER = Path('crates/larp-shader/src/emit/lower.rs')


def apply(source):
    old_start = '        // Denormal halves: the mantissa shifted into units of 2^-24.\n'
    old_middle = '        let den = if rtz {\n            q\n        } else {\n'
    threshold = '        let min_normal = k(self, 0x3880_0000);\n'
    assert source.count(old_start) == source.count(old_middle) == 1
    begin = source.index(old_start)
    middle = source.index(old_middle, begin)
    end = source.index(threshold, middle)
    nearest_setup = source[begin + len(old_start):middle]
    nearest_body = source[middle + len(old_middle):end]
    new = '''        let den = if rtz {
            // Each subnormal half mantissa counts units of 2^-24. Scale by an
            // exact power of two, then truncate. Bound the input first: even
            // lanes handled by the normal/NaN select get a valid fptoui.
            let min_normal = k(self, 0x3880_0000);
            let capped = self.s.op(c, "binary.i32", Attr::ReadNone, self.s.t.i32, 40, &[a, min_normal]);
            let magnitude = self.as_float(capped);
            let scale = self.s.m.f32(0x4B80_0000); // 2^24
            let units = self.s.m.bin(c, Bin::Mul, magnitude, scale);
            self.s.m.cast(c, Cast::FpToUi, units, self.s.t.i32)
        } else {
'''
    new += ''.join('    ' + line for line in nearest_setup.splitlines(keepends=True)) + nearest_body
    return source[:begin] + new + source[end:]


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('snapshot', type=Path)
    path = cli.parse_args().snapshot / LOWER
    path.write_text(apply(path.read_text()))
