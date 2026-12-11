"""Check that the in-tree state and range test detects three broken decisions."""
from pathlib import Path
import subprocess
import sys

HEAPS = Path("crates/larp-gpu/src/heaps.rs")
TEST = "tests::a_freed_range_bypasses_growth_during_cooldown_and_retry"

workspace = Path(sys.argv[1])
rustc = sys.argv[2]
source = (workspace / "src" / HEAPS).read_text()
definitions = """
use std::{collections::BTreeMap, time::{Duration, Instant}};
type ID3D12Heap = u8;
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
struct HRESULT(i32);
mod object {
    pub const E_OUTOFMEMORY: i32 = 0x8007000e_u32 as i32;
    pub const E_INVALIDARG: i32 = 0x80070057_u32 as i32;
}
const HEAP: u64 = 128 << 20;
const MOST: u64 = 32 << 20;
const STEP: u64 = 64 << 10;
"""
piece_len = source[source.index("fn piece_len"):source.index("/// What a buffer is placed on")]
allocator = source[source.index("struct Heap<"):source.index("static POOLS:")]
tests = source[source.index("#[cfg(test)]\nmod tests {") :]
full = definitions + piece_len + allocator + tests
mutations = {
    "stale-oom": (
        "Self::Retrying(epoch) if epoch == attempt => None,\n            _ => return None,",
        "Self::Retrying(epoch) if epoch == attempt => None,\n            Self::Cooling(..) => None,\n            _ => return None,",
        "this creation state should not need the clock",
    ),
    "stale-success": (
        "if matches!(*self, Self::Retrying(epoch) if epoch == attempt) {",
        "if matches!(*self, Self::Retrying(_)) {",
        "assertion failed: !pool.creation.succeeded(old_success)",
    ),
    "growth-before-fit": (
        "let fullest = self",
        "let permit = self.creation.begin(now)?;\n        let fullest = self",
        "this creation state should not need the clock",
    ),
    "misses-deadline": (
        "if now() >= until",
        "if now() > until",
        "expected to begin a heap creation",
    ),
}

for name in ("unmodified", *mutations):
    variant = full
    if name != "unmodified":
        old, new, expected = mutations[name]
        assert variant.count(old) == 1
        variant = variant.replace(old, new)
        if name == "growth-before-fit":
            variant = variant.replace("self.creation.begin(now).map(HeapRequest::Grow)", "Some(HeapRequest::Grow(permit))")
    path = workspace / ("mutant-" + name + ".rs")
    path.write_text(variant)
    exe = path.with_suffix("")
    subprocess.run([rustc, "--edition=2024", "--crate-name", "heap_test", "--test", str(path), "-o", str(exe)],check=True)
    result = subprocess.run([exe, "--exact", TEST, "--nocapture"], capture_output=True, text=True)
    report = result.stdout + result.stderr
    (workspace / (name + "-mutation.log")).write_text(report)
    if name == "unmodified":
        assert result.returncode == 0 and "1 passed" in report, report
        print(f"{name}\tpassed")
    else:
        assert result.returncode == 101 and expected in report, report
        print(f"{name}\tfailed as expected\t{expected}")
