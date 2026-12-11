// SPDX-License-Identifier: GPL-3.0-or-later

use super::*;
use crate::draw::State;
use crate::fp16_wave_capture::fixture_reports;
use crate::object::This;

const PAGE_WORDS: usize = 16_384;
const SENTINEL: u32 = 0x5a3c_a5c3;

#[repr(align(65536))]
struct Page([u32; PAGE_WORDS]);

struct Output(Box<Page>);

impl Output {
    fn new() -> Self {
        let result = Self(Box::new(Page([SENTINEL; PAGE_WORDS])));
        let address = result.address();
        crate::shadow::register(address as usize, address, PAGE_WORDS as u64 * 4);
        result
    }

    fn address(&self) -> u64 {
        self.0.0.as_ptr() as u64
    }

    fn check(&self, groups: u32, expected: u32) {
        let (written, untouched) = self.0.0.split_at(groups as usize);
        assert!(written.iter().all(|&x| x == expected), "arithmetic output {:?}, expected {expected:#x}",
            &written[..written.len().min(8)]);
        assert!(untouched.iter().all(|&x| x == SENTINEL), "wrote beyond the expected groups");
    }
}

impl Drop for Output {
    fn drop(&mut self) {
        let address = self.address();
        crate::shadow::unregister(address as usize, address);
    }
}

struct Pipeline(This);

impl Pipeline {
    fn new(name: &str) -> Self {
        let dir = std::path::PathBuf::from(std::env::var_os("FP16_RUNTIME_FIXTURES").unwrap());
        let data = std::fs::read(dir.join(format!("{name}.cdxil"))).unwrap();
        Self(crate::pipeline::fp16_fixture_create(&data))
    }
}

impl Drop for Pipeline {
    fn drop(&mut self) {
        crate::pipeline::fp16_fixture_release(self.0);
    }
}

fn checked_host() -> &'static Host {
    larp_core::logging::init();
    crate::shader_replace::open().expect("test starts with replacements disabled");
    let host = crate::host::host().expect("ordinary larp-gpu adapter");
    let adapter = unsafe { host.adapter.as_ref().unwrap().GetDesc1() }.unwrap();
    let expected = std::env::var("FP16_RUNTIME_PCI").unwrap();
    let device = format!("{:04x}:{:04x}", adapter.VendorId, adapter.DeviceId);
    assert_eq!(device, expected);
    assert_eq!(adapter.Flags & 2, 0);
    println!("DEVICE pci={device}");
    host
}

fn record(host: &Host, pipeline: &Pipeline, heap: &crate::descriptor::Heap, output: &Output, groups: u32, addend: u32) -> (HostList, Box<State>) {
    let mut list = host.new_list().unwrap();
    list.mark_title();
    let mut state = Box::<State>::default();
    state.set_pipeline(pipeline.0);
    state.set_heaps(&[std::ptr::from_ref(heap).cast()]);
    let addr = output.address();
    assert!(addr < 1 << 40, "output must be in guest address range");
    state.set_view(true, 1, addr, (PAGE_WORDS * 4) as u64);
    state.set_constants(true, 0, &[addr as u32, (addr >> 32) as u32, 0x3c00, addend], 0);
    state.mark_used();
    state.dispatch(&list, groups, 1, 1, false);
    list.close();
    (list, state)
}

fn assert_window(reports: &[crate::fp16_wave_capture::FixtureReport], index: usize, list: u64, offset: u32, hits: u32, visits: u32) {
    let report = reports.iter().find(|r| (r.index, r.list) == (index, list)).expect("expected program/list record");
    let hist = report.result.as_ref().unwrap();
    assert_eq!(hist.len(), 1);
    let (&[site, width, active, actual], &waves) = hist.first_key_value().unwrap();
    assert_eq!([site, active, actual, waves], [((index as u32) << 28) | offset, 1, hits, visits]);
    assert!(matches!(width, 32 | 64));
    println!("WINDOW index={index} list={list} offset={offset:#x} width={width} active={active} hits={hits} waves={waves}");
}

