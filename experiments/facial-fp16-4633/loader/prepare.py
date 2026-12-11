#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Prepare the official loader and real replacement DXIL from the two reviewed revisions."""

import argparse
import hashlib
import shutil
import subprocess
import tarfile
from pathlib import Path

FACE_HEAD = 'ddf82b36f84396e828125c4bc4c49011db2ec363'
WATER_HEAD = 'ed197a60a82fd66a9fe5124c0994af21573d09c1'
FORMULA = '0aa7934094794dbf'
WATER = ('6871d6e4b3ac9a10', '926c46bab3b86bd6')
HERE = Path(__file__).resolve().parent


def prepare_source(repo, source):
    source.mkdir()
    with subprocess.Popen(['git', '-C', repo, 'archive', FACE_HEAD], stdout=subprocess.PIPE) as proc:
        with tarfile.open(fileobj=proc.stdout, mode='r|') as tree:
            tree.extractall(source, filter='data')
        assert proc.wait() == 0
    loader = source / 'crates/larp-gpu/src/shader_replace.rs'
    with loader.open('a') as f:
        f.write('\n#[cfg(test)]\nmod loader_probe;\n')
    probe = loader.with_suffix('') / 'loader_probe.rs'
    probe.parent.mkdir(exist_ok=True)
    shutil.copyfile(HERE / 'loader_probe.rs', probe)


def compile_shader(dxc, dxv, src, dest, size=None):
    options = ['-nologo', '-T', 'cs_6_6', '-E', 'main', '-HV', '2021', '-O3', '-Qstrip_reflect', '-Qstrip_debug']
    if size is not None:
        options.append(f'-DLARP_VIEW_HEAP_SIZE={size}u')
    subprocess.run([dxc, *options, src, '-Fo', dest], check=True)
    subprocess.run([dxv, dest], check=True, stdout=subprocess.DEVNULL)


def make_packages(repo, source, dest, dxc, dxv):
    replacement = source / 'shaders/replace'
    dest.mkdir()
    seed = dest / 'ordinary.hlsl'
    seed.write_text('[numthreads(1,1,1)] void main() {}\n')
    compile_shader(dxc, dxv, seed, dest / 'ordinary.dxil')
    full = dest / 'full'
    for path, size in [(full, 1_000_000), (full / 'heap-2097152', 2_097_152)]:
        path.mkdir()
        for key in (FORMULA, *WATER):
            src = replacement / f'{key}.compute.hlsl'
            output = path / f'{key}.compute.dxil'
            compile_shader(dxc, dxv, src, output, size)
            print(size, key, len(output.read_bytes()), hashlib.sha256(output.read_bytes()).hexdigest())
    for mode in ('no-sidecars', '349-sidecar'):
        shutil.copytree(full, dest / mode)
    for key in WATER:
        name = f'{key}.compute.interface'
        shutil.copyfile(replacement / name, full / name)
    name = f'{WATER[1]}.compute.interface'
    other = subprocess.check_output(['git', '-C', repo, 'show', f'{WATER_HEAD}:shaders/replace/{name}'])
    (dest / '349-sidecar' / name).write_bytes(other)
    def declarations(data):
        return [line.strip() for line in data.splitlines() if line.strip() and not line.lstrip().startswith(b'#')]
    assert declarations(other) == declarations((full / name).read_bytes())


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('repo', type=Path)
    cli.add_argument('source', type=Path)
    cli.add_argument('packages', type=Path)
    cli.add_argument('--dxc', default='dxc')
    cli.add_argument('--dxv', default='dxv')
    args = cli.parse_args()
    prepare_source(args.repo.resolve(), args.source)
    make_packages(args.repo.resolve(), args.source, args.packages, args.dxc, args.dxv)
