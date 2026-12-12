from pathlib import Path
import shutil
import sys


here = Path(__file__).resolve().parent
emit = Path(sys.argv[1]) / 'crates/larp-shader/src/emit'


def patch(path, edits, within=None):
    text = path.read_text()
    if within is not None:
        start = text.index(within[0])
        end = text.index(within[1], start)
        prefix, text, suffix = text[:start], text[start:end], text[end:]
    else:
        prefix, suffix = '', ''
    for old, new in edits:
        if text.count(old) != 1:
            raise ValueError(f'unexpected source anchor in {path}: {old}')
        text = text.replace(old, new)
    path.write_text(prefix + text + suffix)


shutil.copyfile(here / 'fdiv_cases.rs', emit / 'fdiv_readback_cases.rs')
assert sys.argv[2] in ('fdiv_fixture.rs', 'integer_fixture.rs')
shutil.copyfile(here / sys.argv[2], emit / 'bitcode/fdiv_fixture.rs')
shutil.copyfile(here / 'fdiv_gpu.rs', emit / 'fdiv_gpu.rs')
patch(emit / 'mod.rs', [('mod buffer_tests;', 'mod buffer_tests;\n#[cfg(test)]\nmod fdiv_readback_cases;')])
with (emit / 'bitcode/opt.rs').open('a') as file:
    file.write('\n#[cfg(test)]\n#[path = "fdiv_fixture.rs"]\nmod fdiv_fixture;\n')

patch(emit / 'buffer_tests.rs', [
    ('pub(super) mod gpu {', 'pub(super) mod gpu {\n    mod fdiv_gpu {\n        include!("fdiv_gpu.rs");\n    }'),
    ('run_and_read(host, shader, cases, typed, 1)', 'run_and_read(host, shader, cases, typed, 1, false)'),
    ('run_and_read(host, shader, &[case], None, words)', 'run_and_read(host, shader, &[case], None, words, false)'),
])

patch(emit / 'buffer_tests.rs', [
    (
        'typed: Option<Typed>, words: usize) -> Result<Vec<u32>, String> {\n        assert!((1..=1024).contains(&words));',
        'typed: Option<Typed>, words: usize, root_io: bool) -> Result<Vec<u32>, String> {\n'
        '        assert!((1..=1024).contains(&words));\n'
        '        if root_io {\n'
        '            assert!(typed.is_none() && shader.user_data.is_empty() && shader.root_cbvs.is_empty());\n'
        '            assert_eq!(shader.root_srvs, [0]);\n'
        '            assert_eq!(shader.root_uavs, [1]);\n'
        '            assert!(cases.len() <= (1 << 16) / size_of::<[u32; 4]>());\n'
        '        }',
    ),
    (
        '            strides.Unmap(0, None);\n            list.SetDescriptorHeaps',
        '            if root_io {\n'
        '                // SAFETY: the capacity check above bounds this copy to the mapped upload buffer.\n'
        '                std::ptr::copy_nonoverlapping(cases.as_ptr(), p.cast(), cases.len());\n'
        '            }\n'
        '            strides.Unmap(0, None);\n            list.SetDescriptorHeaps',
    ),
    (
        '                    1 if slot == super::super::SLOT_STRIDES => {',
        '                    1 if root_io => {} // t0 is selected for each case below.\n'
        '                    2 if root_io => list.SetComputeRootUnorderedAccessView(param, target.GetGPUVirtualAddress()),\n'
        '                    1 if slot == super::super::SLOT_STRIDES => {',
    ),
    (
        '                list.SetComputeRoot32BitConstants(0, ud.len() as u32, ud.as_ptr().cast(), 0);\n                list.Dispatch(1, 1, 1);',
        '                list.SetComputeRoot32BitConstants(0, ud.len() as u32, ud.as_ptr().cast(), 0);\n'
        '                if root_io {\n'
        '                    let offset = (i * size_of::<[u32; 4]>()) as u64;\n'
        '                    list.SetComputeRootShaderResourceView(1, strides.GetGPUVirtualAddress() + offset);\n'
        '                }\n'
        '                list.Dispatch(1, 1, 1);',
    ),
], within=('    fn run_and_read(', '    /// [`run`] on the hardware adapter'))
