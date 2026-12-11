//! Controlled ordering at pooled CreateHeap, with real heap objects.
use super::*;
use std::cell::RefCell;
use std::sync::mpsc::{Receiver, SyncSender, sync_channel};
use std::thread::{Scope, ScopedJoinHandle, scope};
use windows::Win32::Foundation::E_OUTOFMEMORY;
use windows::Win32::Graphics::Direct3D::D3D_FEATURE_LEVEL_11_0;
use windows::Win32::Graphics::Dxgi::{CreateDXGIFactory1, DXGI_ADAPTER_FLAG_SOFTWARE, IDXGIAdapter1, IDXGIFactory4};

const CHANNEL_TIMEOUT: Duration = Duration::from_secs(30);

#[derive(Clone, Copy, Debug)]
enum Outcome {
    Heap,
    OutOfMemory,
}

struct Gate {
    entered: SyncSender<()>,
    finish: Receiver<()>,
}

struct Call {
    name: &'static str,
    clock: Instant,
    clock_reads: u8,
    create: Option<Outcome>,
    gate: Option<Gate>,
}

thread_local! {
    static CALL: RefCell<Option<Call>> = const { RefCell::new(None) };
}

pub(super) fn now() -> Instant {
    CALL.with(|slot| {
        let mut slot = slot.borrow_mut();
        let call = slot.as_mut().expect("the calling thread is in the fixture");
        assert!(call.clock_reads != 0, "{} read the clock", call.name);
        call.clock_reads -= 1;
        call.clock
    })
}

pub(super) fn create_heap(
    device: &ID3D12Device,
    kind: Kind,
    desc: &D3D12_HEAP_DESC,
    heap: &mut Option<ID3D12Heap>,
) -> windows::core::Result<()> {
    assert!(kind == Kind::Card);
    assert_eq!(desc.SizeInBytes, HEAP);
    let (name, outcome, gate) = CALL.with(|slot| {
        let mut slot = slot.borrow_mut();
        let call = slot.as_mut().unwrap();
        let outcome = call.create.take().unwrap_or_else(|| panic!("{} attempted growth", call.name));
        (call.name, outcome, call.gate.take())
    });
    println!("DRIVER begin {name} {outcome:?}");
    if let Some(gate) = gate {
        gate.entered.send(()).unwrap();
        gate.finish.recv_timeout(CHANNEL_TIMEOUT).unwrap();
    }
    let result = match outcome {
        Outcome::Heap => {
            // SAFETY: the original D3D12 allocator provided a valid heap descriptor and output slot.
            unsafe { device.CreateHeap(desc, heap) }
        }
        Outcome::OutOfMemory => Err(windows::core::Error::from_hresult(E_OUTOFMEMORY)),
    };
    let code = result.as_ref().err().map_or(0, |err| err.code().0 as u32);
    println!("DRIVER end {name} hr={code:08x} object={}", heap.is_some());
    result
}

fn lease(
    device: &ID3D12Device,
    name: &'static str,
    clock: Instant,
    clock_reads: u8,
    create: Option<Outcome>,
    gate: Option<Gate>,
) -> Option<Tiles> {
    CALL.with(|slot| assert!(slot.replace(Some(Call { name, clock, clock_reads, create, gate })).is_none()));
    let result = tiles(device, Kind::Card, crate::hostmem::Pool::Diagnostics, MOST);
    let pending = CALL.with(|slot| slot.take().unwrap());
    assert_eq!(pending.clock_reads, 0, "{name} missed a clock read");
    assert!(pending.create.is_none(), "{name} did not attempt growth");
    assert!(pending.gate.is_none());
    if let Some(piece) = &result {
        println!("LEASE {name} heap={} offset={}", piece.number, piece.at());
    } else {
        println!("LEASE {name} none");
    }
    result
}

fn deferred<'scope, 'env>(
    workers: &'scope Scope<'scope, 'env>,
    device: &'scope ID3D12Device,
    name: &'static str,
    clock: Instant,
    clock_reads: u8,
    outcome: Outcome,
) -> (SyncSender<()>, ScopedJoinHandle<'scope, Option<Tiles>>) {
    let (entered, arrived) = sync_channel(0);
    let (release, finish) = sync_channel(0);
    let worker = workers.spawn(move || lease(device, name, clock, clock_reads, Some(outcome), Some(Gate { entered, finish })));
    arrived.recv_timeout(CHANNEL_TIMEOUT).unwrap();
    (release, worker)
}

