"""Stage the local test in a disposable archive of either source revision."""

import argparse
from pathlib import Path
import shutil
import subprocess
import tarfile

parser = argparse.ArgumentParser()
parser.add_argument("repo", type=Path)
parser.add_argument("output", type=Path)
parser.add_argument("--revision", default="aad75b9e7399280b8c1227e45706cc50b20812e0")
parser.add_argument("--patch", type=Path)
parser.add_argument("--calibration", action="store_true", help="insert the observed host selection hook")
args = parser.parse_args()
target = args.output.resolve()
target.mkdir()
with subprocess.Popen(
    ["git", "-C", args.repo, "archive", args.revision], stdout=subprocess.PIPE,
) as archive:
    with tarfile.open(fileobj=archive.stdout, mode="r|") as stream:
        stream.extractall(target, filter="data")
    if archive.wait():
        raise RuntimeError(f"cannot archive {args.revision}")
if args.patch:
    subprocess.run(["git", "apply", args.patch.resolve()], check=True, cwd=target)

tests = target / "crates/larp-shader/src/emit/buffer_tests.rs"
module = tests.parent / "buffer_tests/gpu/production_probe.rs"
module.parent.mkdir(parents=True)
shutil.copyfile(Path(__file__).with_name("production_probe.rs"), module)
if args.calibration:
    fixture = module.read_text()
    anchor = "    let waves = host.as_ref().map(|host| adapter(host, warp));"
    assert fixture.count(anchor) == 1
    module.write_text(fixture.replace(anchor, anchor + """
    assert!(!crate::emit::host_precise_f32_fma(), "a fresh emitter defaults off");
    if let Ok(observed) = std::env::var("PRODUCTION_F32_CALIBRATED") {
        let precise = observed.parse::<bool>().expect("calibration result must be true or false");
        crate::emit::set_host_precise_f32_fma(precise);
        assert_eq!(crate::emit::host_precise_f32_fma(), precise);
    }
    println!("PRODUCTION_EMITTER_PRECISE {}", crate::emit::host_precise_f32_fma());
"""))
text = tests.read_text()
replacements = [
    ("mod gpu {", "mod gpu {\n    mod production_probe;"),
    (
        "    fn run(host: &Host, shader: &HostShader, cases: &[[u32; 4]], typed: Option<Typed>) -> Result<Vec<u32>, String> {\n        let (root, pso) = host.compute_pipeline(shader)?;",
        """    fn run(host: &Host, shader: &HostShader, cases: &[[u32; 4]], typed: Option<Typed>) -> Result<Vec<u32>, String> {
        run_words(host, shader, cases, typed, 1)
    }

    fn run_words(
        host: &Host, shader: &HostShader, cases: &[[u32; 4]],
        typed: Option<Typed>, result_dwords: u64,
    ) -> Result<Vec<u32>, String> {
        assert!((1..=64).contains(&result_dwords));
        let result_bytes = 4 * result_dwords;
        let (root, pso) = host.compute_pipeline(shader)?;""",
    ),
    ("4 * n.max(1), D3D12_HEAP_TYPE_READBACK", "result_bytes * n.max(1), D3D12_HEAP_TYPE_READBACK"),
    (
        "list.CopyBufferRegion(&back, 4 * i as u64, &target, 0, 4);",
        "list.CopyBufferRegion(&back, result_bytes * i as u64, &target, 0, result_bytes);",
    ),
    (
        "std::slice::from_raw_parts(p.cast::<u32>(), cases.len()).to_vec()",
        "std::slice::from_raw_parts(p.cast::<u32>(), cases.len() * result_dwords as usize).to_vec()",
    ),
]
for before, after in replacements:
    assert text.count(before) == 1, before
    text = text.replace(before, after)
tests.write_text(text)
