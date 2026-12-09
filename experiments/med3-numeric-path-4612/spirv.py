#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Validate the actual driver input and count its structured branches."""

import argparse
from hashlib import sha256
from pathlib import Path
import os
from subprocess import check_output, run


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('results', type=Path, help='scratch directory containing the captured run subdirectories')
    parser.add_argument('upstream', type=Path, help='base timing containers by adapter')
    parser.add_argument('optimized', type=Path, help='optimized timing containers by adapter')
    args = parser.parse_args()
    validator = os.environ.get('MED3_SPIRV_VAL', 'spirv-val')
    disassemble = os.environ.get('MED3_SPIRV_DIS', 'spirv-dis')
    print('run\tshape\tside\tdxil_sha256\tspirv_sha256\tconditional_branches\tselection_merges')
    for directory in sorted(args.results.iterdir()):
        adapter = directory.name.rsplit('-', 1)[0]
        spv = {digest(dxil): dxil.with_suffix('.spv') for dxil in (directory / 'dump').glob('*.dxil')}
        for role, root in [('upstream', args.upstream), ('structured', args.optimized)]:
            for shape in ('dependent', 'throughput'):
                bytecode = digest(root / adapter / f'{shape}-on.dxil')
                binary = spv[bytecode]
                run([validator, '--target-env', 'vulkan1.3', binary], check=True)
                text = check_output([disassemble, binary], text=True)
                expected = 0 if role == 'upstream' else 32
                branches, selections = text.count('OpBranchConditional'), text.count('OpSelectionMerge')
                assert (branches, selections) == (expected, expected), (directory.name, role, shape)
                print(directory.name, shape, role, bytecode, digest(binary), branches, selections, sep='\t')


if __name__ == '__main__':
    main()
