
    fn refresh_frame_shape(channels: usize, trailer_bits: usize) -> (Vec<u8>, usize) {
        let (mut bytes, source_bits) = synthetic_valid_frame(channels);
        let wanted = source_bits - UPSTREAM_TRAILER + trailer_bits;
        bytes.resize(wanted.div_ceil(8), 0);
        set_bits(&mut bytes, 0, LENGTH_BITS, wanted as u32);
        (bytes, wanted)
    }

    fn refresh_hex(bytes: &[u8]) -> String {
        bytes.iter().map(|byte| format!("{byte:02x}")).collect()
    }

    fn refresh_signs_i16(samples: &[i16]) -> (usize, usize, usize) {
        (samples.iter().filter(|&&x| x < 0).count(),
         samples.iter().filter(|&&x| x == 0).count(),
         samples.iter().filter(|&&x| x > 0).count())
    }

    fn refresh_decode_pair(
        channels: usize, bytes: &[u8], bits: usize,
    ) -> (Vec<i16>, Vec<u32>) {
        let mut decoder = Decoder::new(channels, 48_000);
        let mut output = Vec::new();
        for _ in 0..2 {
            decoder.decode(bytes, bits, &mut output).expect("synthetic frame decodes");
        }
        assert_eq!(output.len(), 2 * FRAME_SAMPLES * channels);
        let carry = decoder.carry().samples.into_iter().map(f32::to_bits).collect();
        decoder.flush(&mut output);
        assert_eq!(output.len(), (2 * FRAME_SAMPLES + FRAME_SAMPLES / 2) * channels);
        (output, carry)
    }

    fn refresh_packet_pair(bytes: &[u8], bits: usize) -> (Frame, Frame) {
        let mut packet_data = vec![0u8; PACKET_BYTES];
        set_bits(&mut packet_data, 0, 6, 2);
        for frame in 0..2 {
            let start = HEADER_BITS + frame * bits;
            for k in 0..bits {
                let bit = (bytes[k / 8] >> (7 - k % 8)) & 1;
                set_bits(&mut packet_data, start + k, 1, u32::from(bit));
            }
        }
        set_bits(&mut packet_data, HEADER_BITS + bits - 1, 1, 1);
        let first = read_frame(&packet_data, HEADER_BITS).expect("first frame in packet");
        assert_eq!(first.bits, bits);
        assert_eq!(first.next, Some(HEADER_BITS + bits));
        let second = read_frame(&packet_data, HEADER_BITS + bits).expect("second frame in packet");
        assert_eq!(second.bits, bits);
        assert_eq!(second.next, None);
        assert_eq!(second.data, bytes);
        (first, second)
    }

    #[test]
    fn refresh_frame_layout_and_decode() {
        println!();
        for channels in [1, 2] {
            let mut by_tail = Vec::new();
            for trailers in [8usize, 2] {
                let (frame, bits) = refresh_frame_shape(channels, trailers);
                let mut reader = READER;
                assert_eq!(reader.read(LENGTH_BITS) as usize, bits);
                let mut core = Decoder::new(channels, 48_000);
                core.frame(&mut reader, bits).expect("synthetic payload parses");
                let consumed = reader.consumed();
                assert_eq!(consumed + trailers, bits);
                assert_eq!(reader.read(trailers as u32), 0);
                assert!(!reader.overread());
                assert_eq!(reader.consumed(), bits);
                let (pcm, carry) = refresh_decode_pair(channels, &frame, bits);
                let (first, second) = refresh_packet_pair(&frame, bits);
                let mut decoder = Decoder::new(channels, 48_000);
                let mut from_packet = Vec::new();
                decoder.decode(&first.data, first.bits, &mut from_packet).expect("packet first decodes");
                decoder.decode(&second.data, second.bits, &mut from_packet).expect("packet second decodes");
                decoder.flush(&mut from_packet);
                assert_eq!(pcm, from_packet);
                let (negative, zero, positive) = refresh_signs_i16(&pcm);
                assert!(negative > 0 && positive > 0);
                let signal: Vec<_> = pcm.iter().flat_map(|sample| sample.to_le_bytes()).collect();
                let overlap: Vec<_> = carry.iter().flat_map(|sample| sample.to_le_bytes()).collect();
                println!("FRAME\t{channels}\t{trailers}\t{bits}\t{}\t{consumed}\t{}\t{}\t{negative}\t{zero}\t{positive}\t{}\t{}\t{}",
                    frame.len(), first.next.expect("second frame offset"), pcm.len(),
                    refresh_hex(&frame), refresh_hex(&signal), refresh_hex(&overlap));
                by_tail.push((pcm, carry));
            }
            assert_eq!(by_tail[0], by_tail[1], "trailer change alters decoded output or carry");
        }
    }

    #[test]
    fn refresh_separate_dsp_fixture() {
        println!();
        let (frame, bits) = (vec![DSP_BYTES], DSP_BITS);
        let mut reader = READER;
        assert_eq!(reader.read(LENGTH_BITS) as usize, bits);
        Decoder::new(2, 48_000).frame(&mut reader, bits).expect("DSP fixture payload parses");
        assert!(!reader.overread());
        let consumed = reader.consumed();
        let old_trailer = bits - consumed;
        assert_eq!(old_trailer, 8);
        assert_eq!(reader.read(old_trailer as u32), 0);
        let corrected_bits = consumed + 2;
        let mut corrected = frame.clone();
        corrected.truncate(corrected_bits.div_ceil(8));
        set_bits(&mut corrected, 0, LENGTH_BITS, corrected_bits as u32);

        let decode = |bytes: &[u8], count| {
            let mut decoder = Decoder::new(2, 48_000);
            let mut pcm = Vec::new();
            for _ in 0..24 {
                decoder.decode(bytes, count, &mut pcm).expect("DSP fixture decodes");
            }
            assert_eq!(pcm.len(), 24 * 2 * FRAME_SAMPLES);
            (pcm, decoder.carry().samples.into_iter().map(f32::to_bits).collect::<Vec<_>>())
        };
        let old = decode(&frame, bits);
        let new = decode(&corrected, corrected_bits);
        assert_eq!(old, new, "DSP fixture trailer normalization changes its PCM or carry");
        let (negative, zero, positive) = refresh_signs_i16(&new.0);
        assert!(negative > 0 && positive > 0);
        let pcm: Vec<_> = new.0.iter().flat_map(|sample| sample.to_le_bytes()).collect();
        let carry: Vec<_> = new.1.iter().flat_map(|sample| sample.to_le_bytes()).collect();
        println!("DSP\t{bits}\t{}\t{corrected_bits}\t{}\t{consumed}\t{}\t{negative}\t{zero}\t{positive}\t{}\t{}\t{}",
                 frame.len(), corrected.len(), new.0.len(), refresh_hex(&corrected),
                 refresh_hex(&pcm), refresh_hex(&carry));
    }

    #[test]
    fn refresh_stereo_exact_halves_across_tail() {
        println!();
        assert!(std::arch::is_x86_feature_detected!("avx2"), "verification uses the AVX2 dispatcher");
        let mut csr: u32 = 0;
        // SAFETY: stmxcsr writes four bytes into the live csr local.
        unsafe { std::arch::asm!("stmxcsr [{p}]", p = in(reg) &mut csr, options(nostack, preserves_flags)); }
        assert_eq!((csr >> 13) & 3, 0, "use round-to-nearest MXCSR");
        let sample = std::hint::black_box(f32::from_bits(0x3ca0_2000));
        assert_eq!(sample * 32768.0, 640.5);
        assert_eq!((-sample) * 32768.0, -640.5);
        let left = [sample; 9];
        let right = [-sample; 9];
        let mut out = Vec::new();
        APPEND_STEREO(&left, &right, &mut out);
        println!("PCM\t{}\t{}", csr, out.iter().map(i16::to_string).collect::<Vec<_>>().join(","));
        assert_eq!(out, [641i16, -641].repeat(9));
    }
