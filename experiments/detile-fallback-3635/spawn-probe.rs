use std::cell::RefCell;
use std::io;
use std::sync::Arc;
use std::sync::atomic::{AtomicUsize, Ordering};
use std::thread::{self, Scope, ThreadId};

use super::{DETILE_HELPERS, DETILE_HELPERS_BUSY, Desc, Dimension, Layout, Swizzle};

thread_local! {
    static ACTIVE: RefCell<Option<Arc<Probe>>> = const { RefCell::new(None) };
}

struct ActiveProbe;

impl Drop for ActiveProbe {
    fn drop(&mut self) {
        ACTIVE.with(|active| drop(active.take()));
    }
}

pub(super) struct Probe {
    fail_at: Option<usize>,
    inline_from: usize,
    caller: ThreadId,
    attempts: AtomicUsize,
    completed: Vec<AtomicUsize>,
}

pub(super) fn current() -> Option<Arc<Probe>> {
    ACTIVE.with(|active| active.borrow().clone())
}

pub(super) fn available_threads(probe: Option<&Probe>) -> usize {
    if probe.is_some() {
        DETILE_HELPERS + 1
    } else {
        thread::available_parallelism().map_or(1, |cpus| cpus.get())
    }
}

pub(super) fn try_spawn<'scope>(
    probe: Option<&Probe>,
    scope: &'scope Scope<'scope, '_>,
    run: impl FnOnce() + Send + 'scope,
) -> io::Result<()> {
    if let Some(probe) = probe {
        let attempt = probe.attempts.fetch_add(1, Ordering::Relaxed) + 1;
        if probe.fail_at == Some(attempt) {
            return Err(io::ErrorKind::WouldBlock.into());
        }
    }
    thread::Builder::new().spawn_scoped(scope, run).map(|_| ())
}

impl Probe {
    pub(super) fn before(&self, unit: usize) {
        let on_caller = self.caller == thread::current().id();
        assert_eq!(on_caller, unit >= self.inline_from, "unit {unit}");
        if on_caller && let Some(fail_at) = self.fail_at {
            assert_eq!(self.attempts.load(Ordering::Relaxed), fail_at);
            assert_eq!(DETILE_HELPERS_BUSY.load(Ordering::Relaxed), 0);
            assert!(
                self.completed[..self.inline_from]
                    .iter()
                    .all(|row| row.load(Ordering::Relaxed) == 1),
                "the helper bands must finish before the caller resumes",
            );
        }
    }

    pub(super) fn after(&self, unit: usize) {
        assert_eq!(self.completed[unit].fetch_add(1, Ordering::Relaxed), 0, "unit {unit}");
    }
}

fn check_refused_spawn(fail_at: usize) {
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
    let mut tiled = vec![0u8; usize::try_from(layout.size).unwrap()];
    let row_bytes = desc.width as usize * 4;
    let row_pitch = row_bytes + 19;
    let need = (desc.height as usize - 1) * row_pitch + row_bytes;
    let units = desc.height.div_ceil(layout.block[1]) as usize;
    assert_eq!(units, 16);
    for y in 0..desc.height {
        for x in 0..desc.width {
            let off = usize::try_from(layout.offset(0, x, y, 0).unwrap()).unwrap();
            tiled[off..off + 4].copy_from_slice(&pixel(x, y));
        }
    }
    for fail_at in [Some(fail_at), None] {
        let per_band = units.div_ceil(DETILE_HELPERS + 1);
        let inline_from = fail_at.map_or(DETILE_HELPERS, |i| i - 1) * per_band;
        let probe = Arc::new(Probe {
            fail_at,
            inline_from,
            caller: thread::current().id(),
            attempts: AtomicUsize::new(0),
            completed: (0..units).map(|_| AtomicUsize::new(0)).collect(),
        });
        let mut linear = vec![0x5Au8; need];
        {
            ACTIVE.with(|active| assert!(active.replace(Some(probe.clone())).is_none()));
            let _active_probe = ActiveProbe;
            layout.detile(&tiled, 0, 0, &mut linear, row_pitch, 0).unwrap();
        }
        assert_eq!(probe.attempts.load(Ordering::Relaxed), fail_at.unwrap_or(DETILE_HELPERS));
        assert_eq!(DETILE_HELPERS_BUSY.load(Ordering::Relaxed), 0);
        assert!(probe.completed.iter().all(|row| row.load(Ordering::Relaxed) == 1));
        for (y, row) in linear.chunks(row_pitch).enumerate() {
            let (pixels, padding) = row.split_at(row_bytes);
            for (x, px) in pixels.as_chunks::<4>().0.iter().enumerate() {
                assert_eq!(px, &pixel(x as u32, y as u32));
            }
            assert!(padding.iter().all(|&byte| byte == 0x5A));
        }
    }
}

fn pixel(x: u32, y: u32) -> [u8; 4] {
    ((y << 16) | x).to_le_bytes()
}

#[test]
fn first_spawn_returns_err() {
    check_refused_spawn(1);
}

#[test]
fn second_spawn_returns_err() {
    check_refused_spawn(2);
}

#[test]
fn third_spawn_returns_err() {
    check_refused_spawn(3);
}
