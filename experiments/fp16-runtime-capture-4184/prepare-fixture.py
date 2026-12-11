"""Install only authored fixture hashes and typed observations in a scratch copy."""
from pathlib import Path
import re
import sys

study = Path(__file__).resolve().parent
checkout = Path(sys.argv[1]).resolve()
source = checkout / "crates/larp-gpu/src"
manifest = Path(sys.argv[2])
ids = [line.split()[1] for line in manifest.read_text().splitlines()]
assert len(ids) == 4
assert all(re.fullmatch(r"[0-9a-f]{16}", digest) for digest in ids)

shader = checkout / "crates/larp-shader/src/emit/fp16_wave_probe.rs"
s = shader.read_text()
s, changes = re.subn(
    r"pub const PROGRAMS: \[u64; 4\] = \[.*?\];",
    "pub const PROGRAMS: [u64; 4] = [" + ", ".join("0x" + digest for digest in ids) + "];",
    s, flags=re.S,
)
assert changes == 1
shader.write_text(s + """
impl Layout {
    pub fn witness_wave32_first_lane_hit(&self) -> usize {
        HEADER_BYTES / 4 + self.widths.offsets().find(|(width, _)| *width == 32).unwrap().1 as usize + 1
    }
}
""")

def append(name, body):
    path = source / name
    current = path.read_text()
    assert body not in current
    path.write_text(current + body)

(source / "fp16_runtime_fixture.rs").write_bytes((study / "runtime-fixture.rs").read_bytes())
append("host.rs", """
#[cfg(all(test, feature = "diagnostics"))]
#[path = "fp16_runtime_fixture.rs"]
mod fp16_runtime_fixture;
""")
append("pipeline.rs", """
#[cfg(test)]
pub(crate) fn fp16_fixture_create(bytes: &[u8]) -> This {
    let desc = ComputeHead {
        root: std::ptr::null(),
        stage: Bytecode { code: bytes.as_ptr(), size: bytes.len() },
    };
    let mut out = std::ptr::null();
    assert_eq!(create_compute(std::ptr::null(), &desc, &PIPELINE_IIDS[0], &mut out), 0);
    assert!(!out.is_null());
    out
}

#[cfg(test)]
pub(crate) fn fp16_fixture_release(pipeline: This) {
    release(pipeline);
}
""")
append("list.rs", """
#[cfg(test)]
pub(crate) fn fp16_fixture_detached(host: crate::host::HostList, state: crate::draw::State) -> Detached {
    Detached { host, _uploads: Vec::new(), _state: Some(state) }
}
""")
path = source / "fp16_wave_capture.rs"
s = path.read_text()
at = '    let miss = |reason: &str| {'
assert s.count(at) == 1
s = s.replace(at, """    let miss = |reason: &'static str| {
        #[cfg(test)]
        fixture_record(index, list.id(), Err(reason));
""")
at = "    fn missing(&self, status: &str, reason: &'static str, submitted: Option<Submission>) {"
assert s.count(at) == 1
s = s.replace(at, at + """
        #[cfg(test)]
        fixture_record(self.index, self.list, Err(reason));""")
at = "        use std::fmt::Write;"
assert s.count(at) == 1
s = s.replace(at, """        #[cfg(test)]
        fixture_record(self.index, self.list, Ok(counts.clone()));
""" + at)
at = "            mapped.write_bytes(0, bytes as usize);"
assert s.count(at) == 1
s = s.replace(at, at + """
            #[cfg(test)]
            if std::env::var_os("FP16_HISTOGRAM_TEST_WRAP").is_some() {
                mapped.cast::<u32>().add(layout.witness_wave32_first_lane_hit()).write(u32::MAX);
            }""")
path.write_text(s)
append("fp16_wave_capture.rs", """
#[cfg(test)]
type FixtureResult = Result<std::collections::BTreeMap<[u32; 4], u32>, &'static str>;

#[cfg(test)]
#[derive(Clone, Debug)]
pub(crate) struct FixtureReport {
    pub(crate) index: usize,
    pub(crate) list: u64,
    pub(crate) result: FixtureResult,
}

#[cfg(test)]
static FIXTURE_REPORTS: Mutex<Vec<FixtureReport>> = Mutex::new(Vec::new());

#[cfg(test)]
fn fixture_record(index: usize, list: u64, result: FixtureResult) {
    FIXTURE_REPORTS.lock().unwrap().push(FixtureReport { index, list, result });
}

#[cfg(test)]
pub(crate) fn fixture_reports() -> Vec<FixtureReport> {
    FIXTURE_REPORTS.lock().unwrap().clone()
}
""")
