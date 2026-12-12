#!/usr/bin/env python3
"""Build the refill-only observer using disposable copies of the parallel harness."""

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import tempfile


BUNDLE = Path(__file__).resolve().parent
PUBLISH = "    publish(context, size, (write + 1) % size, ring);\n"


def replace(text, old, new):
    if text.count(old) != 1:
        raise ValueError(f"expected one parallel harness anchor: {old!r}")
    return text.replace(old, new)


CONSUMER = """    fn consumer_tick(&mut self, size: usize, request: usize) -> usize {
        let words = self.snapshot();
        let seen = available(words, size);
        let accepted = seen.min(request);
        let deficit = request - accepted;
        self.min_available = self.min_available.min(seen);
        self.max_deficit = self.max_deficit.max(deficit);
        self.misses += usize::from(deficit != 0);
        self.empty += usize::from(accepted == 0);
        self.taken += accepted;
        if accepted != 0 {
            let read = words.field(9, 0, 5) as usize;
            let write = words.field(0, 27, 5) as usize;
            let writable = words.field(1, 31, 1) != 0;
            let args = [self.slot, accepted as u32];
            let at = Instant::now();
            assert!(xma_command(ADVANCE_XMA_READ, |i| args.get(i).copied()));
            self.releases.push(timing::Release { at, accepted, read, write, writable });
        }
        deficit
    }

"""


def edit_driver(text):
    edits = [
        ("assert!((1..=config.ring).contains(&config.batch));",
         "assert!((1..=31).contains(&config.batch));"),
        ("    initial_frames: usize,\n", "    initial_frames: usize,\n    releases: Vec<timing::Release>,\n"),
        ("fn new(slot: u32, packet: &[u8; xma::PACKET_BYTES], ring: usize) -> Self {",
         "fn new(slot: u32, packet: &[u8; xma::PACKET_BYTES], ring: usize, ticks: usize) -> Self {"),
        ("            initial_frames: 0,\n", "            initial_frames: 0,\n            releases: Vec::with_capacity(ticks),\n"),
        ("    fn sample(&self, size: usize) -> usize {", "    fn snapshot(&self) -> ContextWords {"),
        ("        available(context.snapshot(&ring), size)\n    }\n",
         "        context.snapshot(&ring)\n    }\n\n    fn sample(&self, size: usize) -> usize {\n        available(self.snapshot(), size)\n    }\n"),
        ("Stream::new(config.scenario.slot(i), &packet, config.ring)",
         "Stream::new(config.scenario.slot(i), &packet, config.ring, config.ticks)"),
        ("    let initial_threads = metrics::memory().threads;",
         "    timing::check_budget(&config);\n    let initial_threads = metrics::memory().threads;"),
        ("    assert_eq!(after.threads, before.threads);\n",
         "    assert_eq!(after.threads, before.threads);\n    timing::wait_for_refill(&streams, &config, end);\n"),
        ("            assert_eq!(produced, self.taken + remaining);\n",
         "            assert_eq!(produced, self.taken + remaining);\n"
         "            assert_eq!(remaining, config.ring);\n"
         "            assert_eq!(words.field(0, 27, 5) as usize, produced % config.ring);\n"),
        ('cfg!(feature = "probe-latency"),', "false,"),
        ("    timing::report(start, end);", "    timing::report(&streams, &config, start, end);"),
    ]
    for old, new in edits:
        text = replace(text, old, new)
    begin = text.index("    fn consumer_tick(")
    end = text.index("    fn finish(&self", begin)
    return text[:begin] + CONSUMER + text[end:]


def run(args):
    args.out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.out, prefix=".refill-driver-") as tmp:
        stage = Path(tmp)
        for file in ("metrics.rs", "active-stereo.hex"):
            shutil.copyfile(args.parallel / file, stage / file)
        shutil.copyfile(BUNDLE / "refill.rs", stage / "timing.rs")
        (stage / "probe.rs").write_text(edit_driver((args.parallel / "probe.rs").read_text()))
        original = (args.parallel / "build.py").read_text()
        script = replace(original, 'kind = "latency" if args.latency else "plain"', 'kind = "refill"')
        script = replace(script, '"latency_hooks": args.latency,', '"latency_hooks": False,\n            "refill_hooks": True,')
        loader = stage / "build.py"
        loader.write_text(script)
        spec = importlib.util.spec_from_file_location("pinned_parallel_build", loader)
        build = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(build)
        prepare_plain = build.prepare

        def prepare(checkout, _features):
            harness, upstream_sha = prepare_plain(checkout, False)
            audio = checkout / build.AUDIO
            contents = audio.read_text()
            hook = "    xma_parallel_probe::timing::after_publish(decoding.get(7), write as usize);\n"
            audio.write_bytes(replace(contents, PUBLISH, PUBLISH + hook).encode())
            shutil.copyfile(stage / "timing.rs", audio.parent / "timing.rs")
            return harness, upstream_sha

        build.prepare = prepare
        args.latency = True  # Enable the isolated driver module feature in the reused build system.
        for arm in build.ARMS if args.arm == "both" else [args.arm]:
            build.build(args, arm)
            receipt = args.out / f"{arm}-refill-{args.target or 'host'}.json"
            record = json.loads(receipt.read_text())
            record["overlay_sha256"] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
            record["original_parallel_probe_sha256"] = hashlib.sha256((args.parallel / "probe.rs").read_bytes()).hexdigest()
            record["original_parallel_build_sha256"] = hashlib.sha256((args.parallel / "build.py").read_bytes()).hexdigest()
            receipt.write_text(json.dumps(record, indent=2) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("parallel", type=lambda value: Path(value).resolve(), help="xma-parallel public source directory")
    parser.add_argument("repo", type=lambda value: Path(value).resolve())
    parser.add_argument("out", type=lambda value: Path(value).resolve())
    parser.add_argument("--arm", choices=("base", "head", "both"), default="both")
    parser.add_argument("--target", help="Cargo target triple")
    parser.add_argument("--toolchain", default="1.100.1")
    parser.add_argument("--offline", action="store_true")
    run(parser.parse_args())


if __name__ == "__main__":
    main()
