// SPDX-License-Identifier: GPL-3.0-or-later
//! Synthetic GFX10 native-half readback through the production emitter.
//! This module is added to `emit::buffer_tests::gpu` in an isolated checkout.

use super::*;
use std::fmt::Write;
use std::path::Path;

const SENTINEL: u32 = 0x5a3c_a5c3;

#[derive(Clone, Copy)]
struct Case {
    input: [u16; 3],
    expected: [u16; 2],
}

#[derive(Clone, Copy)]
enum Op {
    Fma,
    Fmac,
    PackedFma,
}

impl Op {
    fn name(self) -> &'static str {
        match self {
            Self::Fma => "v_fma_f16",
            Self::Fmac => "v_fmac_f16",
            Self::PackedFma => "v_pk_fma_f16",
        }
    }

    fn packed(self) -> bool {
        matches!(self, Self::PackedFma)
    }
}

fn vop2(op: u8, dst: u8, a: u16, b: u8) -> u32 {
    u32::from(op) << 25 | u32::from(dst) << 17 | u32::from(b) << 9 | u32::from(a)
}

fn vop3(op: u16, dst: u8, a: u16, b: u16, c: u16) -> [u32; 2] {
    [
        0x35 << 26 | u32::from(op) << 16 | u32::from(dst),
        u32::from(a) | u32::from(b) << 9 | u32::from(c) << 18,
    ]
}

fn append_arithmetic(code: &mut Vec<u32>, op: Op, seed_high: bool) {
    if seed_high || matches!(op, Op::Fmac) {
        code.push(vop1(1, 0, vgpr(3)));
    }
    match op {
        Op::Fma => code.extend(vop3(0x34b, 0, vgpr(1), vgpr(2), vgpr(3))),
        Op::Fmac => code.push(vop2(0x36, 0, vgpr(1), 2)),
        Op::PackedFma => {
            let src = u32::from(vgpr(1)) | u32::from(vgpr(2)) << 9 | u32::from(vgpr(3)) << 18;
            // op_sel_hi selects the upper half of each packed operand.
            code.extend([0x33 << 26 | 0x0e << 16 | 1 << 14, src | 3 << 27]);
        }
    }
}

fn build_wave_shader<const LANES: usize>(arithmetic: Option<(Op, usize)>) -> HostShader {
    let mut code = vec![s_mov_b32(5, 128)]; // Extend the table pointer with a zero high dword.
    code.extend(s_load_dwordx4(8, 4));
    code.extend(vop3(0x365, 5, 193, 128, 128)); // v5 = mbcnt_lo(-1, 0).
    if LANES == 64 {
        code.extend(vop3(0x366, 5, 193, vgpr(5), 128)); // v5 = mbcnt_hi(-1, v5).
    }

    if let Some((op, rounding)) = arithmetic {
        let mode = [0, 3][rounding]; // RNE and RTZ in MODE[3:2].
        code.push(0xbfa4_0000 | mode << 2);

        // Root constants pack two different cases. Rotate their words by 16
        // in odd physical lanes, so arithmetic inputs vary inside the wave.
        code.push(vop2(0x1b, 6, 129, 5)); // v6 = v5 & 1.
        code.push(vop2(0x1a, 6, 132, 6)); // v6 <<= 4.
        for i in 0..3u8 {
            code.push(vop1(1, i + 1, sgpr(i)));
            let data = vgpr(i + 1);
            code.extend(vop3(0x14e, i + 1, data, data, vgpr(6))); // v_alignbit_b32.
        }
        append_arithmetic(&mut code, op, true);
    } else {
        code.push(vop1(1, 0, vgpr(5))); // A separate dispatch witnesses lane IDs.
    }

    code.push(vop2(0x1a, 7, 130, 5)); // Byte offset v7 = v5 * 4.
    let mut store = mubuf(0x1c, 0, 7, 8, false, 0);
    store[0] |= 1 << 12; // OFFEN: this lane's offset supplies the byte address.
    code.extend(store);
    code.push(S_ENDPGM);
    let native = NativeProgram {
        stage: HwStage::Cs,
        wave64: LANES == 64,
        vgprs: 8,
        layout: vec![
            RootParam {
                root: RootType::Constants,
                table_offset_dwords: 0,
                sgprs: 4,
                base_register: 0,
                user_data: 0,
                slot: 0,
            },
            RootParam {
                root: RootType::Table,
                table_offset_dwords: 0,
                sgprs: 1,
                base_register: 0,
                user_data: 4,
                slot: 1,
            },
        ],
        used: vec![UsedResource {
            kind: ResourceType::Uav,
            root: RootType::Table,
            table_offset_dwords: 0,
            lower_bound: 0,
            stride: 0,
            dwords: 4,
            user_data: 4,
            slot: 1,
        }],
        io: StageIo::Cs(ComputeIo {
            rsrc2: 5 << 1,
            threads: [LANES as u32, 1, 1],
        }),
        code: code.iter().flat_map(|word| word.to_le_bytes()).collect(),
    };
    let p = ir::build(&native.code, native.wave64, native.vgprs).expect("build GFX10 IR");
    let st = structure::structure(&p).expect("structure GFX10 IR");
    let res =
        resource::track(&p, &native.layout, native.stage, Some(&st)).expect("track resources");
    let io = io::raise(&p, &native).expect("raise compute inputs and outputs");
    let container = crate::dxbc::Container {
        digest: [0; 16],
        version: (0, 0),
        size: 0,
        parts: Vec::new(),
        raw: &[],
    };
    super::super::super::emit(&container, &native, &p, &st, &io, &res)
        .expect("emit production DXIL")
}

