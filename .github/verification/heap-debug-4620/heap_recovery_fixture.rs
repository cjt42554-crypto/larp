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

fn enable_debug_layer() -> bool {
    if std::env::var_os("HEAP_D3D12_DEBUG").is_none() {
        return false;
    }
    let mut debug: Option<ID3D12Debug> = None;
    // SAFETY: The output slot is live and the call precedes device creation.
    unsafe {
        if let Err(error) = D3D12GetDebugInterface(&mut debug) {
            println!(
                "D3D12_DEBUG_LAYER unavailable hr=0x{:08x}",
                error.code().0 as u32
            );
            return false;
        }
        debug.expect("D3D12 Debug Layer interface").EnableDebugLayer();
    }
    println!("D3D12_DEBUG_LAYER enabled");
    true
}

struct DebugQueue {
    queue: ID3D12InfoQueue,
    denied_before: u64,
    discarded_before: u64,
}

fn report_startup_storage_filter(queue: &ID3D12InfoQueue) {
    // SAFETY: The retained queue is live. The filter and its lists are read
    // from the aligned buffer filled by the API and before it is dropped.
    unsafe {
        let mut size = 0;
        queue.GetStorageFilter(None, &mut size).unwrap();
        assert!(size >= std::mem::size_of::<D3D12_INFO_QUEUE_FILTER>());
        let mut storage = vec![0_usize; size.div_ceil(std::mem::size_of::<usize>())];
        let filter = storage.as_mut_ptr().cast::<D3D12_INFO_QUEUE_FILTER>();
        queue.GetStorageFilter(Some(filter), &mut size).unwrap();
        let filter = &*filter;
        let read_severities = |list: &D3D12_INFO_QUEUE_FILTER_DESC| match list.NumSeverities {
            0 => &[][..],
            n => std::slice::from_raw_parts(list.pSeverityList, n as usize),
        };
        let allow = read_severities(&filter.AllowList);
        let deny = read_severities(&filter.DenyList);
        let high_severities = [
            D3D12_MESSAGE_SEVERITY_CORRUPTION,
            D3D12_MESSAGE_SEVERITY_ERROR,
            D3D12_MESSAGE_SEVERITY_WARNING,
        ];
        let covers_warnings_and_errors = filter.AllowList.NumCategories == 0
            && filter.AllowList.NumIDs == 0
            && filter.DenyList.NumCategories == 0
            && filter.DenyList.NumIDs == 0
            && (allow.is_empty() || high_severities.iter().all(|level| allow.contains(level)))
            && deny.iter().all(|level| {
                *level == D3D12_MESSAGE_SEVERITY_INFO || *level == D3D12_MESSAGE_SEVERITY_MESSAGE
            });
        println!(
            "D3D12_DEBUG_FILTER phase=startup covers_warnings_and_errors={covers_warnings_and_errors} allow_severities={allow:?} deny_severities={deny:?} allow_categories={} allow_ids={} deny_categories={} deny_ids={}",
            filter.AllowList.NumCategories,
            filter.AllowList.NumIDs,
            filter.DenyList.NumCategories,
            filter.DenyList.NumIDs,
        );
    }
}

fn start_debug_queue(device: &ID3D12Device) -> DebugQueue {
    let queue: ID3D12InfoQueue = device.cast().expect("D3D12 InfoQueue");
    report_startup_storage_filter(&queue);
    // SAFETY: These operations act on a live per-device InfoQueue. The empty
    // retrieval filter exposes all stored startup messages. The empty storage
    // filter then retains all messages generated during the fixture.
    unsafe {
        queue.PushEmptyRetrievalFilter().unwrap();
        report_debug_queue("startup", &queue, 0, 0);
        queue.ClearStoredMessages();
        queue.PushEmptyStorageFilter().unwrap();
        DebugQueue {
            denied_before: queue.GetNumMessagesDeniedByStorageFilter(),
            discarded_before: queue.GetNumMessagesDiscardedByMessageCountLimit(),
            queue,
        }
    }
}

