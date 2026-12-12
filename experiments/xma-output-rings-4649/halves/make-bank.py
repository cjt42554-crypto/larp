#!/usr/bin/env python3
"""Place four PCM append implementations behind one function table for paired timing."""
from pathlib import Path
import sys

root = Path(sys.argv[1])
flip = bool(int(sys.argv[2]))
arms = ["f21a0d60", "4649-preserve-pcm", "count-halves", "parallel-sign"]
if flip:
    arms.reverse()
files = [(root / (name + ".rs")).read_text() for name in arms]
base = (root / "f21a0d60.rs").read_text()
attr = '#[cfg(target_arch = "x86_64")]\n#[target_feature(enable = "avx2")]\n'
sep = "\nfn append_i16_stereo_scalar"
end = "\nfn to_i16("
first = attr + "unsafe fn append_i16_mono_avx2"
last = attr + "unsafe fn append_i16_stereo_avx2"
a, b = base.index(first), base.index(sep)
c, d = base.index(last), base.index(end)
assert a < b < c < d
source = base[:a] + '''
#[cfg(target_arch = "x86_64")]
static PROBE_ARM: std::sync::atomic::AtomicUsize = std::sync::atomic::AtomicUsize::new(usize::MAX);

/// Select exactly one probe arm in the standalone timing process.
#[cfg(target_arch = "x86_64")]
pub fn select_pcm_probe(name: &str) {
    assert!(has_avx2());
    let order = %s;
    let index = order.iter().position(|&s| s == name).expect("unknown probe");
    assert_eq!(PROBE_ARM.swap(index, std::sync::atomic::Ordering::Relaxed), usize::MAX);
    println!("SELECTED_PCM arm={name} position={index}");
}

''' % repr(arms).replace("'", '"')
for index, (role, code) in enumerate(zip(arms, files)):
    ma, mb = code.index(first), code.index(sep)
    sa, sb = code.index(last), code.index(end)
    prefix = code[:ma]
    if role != "f21a0d60":
        start = prefix.rindex(attr + '#[inline]\nunsafe fn pcm_to_i32_avx2')
        helper = prefix[start:]
    else:
        helper = ""
    assert code[mb:sa] == base[b:c]
    assert code[sb:] == base[d:]
    routines = code[ma:mb] + "\n" + code[sa:sb]
    routines = routines.replace("unsafe fn append_i16_", "#[inline(never)]\npub(super) unsafe fn append_i16_")
    assert routines.count("#[inline(never)]") == 2
    source += f"#[cfg(target_arch = \"x86_64\")]\nmod variant{index} {{\nuse super::to_i16;\n{helper}{routines}\n}}\n"


def generate(channel, args, types, call):
    name = f"append_i16_{channel}_avx2"
    table = ", ".join(f"variant{i}::{name}" for i in range(len(arms)))
    return attr + f"""unsafe fn {name}({args}) {{
    const TABLE: [unsafe fn({types}); 4] = [{table}];
    let index = PROBE_ARM.load(std::sync::atomic::Ordering::Relaxed);
    // SAFETY: Every slot has the same AVX2 and output-capacity requirements
    // checked by the production caller. The table only changes quantization.
    unsafe {{ TABLE[index]({call}) }}
}}
"""


source += generate("mono", "src: &[f32], out: &mut Vec<i16>", "&[f32], &mut Vec<i16>", "src, out")
source += base[b:c]
source += generate("stereo", "left: &[f32], right: &[f32], out: &mut Vec<i16>",
                   "&[f32], &[f32], &mut Vec<i16>", "left, right, out")
source += base[d:]
(root / ("reverse.rs" if flip else "forward.rs")).write_text(source)
