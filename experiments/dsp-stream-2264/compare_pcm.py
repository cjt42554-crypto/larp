"""Compare paired streams of explicitly little-endian float32 samples."""
import argparse
import hashlib
import math
from pathlib import Path
import struct

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('baseline', type=Path)
parser.add_argument('candidate', type=Path)
args = parser.parse_args()
print('partitions\tsamples\tdifferent_words\tmaximum_abs_delta\trms_delta\tbaseline_sha256\tcandidate_sha256')
for count in (1, 13, 64):
    name = f'{count}.f32le'
    baseline = (args.baseline / name).read_bytes()
    candidate = (args.candidate / name).read_bytes()
    samples = (12 + count + 2) * 1024
    assert len(baseline) == len(candidate) == samples * 4
    changed = 0
    peak = 0.0
    squares = []
    for (a,), (b,) in zip(struct.iter_unpack('<I', baseline), struct.iter_unpack('<I', candidate), strict=True):
        changed += a != b
        x, y = struct.unpack('<ff', struct.pack('<II', a, b))
        assert math.isfinite(x) and math.isfinite(y)
        delta = abs(x - y)
        peak = max(peak, delta)
        squares.append(delta * delta)
    rms = math.sqrt(math.fsum(squares) / samples)
    print(count, samples, changed, f'{peak:.9e}', f'{rms:.9e}', hashlib.sha256(baseline).hexdigest(), hashlib.sha256(candidate).hexdigest(), sep='\t')
