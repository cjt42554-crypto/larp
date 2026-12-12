use std::io::{BufWriter, Write};

fn check(w: &mut impl Write, low: u16, high: u16) {
    let both = Triggers { left: [0x11; 11], right: [0x22; 11] };
    let active = low >= 256 || high >= 256;
    for len in [48, 63, 64] {
        for led in [None, Some([7, 19, 137])] {
            for triggers in [Triggers::default(), both] {
                let mut r = rumble_report_with_lightbar(
                    Sony::DualSense, false, len, low, high, triggers, led,
                );
                let mut old = r.clone();
                assert_eq!(old.len(), len);
                assert_eq!([old[1] & 3, old[39] & 4, old[3], old[4]],
                           [3, 0, (high >> 8) as u8, (low >> 8) as u8]);
                assert_eq!(apply_usb_rumble_v2(&mut r), active);
                if active {
                    old[1] ^= 1;
                    old[39] ^= 4;
                }
                assert_eq!(r, old);
                if len == 48 && led.is_none() && triggers.left[0] == 0 {
                    w.write_all(&[r[1], r[39], r[3], r[4]]).unwrap();
                }
            }
        }
    }
}

fn main() {
    for firmware in 0_u16..=u16::MAX {
        let mut buf = [0; 64];
        let accepted = try_usb_rumble_v2(Sony::DualSense, false, 48, &mut buf, |id, bytes| {
            assert_eq!(id, 0x20);
            bytes[0] = id;
            bytes[44..46].copy_from_slice(&firmware.to_le_bytes());
            true
        });
        assert_eq!(accepted, firmware >= 0x224 && firmware != 65535);
    }
    let mut w = BufWriter::new(std::io::stdout().lock());
    for v in 0..=u16::MAX {
        check(&mut w, v, 0);
        check(&mut w, 0, v);
        check(&mut w, v, u16::MAX - v);
    }
    w.flush().unwrap();
}
