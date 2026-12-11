// SPDX-License-Identifier: GPL-3.0-or-later
//! Timed reuse of the actual D3D12 pool, with one heap and no GPU submissions.

use super::*;
use crate::hostmem::Pool as BudgetPool;
use std::hint::black_box;
use std::io::{self, BufRead, Write};
use std::time::Instant as Stopwatch;
use windows::Win32::Graphics::Direct3D::D3D_FEATURE_LEVEL_11_0;
use windows::Win32::Graphics::Dxgi::{
    CreateDXGIFactory1, DXGI_ADAPTER_FLAG_SOFTWARE, IDXGIAdapter1, IDXGIFactory4,
};

const KIND: Kind = Kind::Card;
const USAGE: BudgetPool = BudgetPool::RayTracing;

static CALLS: AtomicU64 = AtomicU64::new(0);

pub(super) fn count_native_creation() {
    // The scratch instrumentation reaches this only immediately before CreateHeap.
    CALLS.fetch_add(1, Ordering::Relaxed);
}

fn device() -> ID3D12Device {
    let id = std::env::var("HEAP_FIT_PCI").expect("pass the expected physical DXGI vendor:device");
    // SAFETY: Each call returns or operates on an initialized DXGI or D3D12 object.
    unsafe {
        let factory: IDXGIFactory4 = CreateDXGIFactory1().expect("DXGI factory");
        let mut device: Option<ID3D12Device> = None;
        D3D12CreateDevice(None, D3D_FEATURE_LEVEL_11_0, &mut device).expect("D3D12 device");
        let device = device.expect("D3D12 device result");
        let adapter: IDXGIAdapter1 = factory.EnumAdapterByLuid(device.GetAdapterLuid()).expect("physical device adapter");
        let desc = adapter.GetDesc1().expect("DXGI description");
        assert_eq!(desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE.0 as u32, 0);
        let live = format!("{:04x}:{:04x}", desc.VendorId, desc.DeviceId);
        assert_eq!(live, id);
        println!("HEAP_DEVICE\t{live}\t{}", desc.Flags);
        device
    }
}

fn used_heap() -> ID3D12Heap {
    let pools = pools();
    let pool = &pools[KIND as usize];
    assert_eq!(pool.heaps.len(), 1);
    pool.heaps[0].as_ref().expect("one real pooled heap").heap.clone()
}

fn tile(device: &ID3D12Device, size: u64) -> Tiles {
    tiles(device, KIND, USAGE, size).expect("valid small allocation must fit")
}

fn assert_identity(t: &Tiles, heap: &ID3D12Heap, at: u64) {
    assert_eq!(t.at(), at);
    assert_eq!(t.heap().as_raw(), heap.as_raw(), "the same native COM heap");
}

fn warm(device: &ID3D12Device, layout: &str, steps: u64) -> u128 {
    let old = CALLS.load(Ordering::Relaxed);
    let heap = used_heap();
    let held = if layout == "fragmented" {
        let first = tile(device, STEP);
        let gap = tile(device, STEP);
        let third = tile(device, STEP);
        assert_identity(&first, &heap, 0);
        assert_identity(&gap, &heap, STEP);
        assert_identity(&third, &heap, STEP * 2);
        drop(gap);
        Some((first, third))
    } else {
        None
    };
    let (size, at) = if held.is_some() { (STEP * 3, STEP * 3) } else { (STEP, 0) };
    assert_identity(&tile(device, size), &heap, at);
    let start = Stopwatch::now();
    for _ in 0..steps {
        drop(black_box(tile(device, black_box(size))));
    }
    let elapsed = start.elapsed().as_nanos();
    assert_identity(&tile(device, size), &heap, at);
    drop(held);
    assert_eq!(used_heap().as_raw(), heap.as_raw());
    assert_eq!(CALLS.load(Ordering::Relaxed), old);
    elapsed
}

fn discard_empty_spare() {
    let spare = {
        let mut pools = pools();
        let pool = &mut pools[KIND as usize];
        assert_eq!(pool.heaps.len(), 1);
        let spare = pool.heaps[0].take().expect("empty spare");
        assert!(spare.empty(), "every piece was returned to the spare");
        assert_eq!(spare.free.pieces, BTreeMap::from([(0, HEAP)]));
        spare
    };
    crate::hostmem::heap_of_pieces_gone(KIND.place(), HEAP);
    drop(spare);
}

fn grow(device: &ID3D12Device) -> u128 {
    // Reset only the empty spare before timing. This preserves live resources and leaves
    // the real allocator in ordinary Ready state for a controlled no-fit request.
    discard_empty_spare();
    let before = CALLS.load(Ordering::Relaxed);
    let start = Stopwatch::now();
    let first = black_box(tile(device, black_box(STEP)));
    let elapsed = start.elapsed().as_nanos();
    assert_eq!(CALLS.load(Ordering::Relaxed), before + 1);
    assert_identity(&first, &used_heap(), 0);
    drop(first);
    elapsed
}

#[test]
#[ignore = "requires one physical D3D12 device and stdin benchmark requests"]
fn healthy_heap_cost_worker() {
    let device = device();
    assert_eq!(counts()[3], 0);
    let first = tile(&device, STEP);
    // SAFETY: A live successful CreateHeap provides the descriptor.
    let desc = unsafe { first.heap().GetDesc() };
    assert_eq!(desc.SizeInBytes, 128 << 20);
    assert_eq!(desc.Flags, D3D12_HEAP_FLAG_ALLOW_ONLY_BUFFERS);
    assert_eq!(first.at(), 0);
    drop(first);
    assert_eq!(counts()[3], 1);
    assert_eq!(CALLS.load(Ordering::Relaxed), 1);
    println!("HEAP_READY\t{}", desc.SizeInBytes);
    io::stdout().flush().unwrap();
    for line in io::stdin().lock().lines() {
        let line = line.unwrap();
        let (layout, steps) = line.split_once('\t').expect("mode<TAB>iterations");
        let steps: u64 = steps.parse().unwrap();
        let before = CALLS.load(Ordering::Relaxed);
        let elapsed = match layout {
            "empty-fit" | "fragmented" => {
                assert!(steps > 0);
                warm(&device, layout, steps)
            }
            "grow" => {
                assert_eq!(steps, 1);
                grow(&device)
            }
            "exit" => break,
            _ => panic!("unknown dataset {layout}"),
        };
        let delta = CALLS.load(Ordering::Relaxed) - before;
        println!("HEAP_SAMPLE\t{layout}\t{steps}\t{elapsed}\t{delta}");
        io::stdout().flush().unwrap();
    }
    println!("HEAP_END\t{}\t{}", CALLS.load(Ordering::Relaxed), counts()[3]);
}
