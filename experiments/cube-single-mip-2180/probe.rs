// SPDX-License-Identifier: GPL-3.0-or-later
//! Identify which mip is selected through legal single- and multi-mip cube views.

use super::*;

const SIDES: u32 = 6;
const WIDTH: u32 = 8;
const ROW_PITCH: u32 = 256;
const SUBRESOURCE_BYTES: u64 = (ROW_PITCH * WIDTH) as u64;

#[derive(Clone, Copy)]
pub(super) struct CubeView {
    resource_mips: u32,
    first: u32,
    count: u32,
}

fn color(face: u32, mip: u32) -> u32 {
    (((mip + 1) * 16 + face) as f32).to_bits()
}

/// Fill the resource and create a legal cube SRV covering exactly the specified mips.
pub(super) fn bind_cube(
    device: &ID3D12Device,
    list: &ID3D12GraphicsCommandList,
    handle: D3D12_CPU_DESCRIPTOR_HANDLE,
    CubeView { resource_mips, first, count }: CubeView,
) -> Result<[ID3D12Resource; 2], String> {
    assert!(count > 0 && first + count <= resource_mips && resource_mips <= 3);
    let desc = D3D12_RESOURCE_DESC {
        Dimension: D3D12_RESOURCE_DIMENSION_TEXTURE2D,
        Width: WIDTH.into(),
        Height: WIDTH,
        DepthOrArraySize: SIDES as u16,
        MipLevels: resource_mips as u16,
        Format: DXGI_FORMAT_R32_FLOAT,
        SampleDesc: DXGI_SAMPLE_DESC { Count: 1, Quality: 0 },
        ..Default::default()
    };
    let heap = D3D12_HEAP_PROPERTIES { Type: D3D12_HEAP_TYPE_DEFAULT, ..Default::default() };
    let upload = buffer(device, SUBRESOURCE_BYTES * u64::from(SIDES * resource_mips),
                        D3D12_HEAP_TYPE_UPLOAD, D3D12_RESOURCE_STATE_GENERIC_READ);
    // SAFETY: dimensions and subresource ranges match the owned resources. Each pitch is
    // 256 bytes, the offsets are 2048-byte aligned, and the caller holds both until its fence.
    unsafe {
        let mut texture: Option<ID3D12Resource> = None;
        device.CreateCommittedResource(&heap, D3D12_HEAP_FLAG_NONE, &desc,
            D3D12_RESOURCE_STATE_COPY_DEST, None, &mut texture).map_err(|e| e.to_string())?;
        let texture = texture.ok_or("the cube allocation")?;
        let mut p = std::ptr::null_mut();
        upload.Map(0, None, Some(&mut p)).map_err(|e| e.to_string())?;
        for face in 0..SIDES {
            for mip in 0..resource_mips {
                let subresource = mip + face * resource_mips;
                let offset = SUBRESOURCE_BYTES * u64::from(subresource);
                let width = WIDTH >> mip;
                for y in 0..width {
                    let row = p.cast::<u8>().add(offset as usize + (y * ROW_PITCH) as usize).cast::<u32>();
                    for x in 0..width {
                        row.add(x as usize).write(color(face, mip));
                    }
                }
                let source = D3D12_TEXTURE_COPY_LOCATION {
                    pResource: std::mem::transmute_copy(&upload),
                    Type: D3D12_TEXTURE_COPY_TYPE_PLACED_FOOTPRINT,
                    Anonymous: D3D12_TEXTURE_COPY_LOCATION_0 {
                        PlacedFootprint: D3D12_PLACED_SUBRESOURCE_FOOTPRINT {
                            Offset: offset,
                            Footprint: D3D12_SUBRESOURCE_FOOTPRINT {
                                Format: DXGI_FORMAT_R32_FLOAT,
                                Width: width,
                                Height: width,
                                Depth: 1,
                                RowPitch: ROW_PITCH,
                            },
                        },
                    },
                };
                let target = D3D12_TEXTURE_COPY_LOCATION {
                    pResource: std::mem::transmute_copy(&texture),
                    Type: D3D12_TEXTURE_COPY_TYPE_SUBRESOURCE_INDEX,
                    Anonymous: D3D12_TEXTURE_COPY_LOCATION_0 { SubresourceIndex: subresource },
                };
                list.CopyTextureRegion(&target, 0, 0, 0, &source, None);
            }
        }
        upload.Unmap(0, None);
        list.ResourceBarrier(&[transition(
            &texture, D3D12_RESOURCE_STATE_COPY_DEST, D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE,
        )]);
        let srv = D3D12_SHADER_RESOURCE_VIEW_DESC {
            Format: DXGI_FORMAT_R32_FLOAT,
            ViewDimension: D3D12_SRV_DIMENSION_TEXTURECUBE,
            Shader4ComponentMapping: D3D12_DEFAULT_SHADER_4_COMPONENT_MAPPING,
            Anonymous: D3D12_SHADER_RESOURCE_VIEW_DESC_0 {
                TextureCube: D3D12_TEXCUBE_SRV {
                    MostDetailedMip: first,
                    MipLevels: count,
                    ResourceMinLODClamp: 0.0,
                },
            },
        };
        device.CreateShaderResourceView(&texture, Some(&srv), handle);
        Ok([texture, upload])
    }
}

