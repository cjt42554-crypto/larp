//! Independent fault injection at the pooled CreateHeap boundary.

use super::*;
use crate::hostmem::Pool as BudgetPool;
use std::cell::RefCell;
use std::collections::VecDeque;
use std::time::{Duration, Instant};
use windows::Win32::Foundation::E_OUTOFMEMORY;
use windows::Win32::Graphics::Direct3D::D3D_FEATURE_LEVEL_11_0;
use windows::Win32::Graphics::Dxgi::{
    CreateDXGIFactory1, DXGI_ADAPTER_FLAG_SOFTWARE, DXGI_ERROR_UNSUPPORTED, IDXGIAdapter1,
    IDXGIFactory4,
};
use windows::core::Error;

struct FaultPlan {
    pending: VecDeque<(Kind, HRESULT)>,
    injected: usize,
    driver: usize,
}

thread_local! {
    static FAULTS: RefCell<Option<FaultPlan>> = const { RefCell::new(None) };
}

fn arm(faults: &[(Kind, HRESULT)]) {
    FAULTS.with(|slot| {
        let previous = slot.replace(Some(FaultPlan {
            pending: faults.iter().copied().collect(),
            injected: 0,
            driver: 0,
        }));
        assert!(previous.is_none(), "trace active before test");
    });
}

fn totals() -> (usize, usize) {
    FAULTS.with(|slot| {
        let slot = slot.borrow();
        let trace = slot.as_ref().unwrap();
        (trace.injected, trace.driver)
    })
}

pub(super) fn create_heap(
    device: &ID3D12Device,
    kind: Kind,
    desc: &D3D12_HEAP_DESC,
    heap: &mut Option<ID3D12Heap>,
) -> windows::core::Result<()> {
    let plan = FAULTS.with(|slot| {
        let mut slot = slot.borrow_mut();
        let trace = slot.as_mut()?;
        assert_eq!(desc.SizeInBytes, HEAP);
        assert!(desc.SizeInBytes <= 128 << 20);
        let fault = if trace
            .pending
            .front()
            .is_some_and(|&(target, _)| target == kind)
        {
            trace.injected += 1;
            Some(trace.pending.pop_front().unwrap().1)
        } else {
            assert_eq!(
                trace.driver, 0,
                "scenario is limited to one real CreateHeap"
            );
            trace.driver += 1;
            None
        };
        Some((trace.injected + trace.driver, fault))
    });
    if let Some((attempt, Some(code))) = plan {
        println!(
            "HEAP attempt={attempt} kind={} bytes={} source=injected hr=0x{:08x}",
            kind as usize, desc.SizeInBytes, code.0 as u32
        );
        return Err(Error::from_hresult(code));
    }
    // SAFETY: The caller supplies the original valid request and output slot.
    let actual = unsafe { device.CreateHeap(desc, heap) };
    if let Some((attempt, None)) = plan {
        let code = actual.as_ref().err().map_or(0, |e| e.code().0 as u32);
        println!(
            "HEAP attempt={attempt} kind={} bytes={} source=driver hr=0x{code:08x} object={}",
            kind as usize,
            desc.SizeInBytes,
            heap.is_some()
        );
    }
    actual
}

fn device() -> ID3D12Device {
    let vendor = std::env::var("HEAP_FAULT_VENDOR").expect("hex DXGI vendor ID");
    let vendor = u32::from_str_radix(&vendor, 16).expect("hex DXGI vendor ID");
    // SAFETY: The DXGI factory, device request, and descriptor output use live interfaces.
    unsafe {
        let factory: IDXGIFactory4 = CreateDXGIFactory1().unwrap();
        let mut device: Option<ID3D12Device> = None;
        if vendor == 0x1414 {
            let warp: IDXGIAdapter1 = factory.EnumWarpAdapter().expect("WARP adapter");
            D3D12CreateDevice(&warp, D3D_FEATURE_LEVEL_11_0, &mut device).unwrap();
        } else {
            D3D12CreateDevice(None, D3D_FEATURE_LEVEL_11_0, &mut device).unwrap();
        }
        let device = device.unwrap();
        let adapter: IDXGIAdapter1 = factory.EnumAdapterByLuid(device.GetAdapterLuid()).unwrap();
        let desc = adapter.GetDesc1().unwrap();
        let software = desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE.0 as u32 != 0;
        assert_eq!(desc.VendorId, vendor);
        assert_eq!(software, vendor == 0x1414);
        println!(
            "DEVICE {:04x}:{:04x} software={software}",
            desc.VendorId, desc.DeviceId
        );
        device
    }
}

fn release_probe_pool(expected: usize) {
    let removed = pools()
        .each_mut()
        .map(|pool| std::mem::take(&mut pool.heaps));
    let mut released = 0;
    for (index, heaps) in removed.into_iter().enumerate() {
        let kind = if index == Kind::Card as usize {
            Kind::Card
        } else {
            Kind::Upload
        };
        for heap in heaps.into_iter().flatten() {
            assert!(
                heap.empty(),
                "drop all the probe allocations before teardown"
            );
            crate::hostmem::heap_of_pieces_gone(kind.place(), HEAP);
            drop(heap);
            released += 1;
        }
    }
    assert_eq!(released, expected);
    assert_eq!(counts()[3], 0);
    FAULTS.with(|slot| assert!(slot.take().unwrap().pending.is_empty()));
    println!("TEARDOWN released={released} held=0");
}