fn upload_fill(device: &ID3D12Device, bytes: u64, value: u32) -> ID3D12Resource {
    let upload = buffer(
        device,
        bytes,
        D3D12_HEAP_TYPE_UPLOAD,
        D3D12_RESOURCE_STATE_GENERIC_READ,
    );
    // SAFETY: The full upload is allocated, mapped for writing, then unmapped before GPU use.
    unsafe {
        let mut ptr = std::ptr::null_mut();
        upload.Map(0, None, Some(&mut ptr)).expect("map upload");
        std::slice::from_raw_parts_mut(ptr.cast::<u32>(), (bytes / 4) as usize).fill(value);
        upload.Unmap(0, None);
    }
    upload
}

fn dispatch_cases<const LANES: usize>(
    host: &Host,
    shader: &HostShader,
    pso: &ID3D12PipelineState,
    root: &ID3D12RootSignature,
    inputs: &[[u32; 4]],
) -> Vec<u32> {
    let device = &host.device;
    let row_bytes = (LANES * size_of::<u32>()) as u64;
    let target = buffer(
        device,
        row_bytes,
        D3D12_HEAP_TYPE_DEFAULT,
        D3D12_RESOURCE_STATE_COPY_DEST,
    );
    let readback = buffer(
        device,
        row_bytes * inputs.len() as u64,
        D3D12_HEAP_TYPE_READBACK,
        D3D12_RESOURCE_STATE_COPY_DEST,
    );
    let sentinel = upload_fill(device, row_bytes, SENTINEL);
    let zeros = upload_fill(device, 1 << 16, 0);
    assert!(
        shader.root_uavs.is_empty(),
        "expected the table UAV through the descriptor heap"
    );

    // SAFETY: D3D12 calls use valid setup and all resources outlive the fenced dispatch.
    unsafe {
        let queue: ID3D12CommandQueue = device
            .CreateCommandQueue(&D3D12_COMMAND_QUEUE_DESC {
                Type: D3D12_COMMAND_LIST_TYPE_DIRECT,
                ..Default::default()
            })
            .unwrap();
        let alloc: ID3D12CommandAllocator = device
            .CreateCommandAllocator(D3D12_COMMAND_LIST_TYPE_DIRECT)
            .unwrap();
        let list: ID3D12GraphicsCommandList = device
            .CreateCommandList(0, D3D12_COMMAND_LIST_TYPE_DIRECT, &alloc, None)
            .unwrap();
        let heap: ID3D12DescriptorHeap = device
            .CreateDescriptorHeap(&D3D12_DESCRIPTOR_HEAP_DESC {
                Type: D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV,
                NumDescriptors: 1,
                Flags: D3D12_DESCRIPTOR_HEAP_FLAG_SHADER_VISIBLE,
                NodeMask: 0,
            })
            .unwrap();
        let uav = D3D12_UNORDERED_ACCESS_VIEW_DESC {
            Format: DXGI_FORMAT_R32_TYPELESS,
            ViewDimension: D3D12_UAV_DIMENSION_BUFFER,
            Anonymous: D3D12_UNORDERED_ACCESS_VIEW_DESC_0 {
                Buffer: D3D12_BUFFER_UAV {
                    FirstElement: 0,
                    NumElements: LANES as u32,
                    Flags: D3D12_BUFFER_UAV_FLAG_RAW,
                    ..Default::default()
                },
            },
        };
        device.CreateUnorderedAccessView(
            &target,
            None,
            Some(&uav),
            heap.GetCPUDescriptorHandleForHeapStart(),
        );
        list.SetDescriptorHeaps(&[Some(heap.clone())]);
        list.SetComputeRootSignature(root);
        list.SetPipelineState(pso);

        let mut views: Vec<(u8, bool)> = shader
            .root_cbvs
            .iter()
            .map(|&slot| (slot, false))
            .chain(shader.root_srvs.iter().map(|&slot| (slot, true)))
            .collect();
        views.sort_unstable();
        views.dedup();
        let zero_va = zeros.GetGPUVirtualAddress();
        for (i, &(_, srv)) in views.iter().enumerate() {
            let param = (i + 1) as u32;
            if srv {
                list.SetComputeRootShaderResourceView(param, zero_va);
            } else {
                list.SetComputeRootConstantBufferView(param, zero_va);
            }
        }

        let mut user = vec![0u32; shader.user_data_dwords().max(1) as usize];
        for (i, input) in inputs.iter().enumerate() {
            for u in &shader.user_data {
                user[u.index as usize] = match (u.root, u.slot) {
                    (RootType::Constants, 0) => input[u.dword as usize],
                    (RootType::Table, 1) | (RootType::Other(crate::emit::USER_ZERO), 0) => 0,
                    other => panic!("unexpected user data {other:?}"),
                };
            }
            list.CopyBufferRegion(&target, 0, &sentinel, 0, row_bytes);
            list.ResourceBarrier(&[transition(
                &target,
                D3D12_RESOURCE_STATE_COPY_DEST,
                D3D12_RESOURCE_STATE_UNORDERED_ACCESS,
            )]);
            list.SetComputeRoot32BitConstants(0, user.len() as u32, user.as_ptr().cast(), 0);
            list.Dispatch(1, 1, 1);
            list.ResourceBarrier(&[transition(
                &target,
                D3D12_RESOURCE_STATE_UNORDERED_ACCESS,
                D3D12_RESOURCE_STATE_COPY_SOURCE,
            )]);
            list.CopyBufferRegion(&readback, row_bytes * i as u64, &target, 0, row_bytes);
            list.ResourceBarrier(&[transition(
                &target,
                D3D12_RESOURCE_STATE_COPY_SOURCE,
                D3D12_RESOURCE_STATE_COPY_DEST,
            )]);
        }
        list.Close().unwrap();
        queue.ExecuteCommandLists(&[Some(list.cast().unwrap())]);
        let fence: ID3D12Fence = device.CreateFence(0, D3D12_FENCE_FLAG_NONE).unwrap();
        queue.Signal(&fence, 1).unwrap();
        let start = std::time::Instant::now();
        while fence.GetCompletedValue() < 1 {
            device.GetDeviceRemovedReason().expect("device removed");
            assert!(
                start.elapsed().as_secs() < 60,
                "wave64 dispatches did not complete"
            );
            std::thread::yield_now();
        }
        let mut ptr = std::ptr::null_mut();
        readback
            .Map(0, None, Some(&mut ptr))
            .expect("map GPU readback");
        let results = std::slice::from_raw_parts(ptr.cast::<u32>(), LANES * inputs.len()).to_vec();
        readback.Unmap(0, None);
        results
    }
}

