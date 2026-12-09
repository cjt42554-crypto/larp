#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Compare all exact d2a832c containers with the tested structured candidate."""

import argparse
from hashlib import sha256
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('exact', type=Path)
    parser.add_argument('reference', type=Path)
    args = parser.parse_args()
    groups = (('emitted', 'emitted', 8), ('compile32', 'correctness', 117), ('compile64', 'compile64', 117))
    print('category\tcontainer\tbytes\texact_sha256\ttested_sha256')
    for exact_group, reference_group, count in groups:
        new = args.exact / exact_group
        old = args.reference / reference_group
        paths = sorted(p.relative_to(new) for p in new.rglob('*.dxil'))
        assert len(paths) == count and set(paths) == {p.relative_to(old) for p in old.rglob('*.dxil')}, exact_group
        for path in paths:
            actual = (new / path).read_bytes()
            expected = (old / path).read_bytes()
            assert actual == expected, (exact_group, path)
            print(exact_group, path.as_posix(), len(actual), sha256(actual).hexdigest(),
                  sha256(expected).hexdigest(), sep='\t')


if __name__ == '__main__':
    main()