fn guest() -> HostShader {
    let mut body = vec![s_mov_b32(7, 0x80), s_mov_b32(28, 0xA0)];
    // Load the descriptor at offset 32 in the heap into s[12:19].
    body.extend([0x3D << 26 | 0x03 << 18 | 12 << 6 | 6 >> 1, 28 << 25]);
    // Immediate sampler with clamp addressing, point filters and LOD range [0, 2].
    for (reg, word) in [(20, 0x92), (21, 2 << 20), (22, 1 << 26)] {
        body.extend([s_mov_b32(reg, 0xFF), word]);
    }
    body.push(s_mov_b32(23, 0x80));
    // image_sample_l v0, v[1:4], s[12:19], s[20:23] dmask:0x1 dim:SQ_RSRC_IMG_CUBE.
    body.extend([0xF090_0118, 1 | 3 << 16 | 5 << 21]);
    let shader = build_cs_full(&body, true, [1, 1, 1], false, true, None, |_| {});
    assert_eq!(shader.samplers.as_slice(), &[[0x92, 2 << 20, 1 << 26, 0]]);
    let sampler = &shader.static_samplers[0];
    assert_eq!((sampler.filter, sampler.min_lod, sampler.max_lod, sampler.mip_lod_bias), (0, 0.0, 2.0, 0.0));
    shader
}

fn control(guest: &HostShader, dxil: Vec<u8>) -> HostShader {
    let mut control = guest.clone();
    control.dxil = dxil;
    control.user_data = (0..4).map(|dword| crate::emit::UserData {
        index: dword, slot: 0, root: RootType::Constants, dword,
    }).collect();
    control.root_cbvs.clear();
    control.root_srvs.clear();
    control.root_uavs.clear();
    control
}

#[test]
#[ignore = "physical Wine D3D12 cube mip witness for PR #2180"]
fn valid_cube_sample_lod_on_wine() {
    use windows_sys::Win32::System::LibraryLoader::{GetModuleHandleA, GetProcAddress};

    let _one = crate::emit::host::GPU_TEST_LOCK.lock().unwrap();
    let report = std::path::PathBuf::from(std::env::var_os("CUBE_MIP_REPORT").unwrap());
    // SAFETY: the Wine check only reads exports from the loaded runtime.
    unsafe {
        let ntdll = GetModuleHandleA(c"ntdll.dll".as_ptr().cast());
        assert!(!ntdll.is_null() && GetProcAddress(ntdll, c"wine_get_version".as_ptr().cast()).is_some());
    }
    let translated = guest();
    std::fs::create_dir_all(&report).unwrap();
    std::fs::write(report.join("guest.dxil"), &translated.dxil).unwrap();
    std::fs::write(report.join("guest-bindings.txt"), format!("{:?}\n{:?}\n{:?}\n",
        translated.user_data, translated.static_samplers, translated.root_srvs)).unwrap();
    if std::env::var_os("CUBE_MIP_EMIT_ONLY").is_some() {
        return;
    }

    let control_dxil = std::fs::read(std::env::var_os("CUBE_MIP_CONTROL").unwrap()).unwrap();
    let pci = std::env::var("CUBE_MIP_PCI").unwrap();
    let (vendor, device_id) = pci.split_once(':')
        .map(|(v, d)| (u32::from_str_radix(v, 16).unwrap(), u32::from_str_radix(d, 16).unwrap())).unwrap();
    let host = device(false).expect("physical D3D12 hardware");
    // SAFETY: the live device's LUID identifies the hardware adapter DXGI queries.
    unsafe {
        let factory: IDXGIFactory4 = CreateDXGIFactory2(DXGI_CREATE_FACTORY_FLAGS(0)).unwrap();
        let gpu: IDXGIAdapter1 = factory.EnumAdapterByLuid(host.device.GetAdapterLuid()).unwrap();
        let desc = gpu.GetDesc1().unwrap();
        assert_eq!((desc.VendorId, desc.DeviceId), (vendor, device_id));
        assert_eq!(desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE.0 as u32, 0);
    }

    let control = control(&translated, control_dxil);
    let mut rows = String::from(
        "pci\tresource_mips\tmost_detailed_mip\tview_mips\tface\tlod\texpected\tdxc\ttranslated\n",
    );
    let views = [
        CubeView { resource_mips: 1, first: 0, count: 1 },
        CubeView { resource_mips: 3, first: 0, count: 1 },
        CubeView { resource_mips: 3, first: 1, count: 1 },
        CubeView { resource_mips: 3, first: 2, count: 1 },
        CubeView { resource_mips: 3, first: 0, count: 3 },
        CubeView { resource_mips: 3, first: 1, count: 2 },
    ];
    let cases: Vec<_> = (0..2).flat_map(|face| {
        (0..3).map(move |lod| [
            1.5f32.to_bits(), 1.5f32.to_bits(), (face as f32).to_bits(), (lod as f32).to_bits(),
        ])
    }).collect();
    for view in views {
        let dxc = run_with_cube(&host, &control, &cases, None, Some(view)).unwrap();
        let observed = run_with_cube(&host, &translated, &cases, None, Some(view)).unwrap();
        for ((&[_, _, face, lod], actual), reference) in cases.iter().zip(observed).zip(dxc) {
            let face = f32::from_bits(face) as u32;
            let lod = f32::from_bits(lod) as u32;
            let expected = color(face, view.first + lod.min(view.count - 1));
            assert_eq!(reference, expected, "independent DXC disagrees with the view limits");
            use std::fmt::Write;
            writeln!(
                rows,
                "{pci}\t{}\t{}\t{}\t{face}\t{lod}\t{expected:08x}\t{reference:08x}\t{actual:08x}",
                view.resource_mips, view.first, view.count,
            ).unwrap();
        }
    }
    print!("{rows}");
    std::fs::write(report.join("rows.tsv"), rows).unwrap();
}