fn collect<const LANES: usize>(
    host: &Host,
    shader: &HostShader,
    inputs: &[[u32; 4]],
    dir: &Path,
    label: &str,
) -> Vec<u32> {
    std::fs::write(dir.join(format!("{label}.dxil")), &shader.dxil).expect("save DXIL");
    let (root, pso) = host
        .compute_pipeline(shader)
        .expect("wave64 D3D12 compute pipeline");
    let result: Vec<u32> = inputs
        .chunks(256)
        .flat_map(|chunk| dispatch_cases::<LANES>(host, shader, &pso, &root, chunk))
        .collect();
    assert_eq!(result.len(), inputs.len() * LANES);
    assert!(
        result.iter().all(|&word| word != SENTINEL),
        "wave64 had an unwritten or invalid output in {label}"
    );
    let raw: Vec<_> = result.iter().flat_map(|word| word.to_le_bytes()).collect();
    std::fs::write(dir.join(format!("{label}.bin")), raw).expect("save GPU readback");
    result
}

fn read_cases(path: &Path) -> Vec<Case> {
    std::fs::read_to_string(path)
        .expect("read FP16 case list")
        .lines()
        .filter(|line| !line.trim().is_empty() && !line.starts_with('#'))
        .map(|line| {
            let parsed: Vec<_> = line
                .split_whitespace()
                .map(|part| u16::from_str_radix(part, 16).expect("binary16 hex word"))
                .collect();
            let [a, b, c, rn, rz]: [u16; 5] = parsed.try_into().expect("a b c rne rtz");
            Case {
                input: [a, b, c],
                expected: [rn, rz],
            }
        })
        .collect()
}

