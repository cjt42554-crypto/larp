#[cfg(test)]
mod buffered_reader_probe {
    use super::Bits;

    fn unpack(data: &[u8], position: usize, width: u32) -> u32 {
        (position..position + width as usize).fold(0, |word, index| {
            let byte = data.get(index / 8).copied().unwrap_or(0);
            (word << 1) | u32::from(byte >> (7 - index % 8) & 1)
        })
    }

    #[test]
    fn all_buffer_offsets_tail_sizes_and_cursor_transitions() {
        let bytes = std::array::from_fn::<u8, 24, _>(|i| (53 * i + 83) as u8);
        let mut operations = 0;
        for length in 0..=bytes.len() {
            let data = &bytes[..length];
            for start in 0..=length * 8 + 8 {
                for end in [length * 8, length * 4] {
                    let mut next = start;
                    let mut reader = Bits::new(data, next, end);
                    let mut state = 0x8da1_594f_u32 ^ (length * 29 + start + end) as u32;
                    for step in 0..44 {
                        state = state.wrapping_mul(1_664_525).wrapping_add(1_013_904_223);
                        let width = (state >> 16) % 33;
                        match step % 5 {
                            0 => {
                                assert_eq!(reader.peek32(), unpack(data, next, 32));
                                assert_eq!(reader.peek32(), unpack(data, next, 32));
                            }
                            1 => {
                                assert_eq!(reader.read(width), unpack(data, next, width));
                                next += width as usize;
                            }
                            2 => {
                                let width = (state >> 16) % 71;
                                reader.skip(width as usize);
                                next += width as usize;
                            }
                            3 => {
                                assert_eq!(reader.bit(), unpack(data, next, 1) != 0);
                                next += 1;
                            }
                            _ => {
                                assert_eq!(reader.peek32(), unpack(data, next, 32));
                                reader.consume_known(width);
                                next += width as usize;
                            }
                        }
                        assert_eq!(reader.consumed(), next);
                        assert_eq!(reader.overread(), next > end);
                        operations += 1;
                    }
                }
            }
        }
        assert_eq!(operations, 231_000);
        println!("buffered reader matched {operations} operations across positions, tails and logical ends");
    }
}
