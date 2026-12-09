"""Replay the benchmark's eight normal-data lane patterns against both references."""

import argparse
from pathlib import Path
import sys


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("oracle_dir", type=Path)
    parser.add_argument("output_dir", type=Path)
    args = parser.parse_args()
    sys.path.insert(0, str(args.oracle_dir))
    from f16_oracle import f32_then_f16_bits, fma_bits

    args.output_dir.mkdir(parents=True, exist_ok=True)
    checks = 0
    for shape in ("dependent", "independent"):
        rows = []
        for lane in range(8):
            salt = lane | (lane << 16)
            a, b, c = 0x28002400 | salt, 0xBD003C00, 0xBC003C00 | salt
            accumulators = [c ^ (j * 0x00100010) for j in range(4)]
            for i in range(32):
                acc = i % 4 if shape == "independent" else 0
                parts = []
                for shift in (0, 16):
                    triple = tuple((value >> shift) & 0xFFFF for value in (a, b, accumulators[acc]))
                    assert all(0 < (x >> 10) & 0x1F < 0x1F for x in triple)
                    single = fma_bits(*triple)
                    assert 0 < (single >> 10) & 0x1F < 0x1F
                    assert f32_then_f16_bits(*triple) == single, (shape, lane, i, triple)
                    parts.append(single)
                    checks += 1
                accumulators[acc] = parts[0] | (parts[1] << 16)
            rows.append(" ".join(f"{x:08x}" for x in accumulators))
        (args.output_dir / f"{shape}.expected").write_text("\n".join(rows) + "\n")
    print(f"{checks} normal binary16 FMA steps checked against both references")


if __name__ == "__main__":
    main()