fn finish((release, worker): (SyncSender<()>, ScopedJoinHandle<'_, Option<Tiles>>)) -> Option<Tiles> {
    release.send(()).unwrap();
    worker.join().unwrap()
}

fn device() -> ID3D12Device {
    assert!(!crate::host::on_wine(), "expected native Windows");
    println!("NATIVE_WINDOWS true");
    let expected = std::env::var("HEAP_EPOCH_DEVICE").expect("DXGI PCI vendor:device");
    // SAFETY: the factory, adapter and descriptor output are live.
    unsafe {
        let factory: IDXGIFactory4 = CreateDXGIFactory1().unwrap();
        let mut device: Option<ID3D12Device> = None;
        let warp = expected == "1414:008c";
        if warp {
            let adapter: IDXGIAdapter1 = factory.EnumWarpAdapter().unwrap();
            D3D12CreateDevice(&adapter, D3D_FEATURE_LEVEL_11_0, &mut device).unwrap();
        } else {
            D3D12CreateDevice(None, D3D_FEATURE_LEVEL_11_0, &mut device).unwrap();
        }
        let device = device.unwrap();
        let adapter: IDXGIAdapter1 = factory.EnumAdapterByLuid(device.GetAdapterLuid()).unwrap();
        let desc = adapter.GetDesc1().unwrap();
        let actual = format!("{:04x}:{:04x}", desc.VendorId, desc.DeviceId);
        let software = desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE.0 as u32 != 0;
        assert_eq!(actual, expected);
        assert_eq!(software, warp);
        println!("DEVICE {actual} software={software}");
        device
    }
}

#[test]
#[ignore = "requires a real D3D12 adapter and an isolated process"]
fn concurrent_growth_reuses_the_freed_range() {
    let device = device();
    assert_eq!(counts()[3], 0);
    assert_eq!(HEAP_RETRY_DELAY, Duration::from_secs(1));
    let start = Instant::now();
    let first_due = start + HEAP_RETRY_DELAY;
    let second_due = first_due + HEAP_RETRY_DELAY;
    let before_due = second_due - Duration::from_millis(1);
    let seed = lease(&device, "seed", start, 0, Some(Outcome::Heap), None).unwrap();
    let seed_id = seed.heap().as_raw();
    let mut fill = vec![seed];
    for _ in 1..HEAP / MOST {
        let piece = lease(&device, "fill-seed", start, 0, None, None).unwrap();
        assert_eq!(piece.heap().as_raw(), seed_id);
        fill.push(piece);
    }

    scope(|workers| {
        let old_oom = deferred(workers, &device, "old-oom", before_due, 0, Outcome::OutOfMemory);
        let old_success = deferred(workers, &device, "old-success", before_due, 0, Outcome::Heap);
        assert!(lease(&device, "initial-oom", start, 1, Some(Outcome::OutOfMemory), None).is_none());
        assert!(lease(&device, "first-retry-oom", first_due, 2, Some(Outcome::OutOfMemory), None).is_none());
        assert!(finish(old_oom).is_none());
        assert!(matches!(pools()[Kind::Card as usize].creation, HeapCreation::Cooling(2, until) if until == second_due));
        println!("STATE cooling-2 due=2000ms");

        let freed = fill.pop().unwrap();
        let freed_at = freed.at();
        drop(freed);
        let reuse = |name, clock| {
            let device = &device;
            workers.spawn(move || lease(device, name, clock, 0, None, None))
                .join().unwrap().expect("the freed range is usable despite cooldown")
        };
        let piece = reuse("reuse-cooling", before_due);
        assert_eq!(piece.heap().as_raw(), seed_id);
        assert_eq!(piece.at(), freed_at);
        assert!(lease(&device, "one-ms-before-due", before_due, 1, None, None).is_none());
        let active = deferred(workers, &device, "active-retry", second_due, 1, Outcome::Heap);
        drop(piece);
        let piece = reuse("reuse-retrying", second_due);
        assert_eq!(piece.heap().as_raw(), seed_id);
        assert_eq!(piece.at(), freed_at);
        fill.push(piece);

        let stale_heap = finish(old_success).expect("old success still installs its heap");
        assert_ne!(stale_heap.heap().as_raw(), seed_id);
        let stale_id = stale_heap.heap().as_raw();
        let mut stale_fill = vec![stale_heap];
        for _ in 1..HEAP / MOST {
            let piece = lease(&device, "fill-old-success", second_due, 0, None, None).unwrap();
            assert_eq!(piece.heap().as_raw(), stale_id);
            stale_fill.push(piece);
        }
        assert!(matches!(pools()[Kind::Card as usize].creation, HeapCreation::Retrying(2)));
        assert!(lease(&device, "other-growth-while-retrying", second_due, 0, None, None).is_none());
        println!("STATE retrying-2");

        let recovered = finish(active).expect("the active attempt succeeded");
        assert_eq!(recovered.at(), 0);
        assert_ne!(recovered.heap().as_raw(), seed_id);
        assert_ne!(recovered.heap().as_raw(), stale_id);
        assert!(matches!(pools()[Kind::Card as usize].creation, HeapCreation::Ready(2)));
        println!("STATE ready-2");
        drop((stale_fill, recovered));
    });

    drop(fill);
    let remaining = std::mem::take(&mut pools()[Kind::Card as usize].heaps);
    assert_eq!(remaining.iter().flatten().count(), 1);
    for heap in remaining.into_iter().flatten() {
        assert!(heap.empty());
        crate::hostmem::heap_of_pieces_gone(Kind::Card.place(), HEAP);
        drop(heap);
    }
    assert_eq!(counts()[3], 0);
    println!("TEARDOWN held=0");
}
