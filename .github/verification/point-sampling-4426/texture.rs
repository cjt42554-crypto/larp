                    _ if t.texture.is_some() => {
                        let (width, levels) = t.texture.unwrap();
                        let desc = D3D12_RESOURCE_DESC {
                            Dimension: D3D12_RESOURCE_DIMENSION_TEXTURE2D,
                            Width: u64::from(width),
                            Height: 1,
                            DepthOrArraySize: 1,
                            MipLevels: levels,
                            Format: DXGI_FORMAT_R32_FLOAT,
                            SampleDesc: DXGI_SAMPLE_DESC { Count: 1, Quality: 0 },
                            ..Default::default()
                        };
                        let props = D3D12_HEAP_PROPERTIES { Type: D3D12_HEAP_TYPE_DEFAULT, ..Default::default() };
                        let mut tex: Option<ID3D12Resource> = None;
                        device
                            .CreateCommittedResource(&props, D3D12_HEAP_FLAG_NONE, &desc, D3D12_RESOURCE_STATE_COPY_DEST, None, &mut tex)
                            .map_err(|e| e.to_string())?;
                        let tex = tex.ok_or("a texture")?;
                        let mut footprints = vec![D3D12_PLACED_SUBRESOURCE_FOOTPRINT::default(); usize::from(levels)];
                        let mut bytes = 0;
                        device.GetCopyableFootprints(
                            &desc, 0, u32::from(levels), 0, Some(footprints.as_mut_ptr()), None, None, Some(&mut bytes),
                        );
                        let up = buffer(device, bytes, D3D12_HEAP_TYPE_UPLOAD, D3D12_RESOURCE_STATE_GENERIC_READ);
                        let mut q = std::ptr::null_mut::<std::ffi::c_void>();
                        up.Map(0, None, Some(&mut q)).map_err(|e| e.to_string())?;
                        for (mip, footprint) in footprints.into_iter().enumerate() {
                            let mip_width = (width >> mip).max(1);
                            assert_eq!((footprint.Footprint.Width, footprint.Footprint.Height, footprint.Footprint.Depth),
                                       (mip_width, 1, 1));
                            assert!(footprint.Offset + u64::from(4 * mip_width) <= bytes);
                            let row = q.cast::<u8>().add(footprint.Offset as usize).cast::<f32>();
                            for x in 0..mip_width {
                                row.add(x as usize).write((mip * 1024 + x as usize) as f32);
                            }
                            let src = D3D12_TEXTURE_COPY_LOCATION {
                                // SAFETY: borrowed pointers the copy never releases.
                                pResource: std::mem::transmute_copy(&up),
                                Type: D3D12_TEXTURE_COPY_TYPE_PLACED_FOOTPRINT,
                                Anonymous: D3D12_TEXTURE_COPY_LOCATION_0 { PlacedFootprint: footprint },
                            };
                            let dst = D3D12_TEXTURE_COPY_LOCATION {
                                pResource: std::mem::transmute_copy(&tex),
                                Type: D3D12_TEXTURE_COPY_TYPE_SUBRESOURCE_INDEX,
                                Anonymous: D3D12_TEXTURE_COPY_LOCATION_0 { SubresourceIndex: mip as u32 },
                            };
                            list.CopyTextureRegion(&dst, 0, 0, 0, &src, None);
                        }
                        up.Unmap(0, None);
                        list.ResourceBarrier(&[transition(
                            &tex,
                            D3D12_RESOURCE_STATE_COPY_DEST,
                            D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE,
                        )]);
                        device.CreateShaderResourceView(&tex, None, at);
                        _source.extend([tex, up]);
                    }