fn is_nan(value: u16) -> bool {
    value & 0x7fff > 0x7c00
}

fn check_cells<const LANES: usize>(
    cases: &[Case],
    result: &[u32],
    op: Op,
    rounding: usize,
) -> ([usize; 3], [usize; 2], String) {
    let mut wrong = [0; 3]; // Low result, high result, preserved scalar high word.
    let mut nan_bits = [0; 2]; // Matched the NaN class with a different bit pattern.
    let mut detail = String::new();
    for (case_id, row) in result.chunks_exact(LANES).enumerate() {
        let partner = (case_id + cases.len() / 2) % cases.len();
        for (lane, &word) in row.iter().enumerate() {
            let (low, high) = if lane % 2 == 0 {
                (case_id, partner)
            } else {
                (partner, case_id)
            };
            let want_hi = if op.packed() {
                cases[high].expected[rounding]
            } else {
                cases[high].input[2]
            };
            let want = [cases[low].expected[rounding], want_hi];
            assert_ne!(u32::from(want[0]) | u32::from(want[1]) << 16, SENTINEL);
            let got = [word as u16, (word >> 16) as u16];
            for half in 0..2 {
                if got[half] == want[half] {
                    continue;
                }
                let arithmetic = half == 0 || op.packed();
                if arithmetic && is_nan(got[half]) && is_nan(want[half]) {
                    nan_bits[half] += 1;
                    continue;
                }
                let kind = if arithmetic { half } else { 2 };
                wrong[kind] += 1;
                if wrong[kind] <= 16 {
                    let i = if half == 0 { low } else { high };
                    let [a, b, c] = cases[i].input;
                    writeln!(
                        detail,
                        "{case_id}\t{lane}\t{kind}\t{i}\t{a:04x}\t{b:04x}\t{c:04x}\t{:04x}\t{:04x}",
                        want[half], got[half]
                    )
                    .unwrap();
                }
            }
        }
    }
    (wrong, nan_bits, detail)
}

fn check_uniform(host: &Host, cases: &[Case], out: &Path, wave64: bool) {
    let mut summary = String::from("opcode\tcases\tlow_mismatch\thigh_mismatch\n");
    for op in [Op::Fma, Op::Fmac, Op::PackedFma] {
        let mut words = Vec::new();
        append_arithmetic(&mut words, op, false);
        let shader = build_cs_with(&words, false, [1, 1, 1], wave64, true);
        let name = format!("{}-uniform-rne", op.name());
        std::fs::write(out.join(format!("{name}.dxil")), &shader.dxil).unwrap();
        let partner = |i| (i + cases.len() / 2) % cases.len();
        let inputs: Vec<[u32; 4]> = cases
            .iter()
            .enumerate()
            .map(|(i, low)| {
                let high = &cases[partner(i)];
                let [a, b, c] = std::array::from_fn(|j| {
                    u32::from(low.input[j])
                        | if op.packed() {
                            u32::from(high.input[j]) << 16
                        } else {
                            0
                        }
                });
                [a, b, c, 0]
            })
            .collect();
        let actual: Vec<_> = inputs
            .chunks(256)
            .flat_map(|batch| run(host, &shader, batch, None).unwrap())
            .collect();
        assert_eq!(actual.len(), cases.len());
        let mut mismatches = [0; 2];
        for (i, &word) in actual.iter().enumerate() {
            let wants = [
                cases[i].expected[0],
                if op.packed() {
                    cases[partner(i)].expected[0]
                } else {
                    0
                },
            ];
            let got = [word as u16, (word >> 16) as u16];
            for ((wrong, want), observed) in mismatches.iter_mut().zip(wants).zip(got) {
                *wrong += usize::from(want != observed && !(is_nan(want) && is_nan(observed)));
            }
        }
        let raw: Vec<_> = actual.iter().flat_map(|word| word.to_le_bytes()).collect();
        std::fs::write(out.join(format!("{name}.bin")), raw).unwrap();
        writeln!(
            summary,
            "{}\t{}\t{}\t{}",
            op.name(),
            cases.len(),
            mismatches[0],
            mismatches[1],
        )
        .unwrap();
        println!(
            "{name} arithmetic={} mismatch={mismatches:?}",
            cases.len() * if op.packed() { 2 } else { 1 },
        );
    }
    std::fs::write(out.join("uniform-comparison.tsv"), summary).unwrap();
}