fn card_tiles(device: &ID3D12Device, bytes: u64) -> Option<Tiles> {
    tiles(device, Kind::Card, BudgetPool::Diagnostics, bytes)
}

fn upload_tile(device: &ID3D12Device) -> Option<Tiles> {
    tiles(device, Kind::Upload, BudgetPool::Diagnostics, STEP)
}

fn report(label: &str, start: Instant, present: bool) {
    let (injected, driver) = totals();
    println!(
        "CALL {label} elapsed_us={} present={present} injected={injected} driver={driver}",
        start.elapsed().as_micros()
    );
}

#[test]
#[ignore = "synthetic validation with one real D3D12 heap"]
fn injected_transient_oom_then_retry() {
    let expected = match std::env::var("HEAP_FAULT_EXPECT").unwrap().as_str() {
        "baseline" => false,
        "fixed" => true,
        _ => panic!("HEAP_FAULT_EXPECT must be baseline or fixed"),
    };
    let device = device();
    arm(&[
        (Kind::Card, E_OUTOFMEMORY),
        (Kind::Upload, DXGI_ERROR_UNSUPPORTED),
    ]);

    let start = Instant::now();
    let first = card_tiles(&device, STEP);
    let failed_at = Instant::now();
    report("initial_oom", start, first.is_some());
    assert!(first.is_none());
    assert_eq!(totals(), (1, 0));

    let too_soon = card_tiles(&device, STEP);
    report("immediate_card_retry", start, too_soon.is_some());
    assert!(too_soon.is_none());
    assert_eq!(totals(), (1, 0));

    let independent = upload_tile(&device);
    report("first_other_kind", start, independent.is_some());
    assert!(failed_at.elapsed() < Duration::from_secs(1));
    assert!(independent.is_none());
    assert_eq!(totals(), (2, 0));

    std::thread::sleep(Duration::from_millis(1100));
    let recovered = card_tiles(&device, STEP);
    report("eligible_card_retry", start, recovered.is_some());
    assert_eq!(recovered.is_some(), expected);
    assert_eq!(totals(), (2, usize::from(expected)));

    let unsupported = upload_tile(&device);
    report("eligible_other_kind_retry", start, unsupported.is_some());
    assert!(unsupported.is_none());
    assert_eq!(totals(), (2, usize::from(expected)));
    if let Some(first) = recovered {
        let another = card_tiles(&device, STEP).expect("fit in existing heap");
        assert_eq!(first.heap().as_raw(), another.heap().as_raw());
        assert_eq!((first.at(), another.at()), (0, STEP));
        report("existing_heap_fit", start, true);
        assert_eq!(totals(), (2, 1));
        let placed = buffer(
            &device,
            Kind::Card,
            BudgetPool::Diagnostics,
            STEP,
            D3D12_RESOURCE_STATE_COMMON,
            D3D12_RESOURCE_FLAG_NONE,
        )
        .expect("real placed buffer in the recovered heap");
        // SAFETY: The placed buffer is live.
        assert_eq!(unsafe { placed.GetDesc() }.Width, STEP);
        assert_eq!(counts()[3], 1);
        report("real_placed_buffer", start, true);
        assert_eq!(totals(), (2, 1));
        drop((placed, another, first));
    }
    release_probe_pool(usize::from(expected));
}

#[test]
#[ignore = "synthetic full-heap validation with one real D3D12 heap"]
fn existing_fit_survives_transient_oom() {
    let device = device();
    arm(&[]);
    let start = Instant::now();
    let mut fill: Vec<_> = (0..HEAP / MOST)
        .map(|_| card_tiles(&device, MOST).expect("piece from a single real heap"))
        .collect();
    assert_eq!(totals(), (0, 1));
    assert_eq!(counts()[3], 1);
    assert!(
        fill.iter()
            .all(|tile| tile.heap().as_raw() == fill[0].heap().as_raw())
    );
    report("one_heap_full", start, true);

    FAULTS.with(|slot| {
        slot.borrow_mut()
            .as_mut()
            .unwrap()
            .pending
            .push_back((Kind::Card, E_OUTOFMEMORY))
    });
    let missing = card_tiles(&device, STEP);
    let failed_at = Instant::now();
    report("oom_after_heap_full", start, missing.is_some());
    assert!(missing.is_none());
    assert_eq!(totals(), (1, 1));
    let last = fill.pop().unwrap();
    let offset = last.at();
    drop(last);

    let reused = card_tiles(&device, STEP).expect("existing free place during refusal");
    report("existing_fit_during_refusal", start, true);
    assert_eq!(reused.at(), offset);
    assert_eq!(reused.heap().as_raw(), fill[0].heap().as_raw());
    assert!(failed_at.elapsed() < Duration::from_secs(1));
    assert_eq!(totals(), (1, 1));
    drop((reused, fill));
    release_probe_pool(1);
}
