#[cfg_attr(baseline, path = "baseline/crates/larp-formats/src/texture.rs")]
#[cfg_attr(not(baseline), path = "main/crates/larp-formats/src/texture.rs")]
#[allow(dead_code)]
mod texture;

use texture::{Desc, Dimension, Error, Layout, Swizzle};

fn check(desc: Desc, mip: u32, slice: u32, depth_pad: usize) {
    let layout = Layout::new(&desc).unwrap();
    let extent = &layout.mips[mip as usize];
    let element_bytes = desc.element_bytes as usize;
    let height = extent.height as usize;
    let depth = extent.depth as usize;
    let row_bytes = extent.width as usize * element_bytes;
    let row_pitch = row_bytes + 3;
    let slice_len = (height - 1) * row_pitch + row_bytes;
    let depth_pitch = slice_len + depth_pad;
    let need = (depth - 1) * depth_pitch + slice_len;
    let mut tiled = vec![0xE1u8; usize::try_from(layout.bytes_from(mip)).unwrap()];
    for z in 0..extent.depth {
        for y in 0..extent.height {
            for x in 0..extent.width {
                let offset = usize::try_from(layout.offset(mip, x, y, slice + z).unwrap()).unwrap();
                tiled[offset..offset + element_bytes].copy_from_slice(&pixel(x, y, z)[..element_bytes]);
            }
        }
    }
    const GUARD: usize = 17;
    const SENTINEL: u8 = 0x5A;
    let mut storage = vec![SENTINEL; need + 2 * GUARD];
    let linear = &mut storage[GUARD..GUARD + need];
    assert_eq!(
        layout.detile(&tiled, mip, slice, &mut linear[..need - 1], row_pitch, depth_pitch),
        Err(Error::TooSmall),
    );
    assert_eq!(
        layout.detile(&tiled[..tiled.len() - 1], mip, slice, linear, row_pitch, depth_pitch),
        Err(Error::TooSmall),
    );
    assert!(linear.iter().all(|&b| b == SENTINEL));
    layout.detile(&tiled, mip, slice, linear, row_pitch, depth_pitch).unwrap();
    for z in 0..extent.depth {
        for y in 0..extent.height {
            let row = z as usize * depth_pitch + y as usize * row_pitch;
            for x in 0..extent.width {
                let at = row + x as usize * element_bytes;
                assert_eq!(&linear[at..at + element_bytes], &pixel(x, y, z)[..element_bytes]);
            }
            let padded_end = if y + 1 < extent.height {
                row + row_pitch
            } else if z + 1 < extent.depth {
                (z as usize + 1) * depth_pitch
            } else {
                need
            };
            assert!(linear[row + row_bytes..padded_end].iter().all(|&b| b == SENTINEL));
        }
    }
    assert!(storage[..GUARD].iter().chain(&storage[GUARD + need..]).all(|&b| b == SENTINEL));
}

fn pixel(x: u32, y: u32, z: u32) -> [u8; 16] {
    let lanes = [(z << 24) | (y << 12) | x, x.rotate_left(13) ^ z, y ^ z.rotate_left(7), !(x + y + z)];
    let mut bytes = [0; 16];
    for (array, lane) in bytes.as_chunks_mut::<4>().0.iter_mut().zip(lanes) {
        *array = lane.to_le_bytes();
    }
    bytes
}

#[test]
fn bc1_below_parallel_threshold() {
    check(Desc {
        dimension: Dimension::Tex2d, width: 4096, height: 4096, depth: 1, mips: 1,
        element_bytes: 8, block: 4, samples: 1, swizzle: Swizzle::SW_64KB_S,
    }, 0, 0, 0);
}

#[test]
fn odd_bc7_second_array_slice() {
    check(Desc {
        dimension: Dimension::Tex2d, width: 4097, height: 4097, depth: 2, mips: 1,
        element_bytes: 16, block: 4, samples: 1, swizzle: Swizzle::SW_64KB_S,
    }, 0, 1, 0);
}

#[test]
fn padded_depth_slices_and_exact_minimum_depth_pitch() {
    let desc = Desc {
        dimension: Dimension::Tex3d, width: 257, height: 255, depth: 66, mips: 1,
        element_bytes: 4, block: 1, samples: 1, swizzle: Swizzle::SW_64KB_S,
    };
    check(desc, 0, 0, 11);
    check(Desc { swizzle: Swizzle::SW_4KB_S, ..desc }, 0, 0, 0);
}

#[test]
fn large_display_mip_from_truncated_streaming_buffer() {
    check(Desc {
        dimension: Dimension::Tex2d, width: 4102, height: 4101, depth: 1, mips: 4,
        element_bytes: 4, block: 1, samples: 1, swizzle: Swizzle::SW_64KB_D,
    }, 1, 0, 0);
}