#[test]
#[ignore = "requires a physical SM6.6 adapter and the authored fixture allowlist"]
fn normal_compute_late_submission_keeps_two_windows_isolated() {
    assert!(late(), "exercise the asynchronous submission path");
    let host = checked_host();
    let heap = crate::descriptor::test_view_heap();
    let a_out = Output::new();
    let b_out = Output::new();
    let a = Pipeline::new("first");
    let b = Pipeline::new("second");
    let (a_list, a_state) = record(host, &a, &heap, &a_out, 1, 0x1000);
    let (b_list, b_state) = record(host, &b, &heap, &b_out, 1, 0x1100);
    let [a_id, b_id] = [a_list.id(), b_list.id()];
    assert_ne!(a_id, b_id);

    // A test-owned queue gate deterministically holds both lists in flight.
    let gate: ID3D12Fence = unsafe { host.device.CreateFence(0, D3D12_FENCE_FLAG_NONE) }.unwrap();
    host.with_queue(crate::queues::GRAPHICS, |q| unsafe { q.Wait(&gate, 1) }).unwrap();
    host.execute_late(
        vec![
            crate::list::fp16_fixture_detached(a_list, *a_state),
            crate::list::fp16_fixture_detached(b_list, *b_state),
        ],
        vec![0, 1],
        crate::queues::GRAPHICS,
        [0; 2],
    );
    let in_flight = flying();
    let premature = fixture_reports().len();
    unsafe { gate.Signal(1) }.unwrap();
    settle_for_fence();
    assert!(in_flight, "both lists must be accepted before the gate opens");
    assert_eq!(premature, 0, "a pre-fence report");
    a_out.check(1, 0x3c00);
    b_out.check(1, 0x3c01);
    let reports = fixture_reports();
    assert_eq!(reports.len(), 2);
    assert_window(&reports, 0, a_id, 32, 1, 1);
    assert_window(&reports, 1, b_id, 36, 0, 1);
    println!("LATE two fenced windows, distinct outputs and counts");
}

#[test]
#[ignore = "requires a physical SM6.6 adapter and the authored fixture allowlist"]
fn normal_compute_sync_histogram_scaling_and_fallback() {
    let host = checked_host();
    let heap = crate::descriptor::test_view_heap();
    let out = Output::new();
    let first = Pipeline::new("first");
    let (list, _state) = record(host, &first, &heap, &out, 1, 0x1000);
    let id = list.id();
    host.execute(&[&list]);
    assert_eq!(fixture_reports().len(), 1, "capture outcomes: {:?}", fixture_reports());
    out.check(1, 0x3c00);
    host.execute(&[&list]);
    out.check(1, 0x3c00);
    assert_eq!(fixture_reports().len(), 1);
    assert_window(&fixture_reports(), 0, id, 32, 1, 1);

    for (index, program, groups, offset, addend, hits, expected) in [
        (2, "overflow", 4097, 40, 0x1000, 1, 0x3c00),
        (1, "second", 12_289, 36, 0x1100, 0, 0x3c01),
    ] {
        let pipeline = Pipeline::new(program);
        let out = Output::new();
        let (list, _state) = record(host, &pipeline, &heap, &out, groups, addend);
        host.execute(&[&list]);
        out.check(groups, expected);
        assert_window(&fixture_reports(), index, list.id(), offset, hits, groups);
    }

    let plain = Pipeline::new("plain");
    let out = Output::new();
    let (list, _state) = record(host, &plain, &heap, &out, 1, 0x1100);
    host.execute(&[&list]);
    out.check(1, 0x3c00);
    let reports = fixture_reports();
    assert_eq!(reports.len(), 4);
    assert_eq!(reports[3].result, Err("no eligible FP16 site in this shader form"));
    assert_eq!(reports[3].list, list.id());
    println!("SYNC exact replay once, 4097 and 12289 visits retained, fallback dispatched");
}

#[test]
#[ignore = "requires a physical SM6.6 adapter and a preloaded diagnostic bucket"]
fn normal_compute_rejects_wrapped_histogram() {
    let host = checked_host();
    let heap = crate::descriptor::test_view_heap();
    let out = Output::new();
    let first = Pipeline::new("first");
    let (list, _state) = record(host, &first, &heap, &out, 1, 0x1000);
    host.execute(&[&list]);
    out.check(1, 0x3c00);
    let reports = fixture_reports();
    assert_eq!(reports.len(), 1);
    assert_eq!(reports[0].index, 0);
    assert_eq!(reports[0].list, list.id());
    assert_eq!(reports[0].result, Err("FP16 wave histogram counter overflow"));
    println!("WRAP preloaded bucket reached u32 wrap; entire window rejected");
}
