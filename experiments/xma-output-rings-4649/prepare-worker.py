#!/usr/bin/env python3
"""Attach test-only observation to the actual HLE decoder thread path."""

from pathlib import Path
import argparse
import re
import shutil

HERE = Path(__file__).resolve().parent


def add_observer(original):
    start = original.index("    pub fn decode(&mut self, data: &[u8]")
    p = re.search(r"^        (?:out.reserve\(FRAME_SAMPLES|if self.channels == 2)", original[start:], re.M)
    assert p is not None
    where = start + p.start()
    return original[:where] + """        PRE_PCM.with(|stored| {
            let mut samples = stored.borrow_mut();
            samples.clear();
            for frame in 0..FRAME_SAMPLES {
                for channel in 0..self.channels {
                    samples.push(self.ch[channel].out[frame].to_bits());
                }
            }
        });
""" + original[where:] + (HERE / "worker-observer.rs").read_text()


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("workspace", type=Path)
    cli.add_argument("source", type=Path)
    cli.add_argument("fixture", type=Path)
    args = cli.parse_args()
    audio = args.workspace / "crates/larp-hle/src/modules/audio.rs"
    xma = args.workspace / "crates/larp-formats/src/xma.rs"
    source = args.source.read_text()
    xma.write_text(add_observer(source))
    text = audio.read_text()
    anchor = "    let mut next = frame.next.unwrap_or(0);"
    assert text.count(anchor) == 1
    extra = "    #[cfg(all(test, target_arch = \"x86_64\"))]\n    worker_rounding::frame(voice, address);\n"
    module = '#[cfg(all(test, target_arch = "x86_64"))]\n#[path = "worker.rs"]\nmod worker_rounding;\n'
    audio.write_text(text.replace(anchor, extra + anchor) + "\n" + module)
    shutil.copyfile(HERE / "worker.rs", audio.with_name("worker.rs"))
    fixture = bytes.fromhex(args.fixture.read_text())
    assert len(fixture) == 69 and (fixture[0] << 7 | fixture[1] >> 1) == 546
    audio.with_name("worker-synthetic.bin").write_bytes(fixture)


if __name__ == "__main__":
    main()