fn report_debug_queue(phase: &str, queue: &ID3D12InfoQueue, denied_before: u64, discarded_before: u64) {
    let names = ["CORRUPTION", "ERROR", "WARNING", "INFO", "MESSAGE", "UNKNOWN"];
    let mut counts = [0_u64; 6];
    // SAFETY: The retained queue is live. Each call fills the byte count or
    // an aligned buffer of at least that size, and the message is read before
    // that buffer is dropped.
    unsafe {
        let stored = queue.GetNumStoredMessages();
        let retrievable = queue.GetNumStoredMessagesAllowedByRetrievalFilter();
        for index in 0..retrievable {
            let mut size = 0;
            queue.GetMessage(index, None, &mut size).unwrap();
            assert!(size >= std::mem::size_of::<D3D12_MESSAGE>());
            let mut storage = vec![0_usize; size.div_ceil(std::mem::size_of::<usize>())];
            let message = storage.as_mut_ptr().cast::<D3D12_MESSAGE>();
            queue.GetMessage(index, Some(message), &mut size).unwrap();
            let message = &*message;
            let severity = usize::try_from(message.Severity.0).unwrap_or(5).min(5);
            counts[severity] += 1;
            let description = if message.DescriptionByteLength == 0 {
                std::borrow::Cow::Borrowed("")
            } else {
                String::from_utf8_lossy(std::slice::from_raw_parts(
                    message.pDescription,
                    message.DescriptionByteLength,
                ))
            };
            println!(
                "D3D12_DEBUG_MESSAGE phase={phase} severity={} id={} {:?}",
                names[severity],
                message.ID.0,
                description.trim_end_matches('\0')
            );
        }
        let denied_total = queue.GetNumMessagesDeniedByStorageFilter();
        let discarded_total = queue.GetNumMessagesDiscardedByMessageCountLimit();
        let denied = denied_total.checked_sub(denied_before).unwrap();
        let discarded = discarded_total.checked_sub(discarded_before).unwrap();
        println!(
            "D3D12_DEBUG_COUNTS phase={phase} corruption={} error={} warning={} info={} message={} unknown={} stored={stored} retrievable={retrievable} denied={denied} discarded={discarded} denied_total={denied_total} discarded_total={discarded_total}",
            counts[0], counts[1], counts[2], counts[3], counts[4], counts[5],
        );
    }
}

fn report_fixture_debug_queue(capture: Option<DebugQueue>) {
    if let Some(capture) = capture {
        report_debug_queue(
            "fixture",
            &capture.queue,
            capture.denied_before,
            capture.discarded_before,
        );
    }
}

fn device() -> (ID3D12Device, Option<DebugQueue>) {
    let vendor = std::env::var("HEAP_FAULT_VENDOR").expect("hex DXGI vendor ID");
    let vendor = u32::from_str_radix(&vendor, 16).expect("hex DXGI vendor ID");
    let debug = enable_debug_layer();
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
        let queue = debug.then(|| start_debug_queue(&device));
        (device, queue)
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

fn placed_buffer(device: &ID3D12Device) -> ID3D12Resource {
    println!("PLACED_BEGIN bytes={STEP}");
    let placed = buffer(
        device,
        Kind::Card,
        BudgetPool::Diagnostics,
        STEP,
        D3D12_RESOURCE_STATE_COMMON,
        D3D12_RESOURCE_FLAG_NONE,
    )
    .expect("real placed buffer in the existing heap");
    // SAFETY: The placed buffer is live.
    assert_eq!(unsafe { placed.GetDesc() }.Width, STEP);
    assert_eq!(counts()[3], 1);
    println!("PLACED_END bytes={STEP}");
    placed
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
    let (device, queue) = device();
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
        let placed = placed_buffer(&device);
        report("real_placed_buffer", start, true);
        assert_eq!(totals(), (2, 1));
        drop((placed, another, first));
    }
    release_probe_pool(usize::from(expected));
    report_fixture_debug_queue(queue);
}

#[test]
#[ignore = "synthetic full-heap validation with one real D3D12 heap"]
fn existing_fit_survives_transient_oom() {
    let (device, queue) = device();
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
    report_fixture_debug_queue(queue);
}

#[test]
#[ignore = "healthy placed-buffer control with one real D3D12 heap"]
fn healthy_placed_buffer_control() {
    let (device, queue) = device();
    arm(&[]);
    let start = Instant::now();
    let first = card_tiles(&device, STEP).expect("first piece in one real heap");
    let second = card_tiles(&device, STEP).expect("second piece in the same heap");
    assert_eq!(first.heap().as_raw(), second.heap().as_raw());
    assert_eq!((first.at(), second.at()), (0, STEP));
    report("existing_heap_fit", start, true);
    let placed = placed_buffer(&device);
    assert_eq!(totals(), (0, 1));
    report("real_placed_buffer", start, true);
    drop((placed, second, first));
    release_probe_pool(1);
    report_fixture_debug_queue(queue);
}
