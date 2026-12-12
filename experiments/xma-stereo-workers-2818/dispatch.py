#!/usr/bin/env python3
"""Build separate, counting-only release probes with an optional scalar control."""
import hashlib
from pathlib import Path
import subprocess
import sys
import argparse

sys.path.insert(0, str(Path(__file__).resolve().parent/"kit"))
import build

MODULE="crates/larp-formats/src/xma.rs"
BLOB="f5e970fc133e40c50e36499b1d2097e58fa6652a"
replace=build.replace_once
unmodified=build.prepare

COUNTERS="""
use std::sync::atomic::{AtomicUsize as ProbeCount, Ordering as ProbeOrder};
static DISPATCH_CALLS: [ProbeCount; 3] = [const { ProbeCount::new(0) }; 3];
static SCALAR_ONLY: std::sync::atomic::AtomicBool = std::sync::atomic::AtomicBool::new(false);

pub fn experiment_begin(scalar: bool) {
    SCALAR_ONLY.store(scalar, ProbeOrder::SeqCst);
}

pub fn experiment_count() -> [usize; 3] {
    std::array::from_fn(|i| DISPATCH_CALLS[i].load(ProbeOrder::SeqCst))
}
"""
BOOT="""    let scalar = std::env::var_os("COUNT_SCALAR").is_some();
    xma::experiment_begin(scalar);
"""
END="""
    let after = xma::experiment_count();
    let [overlap, mono, stereo] = std::array::from_fn(|i| after[i] - initial_dispatch[i]);
    let expected_active = config.scenario.active() && !scalar;
    if expected_active {
        assert!(overlap > 0 && stereo > 0);
    } else {
        assert_eq!((overlap, stereo), (0, 0));
    }
    assert_eq!(mono, 0);
    println!("CALLS scalar={scalar} overlap={overlap} mono={mono} stereo={stereo}");
"""


def counted(root, latency):
    if latency:
        raise ValueError("Counting is separate from timing")
    info=unmodified(root,latency)
    path=root/MODULE
    src=path.read_text()
    original=hashlib.sha256(path.read_bytes()).hexdigest()
    src=replace(src,'fn use_avx2() -> bool {','fn use_avx2() -> bool {\n    if SCALAR_ONLY.load(ProbeOrder::SeqCst) { return false; }')
    for index,call in enumerate(["window_overlap_avx2(block, window)", "push_pcm_mono_avx2(src, out)",
                                 "push_pcm_stereo_avx2(left, right, out)"]):
        needle="            unsafe { "+call+" };"
        src=replace(src,needle,needle+f"\n            DISPATCH_CALLS[{index}].fetch_add(1, ProbeOrder::SeqCst);")
    path.write_text(src+COUNTERS)
    probe=(root/build.AUDIO).with_name("xma_parallel_probe.rs")
    src=replace(probe.read_text(),"    let config = Config::parse();",BOOT+"    let config = Config::parse();")
    needle="    let before = metrics::memory();"
    src=replace(src,needle,"    let initial_dispatch = xma::experiment_count();\n"+needle)
    probe.write_text(replace(src,"    drop(contexts);","    drop(contexts);"+END))
    print("Counter input SHA256",original,flush=True)
    return info


if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("repo",type=lambda p:Path(p).resolve())
    ap.add_argument("out",type=lambda p:Path(p).resolve())
    ap.add_argument("--target",choices=["x86_64-pc-windows-gnu"])
    a=ap.parse_args()
    a.out.mkdir(parents=True,exist_ok=False)
    a.toolchain="1.100.1"
    a.latency=False
    a.offline=True
    build.prepare=counted
    for arm,commit in build.ARMS.items():
        obj=subprocess.check_output(["git","-C",a.repo,"rev-parse",commit+":"+MODULE],text=True).strip()
        if obj!=BLOB:
            raise ValueError("unexpected XMA module")
        build.build(a,arm)