#[test]
#[ignore = "needs a physical D3D12 SM 6.6 adapter with native half"]
fn physical_guest_half_fma() {
    match std::env::var("F16_GUEST_WAVE").unwrap().as_str() {
        "32" => check_physical_wave::<32>(),
        "64" => check_physical_wave::<64>(),
        _ => panic!("F16_GUEST_WAVE must be 32 or 64"),
    }
}

fn check_physical_wave<const LANES: usize>() {
    let out = std::env::var_os("WAVE64_OUTPUT").expect("WAVE64_OUTPUT path");
    let cases = std::env::var_os("WAVE64_CASES").expect("WAVE64_CASES path");
    let out = Path::new(&out);
    let cases = read_cases(Path::new(&cases));
    assert_eq!(cases.len(), 3305);
    std::fs::create_dir_all(out).expect("create output directory");

    let _guard = super::super::super::host::GPU_TEST_LOCK.lock().unwrap();
    let host = device(false).expect("SM 6.6 device");
    let luid = unsafe { host.device.GetAdapterLuid() };
    let adapter = unsafe {
        let factory: IDXGIFactory4 = CreateDXGIFactory2(DXGI_CREATE_FACTORY_FLAGS(0)).unwrap();
        factory
            .EnumAdapterByLuid::<IDXGIAdapter1>(luid)
            .unwrap()
            .GetDesc1()
            .unwrap()
    };
    let end = adapter
        .Description
        .iter()
        .position(|&c| c == 0)
        .unwrap_or(adapter.Description.len());
    println!(
        "device={:?} pci={:04x}:{:04x} flags={:#x} luid={:08x}:{:08x}",
        String::from_utf16_lossy(&adapter.Description[..end]),
        adapter.VendorId,
        adapter.DeviceId,
        adapter.Flags,
        luid.HighPart as u32,
        luid.LowPart
    );
    assert_eq!(adapter.Flags & 2, 0, "software adapter");
    let vendor = std::env::var("F16_GUEST_VENDOR").unwrap();
    assert_eq!(adapter.VendorId, u32::from_str_radix(&vendor, 16).unwrap());
    let mut waves = D3D12_FEATURE_DATA_D3D12_OPTIONS1::default();
    let mut native_half = D3D12_FEATURE_DATA_D3D12_OPTIONS4::default();
    unsafe {
        host.device
            .CheckFeatureSupport(
                D3D12_FEATURE_D3D12_OPTIONS1,
                (&raw mut waves).cast(),
                size_of_val(&waves) as u32,
            )
            .unwrap();
        host.device
            .CheckFeatureSupport(
                D3D12_FEATURE_D3D12_OPTIONS4,
                (&raw mut native_half).cast(),
                size_of_val(&native_half) as u32,
            )
            .unwrap();
    }
    println!(
        "dxgi_wave_ops={} native16={} requested={} wave_min={} wave_max={}",
        waves.WaveOps.as_bool(),
        native_half.Native16BitShaderOpsSupported.as_bool(),
        LANES,
        waves.WaveLaneCountMin,
        waves.WaveLaneCountMax
    );
    assert!(
        waves.WaveOps.as_bool()
            && (waves.WaveLaneCountMin..=waves.WaveLaneCountMax).contains(&(LANES as u32))
    );
    assert!(native_half.Native16BitShaderOpsSupported.as_bool());
    super::super::super::set_host_nvidia(adapter.VendorId == 0x10de);
    super::super::super::set_host_max_wave(waves.WaveLaneCountMax);
    super::super::super::set_host_uses_native_f16(true);

    if std::env::var_os("F16_GUEST_UNIFORM").is_some() {
        check_uniform(&host, &cases, out, LANES == 64);
        return;
    }

    let lane_control = collect::<LANES>(
        &host,
        &build_wave_shader::<LANES>(None),
        &[[0; 4]],
        out,
        "lane-control",
    );
    assert!(
        lane_control.into_iter().eq(0..LANES as u32),
        "wave lane control must store all lanes in order"
    );
    println!("lane-control read back 0..{} in order", LANES - 1);

    let inputs: Vec<[u32; 4]> = cases
        .iter()
        .enumerate()
        .map(|(i, low)| {
            let high = &cases[(i + cases.len() / 2) % cases.len()];
            let [a, b, c] =
                std::array::from_fn(|j| u32::from(low.input[j]) | u32::from(high.input[j]) << 16);
            [a, b, c, 0]
        })
        .collect();
    let mut summary = String::from(
        "opcode\trounding\tcases\tarithmetic_checks\tpreserved_checks\tlow_mismatch\thigh_mismatch\tpreserved_mismatch\tnan_bits_low\tnan_bits_high\n",
    );
    let rounds = if std::env::var_os("F16_GUEST_RTZ").is_some() {
        &["rne", "rtz"][..]
    } else {
        &["rne"][..]
    };
    for (rounding, name) in rounds.iter().enumerate() {
        for op in [Op::Fma, Op::Fmac, Op::PackedFma] {
            let label = format!("{}-{name}", op.name());
            let result = collect::<LANES>(
                &host,
                &build_wave_shader::<LANES>(Some((op, rounding))),
                &inputs,
                out,
                &label,
            );
            let (wrong, nan_bits, detail) = check_cells::<LANES>(&cases, &result, op, rounding);
            let arithmetic = result.len() * if op.packed() { 2 } else { 1 };
            let preserved = if op.packed() { 0 } else { result.len() };
            writeln!(
                summary,
                "{}\t{name}\t{}\t{arithmetic}\t{preserved}\t{}\t{}\t{}\t{}\t{}",
                op.name(),
                cases.len(),
                wrong[0],
                wrong[1],
                wrong[2],
                nan_bits[0],
                nan_bits[1]
            )
            .unwrap();
            println!(
                "{label} arithmetic={arithmetic} high-preserved={preserved} mismatch={wrong:?} NaN-bits-only={nan_bits:?}"
            );
            if !detail.is_empty() {
                std::fs::write(out.join(format!("{label}-first-mismatches.tsv")), detail).unwrap();
            }
        }
    }
    std::fs::write(out.join("comparison.tsv"), summary).unwrap();
}

#[test]
#[ignore = "emits synthetic compute shaders to WAVE64_OUTPUT"]
fn emit_guest_half_dxil() {
    let out = std::env::var_os("WAVE64_OUTPUT").expect("WAVE64_OUTPUT path");
    let out = Path::new(&out);
    std::fs::create_dir_all(out).expect("create DXIL output directory");
    let _guard = super::super::super::host::GPU_TEST_LOCK.lock().unwrap();
    // Match the previously measured device options while emitting only on CPU.
    super::super::super::set_host_nvidia(false);
    super::super::super::set_host_max_wave(64);
    super::super::super::set_host_uses_native_f16(true);
    let emit = |label: &str, arithmetic| {
        let shader = build_wave_shader::<64>(arithmetic);
        std::fs::write(out.join(format!("{label}.dxil")), &shader.dxil).expect("save DXIL");
        println!("{label}: {} bytes", shader.dxil.len());
    };
    emit("lane-control", None);
    for (rounding, name) in ["rne", "rtz"].into_iter().enumerate() {
        for op in [Op::Fma, Op::Fmac, Op::PackedFma] {
            emit(&format!("{}-{name}", op.name()), Some((op, rounding)));
        }
    }
}
