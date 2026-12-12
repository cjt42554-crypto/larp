    #[test]
    fn emit_active_mono_fixture() {
        use std::fmt::Write as _;
        let wave: Vec<f32> = (0..2 * FRAME_SAMPLES).map(|i| {
            (i as f32 * 2.0 * std::f32::consts::PI / 64.0).sin() * 0.625
        }).collect();
        let (mut frame, bits) = mono_frames(&wave, 1).pop().unwrap();
        let mut reader = Bits { data: &frame, pos: 0, end: bits };
        let n = reader.read(LENGTH_BITS) as usize;
        assert_eq!(n,bits);
        Decoder::new(1, 48_000).frame(&mut reader,n).unwrap();
        let declared = reader.consumed() + 2;
        assert!(declared <= bits);
        assert!(declared + HEADER_BITS <= PACKET_BYTES*8);
        set_bits(&mut frame, 0, LENGTH_BITS, declared as u32);
        frame.truncate(declared.div_ceil(8));
        let mut decoded=Vec::new();
        let mut decoder=Decoder::new(1,48_000);
        for _ in 0..3 {decoder.decode(&frame,declared,&mut decoded).unwrap();}
        let peak=decoded.iter().map(|n| n.unsigned_abs()).max().unwrap();
        assert!(peak > 1000 && peak < 32767);
        let mut hex = String::new();
        for b in &frame {write!(hex,"{b:02x}").unwrap();}
        println!("authored mono bits={declared} bytes={} peak={peak}",frame.len());
        std::fs::write(std::env::var_os("PCM_MONO_OUT").unwrap(), hex+"\n").unwrap();
    }
