#!/usr/bin/env python3
"""Observe real pipeline names and driver calls without initializing the full application."""
from pathlib import Path
from hashlib import sha256
import os
import sys
from build import ROOT,build,replace

WAIT=r"""
#[cfg(test)]
pub(super) fn wait_for_fixture_entry(name: &str) -> usize {
    let store = store().unwrap();
    let start = std::time::Instant::now();
    while store.pending.lock().unwrap().contains_key(name) {
        assert!(start.elapsed() < std::time::Duration::from_secs(120), "pending fixture write");
        std::thread::sleep(std::time::Duration::from_millis(5));
    }
    let file = path_of(store.entries.as_deref().unwrap(), name);
    let bytes = std::fs::read(file).expect("persisted driver blob");
    assert!(bytes.len() > HEADER);
    let data = &bytes[HEADER..];
    assert_eq!(bytes[..HEADER], header(data));
    data.len()
}
"""
WRAPPER=r"""    pipeline_in(store(), name, kind, |data| {
        let made = create(data);
        eprintln!("CREATE\t{kind}\t{name}\t{}\t{}", data.map_or(0, |data| data.len()), made.is_ok());
        made
    }, cached_blob)"""
CLAMP=r"""
#[cfg(test)]
static FIXTURE_CLAMP: std::sync::OnceLock<Clamp> = std::sync::OnceLock::new();

#[cfg(test)]
pub(crate) fn prime_fixture(device: &ID3D12Device) {
    let got = make_for(device).expect("own reference pipeline for driver scope");
    assert!(FIXTURE_CLAMP.set(got).is_ok());
}
"""


def install(src):
    root=src/"crates/larp-gpu/src"
    pipe=root/"pipeline"
    files=[root/"indirect.rs",pipe/"manifest.rs",pipe/"blobs.rs",pipe/"host.rs"]
    indirect,manifest,blobs,host=files
    s=replace(indirect.read_text(),"    clamp().map(|c| &c.pso)",
              "    #[cfg(test)]\n    if let Some(item) = FIXTURE_CLAMP.get() { return Some(&item.pso); }\n    clamp().map(|c| &c.pso)")
    indirect.write_text(s+CLAMP)
    s=replace(manifest.read_text(),"#[cfg(test)]\nmod tests {","#[cfg(test)]\npub(super) mod tests {")
    needle="    fn parts() -> Parts {"
    manifest.write_text(replace(s,needle,(ROOT/"manifest.rs").read_text()+"\n"+needle))
    blobs.write_text(replace(blobs.read_text(),"    pipeline_in(store(), name, kind, create, cached_blob)",WRAPPER)+WAIT)
    needle="    #[test]\n    fn quad_mask_without_pixel_uses_fallback_vertex_translation() {"
    host.write_text(replace(host.read_text(),needle,(ROOT/"physical.rs").read_text()+"\n"+needle))
    return [sha256(p.read_bytes()).hexdigest() for p in files]


if __name__=="__main__":
    repo,out=map(lambda s:Path(s).resolve(),sys.argv[1:3])
    out.mkdir(exist_ok=True)
    for arm in sys.argv[3:] or ("main","alias"):
        if arm not in ("main","alias"):
            raise ValueError(arm)
        target=out/("device-"+arm)
        target.mkdir(exist_ok=True)
        build(repo,target,arm,install)
