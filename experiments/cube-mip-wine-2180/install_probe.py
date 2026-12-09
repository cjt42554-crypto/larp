#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Install the test-only cube view extension into a scratch checkout."""

from pathlib import Path
import shutil
import sys


here = Path(__file__).resolve().parent
emit = Path(sys.argv[1]) / 'crates/larp-shader/src/emit'
path = emit / 'buffer_tests.rs'
text = path.read_text()
marker = 'mod gpu {'
assert text.count(marker) == 1
text = text.replace(marker, marker + '\n    mod cube_mip_followup;', 1)

marker = '    fn run(host: &Host, shader: &HostShader, cases: &[[u32; 4]], typed: Option<Typed>) -> Result<Vec<u32>, String> {'
assert text.count(marker) == 1
text = text.replace(marker, marker + '''
        run_with_cube(host, shader, cases, typed, None)
    }

    fn run_with_cube(host: &Host, shader: &HostShader, cases: &[[u32; 4]], typed: Option<Typed>,
                     cube: Option<cube_mip_followup::CubeView>) -> Result<Vec<u32>, String> {''', 1)
marker = '            strides.Unmap(0, None);\n            list.SetDescriptorHeaps(&[Some(heap.clone())]);'
assert text.count(marker) == 1
text = text.replace(marker, '''            strides.Unmap(0, None);
            let _cube = cube.map(|view| {
                let slot1 = D3D12_CPU_DESCRIPTOR_HANDLE { ptr: cpu.ptr + step };
                cube_mip_followup::bind_cube(device, &list, slot1, view)
            }).transpose()?;
            list.SetDescriptorHeaps(&[Some(heap.clone())]);''', 1)
marker = '                    1 if slot == super::super::SLOT_STRIDES => {'
assert text.count(marker) == 1
text = text.replace(marker, '''                    1 if slot == super::super::SLOT_STRIDES
                        || (_cube.is_some() && slot == super::super::SLOT_TABLES) => {''', 1)
path.write_text(text)
target = emit / 'buffer_tests/gpu/cube_mip_followup.rs'
target.parent.mkdir(parents=True, exist_ok=True)
shutil.copyfile(here / 'probe.rs', target)
