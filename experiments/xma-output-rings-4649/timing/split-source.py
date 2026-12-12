#!/usr/bin/env python3
"""Build a staged XMA overlap candidate from the exact source revisions."""

import argparse
from pathlib import Path
import subprocess

BASE_2818 = "06e452d9de222c1e224c3f56ea218608aed0d3d6"
HEAD_4649 = "f21a0d60205695cc03ee99715e7e8bba13082cec"
XMA = "crates/larp-formats/src/xma.rs"


def export(repo, ref, path=XMA):
    return subprocess.check_output(
        ["git", "-C", str(repo), "show", f"{ref}:{path}"], text=True
    )


def section(source, start, follow):
    begin = source.index(start)
    end = source.index(follow, begin + len(start))
    return source[begin:end]


def replace_once(source, before, after):
    if source.count(before) != 1:
        raise ValueError(f"Expected a single source anchor {before!r}")
    return source.replace(before, after, 1)


def buffered(base, proposal):
    anchors = [
        ("struct Bits<'a>", "/// First-level VLC"),
        ("        let mut b = Bits", "        let len = b.read"),
    ]
    for start, follow in anchors:
        base = replace_once(base, section(base, start, follow), section(proposal, start, follow))
    substitutions = [
        ("bits.pos += (e >> 24) as usize;", "bits.consume_known(e >> 24);"),
        ("b.pos += fill;", "b.skip(fill);"),
        ("Bits {\n                    data: &data,\n                    pos: 0,\n                    end: 32,\n                }", "Bits::new(&data, 0, 32)"),
        ("Bits { data: &frame, pos: 0, end: bits }", "Bits::new(&frame, 0, bits)"),
        ("Bits {\n                    data: &vlc_buf,\n                    pos: (step * 17) % ((vlc_buf.len() - 8) * 8),\n                    end: vlc_buf.len() * 8,\n                }", "Bits::new(&vlc_buf, (step * 17) % ((vlc_buf.len() - 8) * 8), vlc_buf.len() * 8)"),
    ]
    for before, after in substitutions:
        base = replace_once(base, before, after)

    # Refills were moved from read() and peek32() into their shared helper.
    # The original slice lookup still guarantees exactly eight bytes here.
    return replace_once(
        base,
        "            let raw = u64::from_be_bytes(chunk.try_into().unwrap());",
        "            let raw = u64::from_be_bytes(chunk.try_into().expect(\"eight-byte refill window\"));",
    )


def exact_pcm_on_4649(base, proposal):
    # Experimental arm that keeps #4649 reading, subframe and IMDCT changes.
    # Shared vector gating stays on #4649's has_avx2(). All overlap arithmetic
    # and PCM conversion code is taken together from #2818.
    original = export(base, BASE_2818)
    start = "/// FFmpeg's `vector_fmul_window` in place"
    replacement = section(original, start, "fn to_i16(")
    replacement = replacement.replace("use_avx2()", "has_avx2()")
    proposal = replace_once(
        proposal, section(proposal, "fn window_overlap_scalar(", "fn to_i16("), replacement
    )
    original_emit = section(original, "        if self.channels == 2 {\n            push_pcm_stereo(", "        for c in 0..self.channels")
    original_4649_emit = section(proposal, "        if self.channels == 2 {\n            append_i16_stereo(", "        for c in 0..self.channels")
    proposal = replace_once(proposal, original_4649_emit, original_emit)
    # Substitute the three scalar/dispatcher helper names in the inherited
    # loose native test. The old assertion on tolerances stays as a control.
    proposal = replace_once(proposal, "window_overlap_scalar(&mut scalar, &win, n / 2);", "window_overlap_scalar(&mut scalar, &win);")
    proposal = proposal.replace("append_i16_mono_scalar(", "pcm_scalar_mono(")
    proposal = proposal.replace("append_i16_stereo_scalar(", "pcm_scalar_stereo(")
    proposal = proposal.replace("append_i16_mono(", "push_pcm_mono(")
    proposal = proposal.replace("append_i16_stereo(", "push_pcm_stereo(")
    helpers = """    fn pcm_scalar_mono(src: &[f32], out: &mut Vec<i16>) {
        out.extend(src.iter().copied().map(to_i16));
    }

    fn pcm_scalar_stereo(left: &[f32], right: &[f32], out: &mut Vec<i16>) {
        for (&l, &r) in left.iter().zip(right) {
            out.extend([to_i16(l), to_i16(r)]);
        }
    }

"""
    return replace_once(
        proposal, "    /// Verifies AVX2 `window_overlap`", helpers + "    /// Verifies AVX2 `window_overlap`"
    )


def preserve_pcm_on_4649(reference, proposal):
    mono_kernel = '#[cfg(target_arch = "x86_64")]\n#[target_feature(enable = "avx2")]\nunsafe fn push_pcm_mono_avx2'
    quantizer = section(reference, "/// Converts 8 `f32` PCM", mono_kernel)
    entry = '#[cfg(target_arch = "x86_64")]\n#[target_feature(enable = "avx2")]\nunsafe fn append_i16_mono_avx2'
    # Keep #4649's frame reader, IMDCT, overlap and append scheduling. Only
    # the vector conversion is shared with #2818 on this experimental arm.
    proposal = replace_once(proposal, entry, quantizer + entry)
    clamp_definitions = '''        let scale = _mm256_set1_ps(32768.0);
        let lo = _mm256_set1_ps(-32768.0);
        let hi = _mm256_set1_ps(32767.0);
'''
    assert proposal.count(clamp_definitions) == 2
    proposal = proposal.replace(clamp_definitions, "")
    mono_start = "            let v0 = _mm256_min_ps"
    mono_end = "            let ordered ="
    new_mono = '''            let a = pcm_to_i32_avx2(_mm256_loadu_ps(src.as_ptr().add(k)));
            let b = pcm_to_i32_avx2(_mm256_loadu_ps(src.as_ptr().add(k + 8)));
            let packed = _mm256_packs_epi32(a, b);
'''
    proposal = replace_once(proposal, section(proposal, mono_start, mono_end), new_mono)
    stereo_start = "            let lv = _mm256_min_ps"
    stereo_end = "            let lo32 ="
    new_stereo = '''            let li = pcm_to_i32_avx2(_mm256_loadu_ps(left.as_ptr().add(k)));
            let ri = pcm_to_i32_avx2(_mm256_loadu_ps(right.as_ptr().add(k)));
'''
    proposal = replace_once(proposal, section(proposal, stereo_start, stereo_end), new_stereo)
    return proposal


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    base = export(args.repo, BASE_2818)
    proposal = export(args.repo, HEAD_4649)
    assert "carry.samples.iter().any(|sample| !sample.is_finite())" in base
    args.out.mkdir(parents=True, exist_ok=True)
    for revision in ("145c11692b41ed418526c09f40c88cd2551d57ca", BASE_2818, HEAD_4649):
        (args.out / (revision[:8] + ".rs")).write_text(export(args.repo, revision))
    (args.out / "buffered.rs").write_text(buffered(base, proposal))
    (args.out / "4649-preserve-pcm.rs").write_text(preserve_pcm_on_4649(base, proposal))
    (args.out / "4649-exact-pcm.rs").write_text(exact_pcm_on_4649(args.repo, proposal))


if __name__ == "__main__":
    main()
