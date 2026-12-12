#!/usr/bin/env python3
"""Install the #4633 test fixture in a scratch copy of a pinned revision."""

import argparse
from pathlib import Path


def replace_once(text, old, new):
    assert text.count(old) == 1, old
    return text.replace(old, new)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path)
    args = parser.parse_args()
    parent = args.checkout / "crates/larp-shader/src/emit"
    original = parent / "buffer_tests.rs"
    test = original.read_text()
    if 'include!("facial_reduce_probe.rs")' in test:
        parser.error("start with a clean scratch checkout")
    start = test.index("    fn run(host: &Host, shader: &HostShader,")
    end = test.index("\n    }\n", start) + len("\n    }\n")
    readback = test[start:end]
    readback = replace_once(readback, "fn run(host:", "fn run_reduce(host:")
    readback = replace_once(readback, "super::super::SLOT_STRIDES", "crate::emit::SLOT_STRIDES")
    readback = replace_once(readback, "4 * n.max(1)", "256 * n.max(1)")
    readback = replace_once(readback, "4 * i as u64, &target, 0, 4", "256 * i as u64, &target, 0, 256")
    readback = replace_once(readback, "p.cast::<u32>(), cases.len()", "p.cast::<u32>(), cases.len() * WIDTH")
    readback = replace_once(readback,
        "            let zeros = buffer",
        """            let clear = buffer(device, 256, D3D12_HEAP_TYPE_UPLOAD, D3D12_RESOURCE_STATE_GENERIC_READ);
            let mut clear_data = std::ptr::null_mut();
            clear.Map(0, None, Some(&mut clear_data)).map_err(|e| e.to_string())?;
            std::slice::from_raw_parts_mut(clear_data.cast::<u32>(), WIDTH).fill(SENTINEL);
            clear.Unmap(0, None);
            let zeros = buffer""",
    )
    readback = replace_once(readback,
        "                list.Dispatch(1, 1, 1);",
        """                list.ResourceBarrier(&[transition(
                    &target,
                    D3D12_RESOURCE_STATE_UNORDERED_ACCESS,
                    D3D12_RESOURCE_STATE_COPY_DEST,
                )]);
                list.CopyBufferRegion(&target, 0, &clear, 0, 256);
                list.ResourceBarrier(&[transition(
                    &target,
                    D3D12_RESOURCE_STATE_COPY_DEST,
                    D3D12_RESOURCE_STATE_UNORDERED_ACCESS,
                )]);
                list.Dispatch(1, 1, 1);""",
    )
    fixture = Path(__file__).with_name("facial_reduce_probe.rs").read_text()
    (parent / "facial_reduce_probe.rs").write_text(fixture + "\n" + readback)
    original.write_text(replace_once(test, "mod gpu {\n", "mod gpu {\n    mod facial_reduce_probe { include!(\"facial_reduce_probe.rs\"); }\n"))


if __name__ == "__main__":
    main()
