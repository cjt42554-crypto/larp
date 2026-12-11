#!/usr/bin/env python3
"""Add two log controls next to the upstream endpoint-free XMA ring test."""

import argparse
from pathlib import Path


CAPTURE = r'''
    #[derive(Default)]
    struct AcpMarkers {
        command: Option<u64>,
        first_command: bool,
    }

    impl tracing::field::Visit for AcpMarkers {
        fn record_u64(&mut self, field: &tracing::field::Field, value: u64) {
            if field.name() == "command" {
                self.command = Some(value);
            }
        }

        fn record_debug(&mut self, field: &tracing::field::Field, value: &dyn std::fmt::Debug) {
            if field.name() == "message" {
                self.first_command = format!("{value:?}") == "first coprocessor command of this kind";
            }
        }
    }

    struct AcpMarkerSubscriber(std::sync::Arc<Mutex<Vec<u64>>>);

    impl tracing::Subscriber for AcpMarkerSubscriber {
        fn enabled(&self, meta: &tracing::Metadata<'_>) -> bool {
            meta.level() == &tracing::Level::INFO
        }

        fn new_span(&self, _: &tracing::span::Attributes<'_>) -> tracing::span::Id {
            unreachable!("the ACP control emits events only")
        }
        fn record(&self, _: &tracing::span::Id, _: &tracing::span::Record<'_>) {}
        fn record_follows_from(&self, _: &tracing::span::Id, _: &tracing::span::Id) {}
        fn enter(&self, _: &tracing::span::Id) {}
        fn exit(&self, _: &tracing::span::Id) {}

        fn event(&self, event: &tracing::Event<'_>) {
            let mut markers = AcpMarkers::default();
            event.record(&mut markers);
            if markers.first_command && let Some(command) = markers.command {
                lock(&self.0).push(command);
            }
        }
    }

    #[test]
    fn acp_log_single_xma_control() {
        acp_log_xma_control(ENABLE_XMA, &[1]);
    }

    #[test]
    fn acp_log_batch_xma_control() {
        acp_log_xma_control(ENABLE_XMAS, &[1 << 1]);
    }
'''


def with_controls(original):
    start_marker = "    #[test]\n    fn xma_contexts_decode_into_their_output_rings() {"
    start = original.index(start_marker)
    end = original.index("\n    }\n", start) + len("\n    }\n")
    test = original[start:end].replace(start_marker, "    fn acp_log_xma_control(enable_command: u32, enable_words: &[u32]) {")
    setup = "        let _serial = lock(&CONTEXT_TESTS);"
    assert test.count(setup) == 1
    test = test.replace(setup, setup + '''
        let markers = std::sync::Arc::new(Mutex::new(Vec::new()));
        let _subscriber = tracing::subscriber::set_default(AcpMarkerSubscriber(markers.clone()));''')
    enable = "        submit(ENABLE_XMA, &[1]);"
    assert test.count(enable) == 1
    test = test.replace(enable, '''        submit(REGISTER_MESSAGES, &[COMMAND_COMPLETED]);
        submit(REGISTER_MESSAGES, &[COMMAND_COMPLETED]);
        xma().pump(&mut Vec::new());
        assert!(lock(&xma().slots[1].voice).is_none());
        // SAFETY: this fresh ring is allocated and the voice is still disabled.
        let ring_before_enable = unsafe { std::slice::from_raw_parts(output.cast::<u8>(), 0x400) };
        assert!(ring_before_enable.iter().all(|&b| b == 0x55));
        assert_eq!(*lock(&markers), [u64::from(REGISTER_MESSAGES)]);

        submit(enable_command, enable_words);
        assert_eq!(*lock(&markers), [u64::from(REGISTER_MESSAGES), u64::from(enable_command)]);
        println!("ACP control: registration left 1024 ring bytes untouched, first INFO markers={:?}", *lock(&markers));''')
    filled = "        assert!(ring.iter().all(|&b| b == 0));"
    assert test.count(filled) == 1
    test = test.replace(filled, filled + '\n        println!("ACP control: enabled worker wrote all 1024 ring bytes");')
    return original[:end] + CAPTURE + "\n" + test + original[end:]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scratch_checkout", type=Path)
    args = parser.parse_args()
    path = args.scratch_checkout / "crates/larp-hle/src/modules/audio.rs"
    original = path.read_text()
    if "fn acp_log_single_xma_control()" in original:
        parser.error("start from a fresh scratch checkout")
    path.write_text(with_controls(original))


if __name__ == "__main__":
    main()
