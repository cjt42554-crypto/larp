#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Build an isolated 2-D sampling fixture from a Larp git snapshot."""

import argparse
import subprocess
import tarfile
from pathlib import Path


def replace_once(source, old, new):
    assert source.count(old) == 1, old
    return source.replace(old, new)


def prepare(repo, destination, revision):
    destination.mkdir()
    with subprocess.Popen(['git', '-C', repo, 'archive', revision], stdout=subprocess.PIPE) as pack:
        with tarfile.open(fileobj=pack.stdout, mode='r|') as tree:
            tree.extractall(destination, filter='data')
        assert pack.wait() == 0
    tests = destination / 'crates/larp-shader/src/emit/buffer_tests.rs'
    src = replace_once(tests.read_text(), 'mod gpu {\n', 'mod gpu {\n    mod atlas_corners;\n')
    enum_line = '        Texture { width: u32, levels: u16 },\n'
    src = replace_once(src, enum_line, enum_line + '        Atlas { width: u32, height: u32, levels: u16 },\n')
    start = src.index('                    TestView::Texture { width, levels } => {')
    end = src.index('                    TestView::Store => {', start)
    fixture = src[start:end]
    fixture = replace_once(fixture, 'TestView::Texture { width, levels } => {', '''TestView::Texture { width, levels } | TestView::Atlas { width, levels, .. } => {
                        let height = match t.view { TestView::Atlas { height, .. } => height, _ => 1 };''')
    assert fixture.count('Height: 1,') == 2
    fixture = fixture.replace('Height: 1,', 'Height: height,')
    fixture = replace_once(fixture, 'let width = (width >> mip).max(1);',
                           'let width = (width >> mip).max(1);\n                            let height = (height >> mip).max(1);')
    fixture = replace_once(fixture, 'u64::from(pitch), D3D12_HEAP_TYPE_UPLOAD',
                           'u64::from(pitch) * u64::from(height), D3D12_HEAP_TYPE_UPLOAD')
    fixture = replace_once(fixture, '''                            for x in 0..width {
                                q.cast::<f32>().add(x as usize).write(x as f32);
                            }''', '''                            for y in 0..height {
                                for x in 0..width {
                                    let value = match t.view {
                                        TestView::Atlas { .. } => x + 256 * y + (u32::from(mip) << 18),
                                        _ => x,
                                    };
                                    let row = q.cast::<u8>().add((y * pitch) as usize);
                                    row.cast::<f32>().add(x as usize).write(value as f32);
                                }
                            }''')
    tests.write_text(src[:start] + fixture + src[end:])
    probe = tests.with_suffix('') / 'gpu/atlas_corners.rs'
    probe.parent.mkdir(parents=True, exist_ok=True)
    probe.write_bytes(Path(__file__).with_name('atlas_corners.rs').read_bytes())


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('repo', type=Path)
    cli.add_argument('destination', type=Path)
    cli.add_argument('--revision', default='7d241d313c2535e1538cb0ab6d183909b0262a72')
    args = cli.parse_args()
    prepare(args.repo, args.destination, args.revision)
