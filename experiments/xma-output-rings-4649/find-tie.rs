    #[test]
    fn find_pcm_tie_in_stereo_steps() {
        use std::fmt::Write as _;
        let path = std::path::PathBuf::from(std::env::var("XMA_STEPS").unwrap());
        for step in -31..=30 {
            let (mut decoder, frame, bits) = stereo_frame_with_step(step);
            assert_eq!(bits, 546);
            let mut hex = String::new();
            for b in &frame[..bits.div_ceil(8)] {
                write!(hex, "{b:02x}").unwrap();
            }
            std::fs::write(path.join(format!("step-{step}.hex")), hex + "\n").unwrap();
            let mut before_pcm = Decoder::new(2, 48_000);
            for n in 1..=2 {
                let mut pcm = Vec::new();
                decoder.decode(&frame, bits, &mut pcm).unwrap();
                assert_eq!(pcm.len(), 1024);
                // The public decoder has already shifted the overlap at this point.
                // Trace a separate transform before its output is shifted.
                let mut reader = Bits { data: &frame, pos: 0, end: bits };
                let length = reader.read(LENGTH_BITS) as usize;
                before_pcm.frame(&mut reader, length).unwrap();
                assert_eq!(reader.consumed() + 2, bits);
                for lane in 0..1024 {
                    let raw = before_pcm.ch[lane & 1].out[lane/2];
                    let f = raw * 32768.0;
                    assert!(f.is_finite());
                    let away = f.round().clamp(-32768., 32767.) as i16;
                    let even = f.round_ties_even().clamp(-32768., 32767.) as i16;
                    assert_eq!(pcm[lane], away);
                    if away != even {
                        println!("TIE step={step} frame={n} lane={lane} raw={:08x} value={f} away={away} even={even}",raw.to_bits());
                    }
                }
                for c in 0..2 {
                    before_pcm.ch[c].out.copy_within(FRAME_SAMPLES.., 0);
                }
            }
        }
    }
