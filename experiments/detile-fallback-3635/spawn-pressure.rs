#[path = "main/crates/larp-formats/src/texture.rs"]
#[allow(dead_code)]
mod texture;

use texture::{Desc, Dimension, Layout, Swizzle};

fn main() {
    let constrained = std::env::args().nth(1).as_deref() == Some("constrained");
    let parallelism = std::thread::available_parallelism().unwrap().get();
    assert!(parallelism >= 2, "the detile must attempt to start a helper");
    let probe = std::thread::Builder::new().spawn(|| ());
    if constrained {
        let failure = probe.expect_err("the OS must reject this thread");
        assert_eq!(failure.kind(), std::io::ErrorKind::WouldBlock);
        println!("thread probe rejected by Linux: {failure}");
    } else {
        probe.expect("the positive control can spawn threads").join().unwrap();
        println!("thread probe passed");
    }

    let desc = Desc {
        dimension: Dimension::Tex2d,
        width: 2048,
        height: 2048,
        depth: 1,
        mips: 1,
        element_bytes: 4,
        block: 1,
        samples: 1,
        swizzle: Swizzle::SW_64KB_S,
    };
    let layout = Layout::new(&desc).unwrap();
    let mut tiled = vec![0u8; layout.size as usize];
    let pitch = desc.width as usize * 4;
    let mut linear = vec![0u8; pitch * desc.height as usize];
    for y in 0..desc.height {
        for x in 0..desc.width {
            let offset = usize::try_from(layout.offset(0, x, y, 0).unwrap()).unwrap();
            tiled[offset..offset + 4].copy_from_slice(&pixel(x, y));
        }
    }
    layout.detile(&tiled, 0, 0, &mut linear, pitch, 0).unwrap();
    for y in 0..desc.height {
        for x in 0..desc.width {
            let at = y as usize * pitch + x as usize * 4;
            assert_eq!(&linear[at..at + 4], &pixel(x, y));
        }
    }
    println!("detile passed for 2048x2048 RGBA8");
}

fn pixel(x: u32, y: u32) -> [u8; 4] {
    ((y << 16) | x).to_le_bytes()
}
