                    TestView::PrecisionTexture { width } => {
                        let desc = D3D12_RESOURCE_DESC {
                            Dimension: D3D12_RESOURCE_DIMENSION_TEXTURE2D,
                            Width: u64::from(width),
                            Height: 4,
                            DepthOrArraySize: 1,
                            MipLevels: 1,
                            Format: DXGI_FORMAT_R32_FLOAT,
                            SampleDesc: DXGI_SAMPLE_DESC { Count: 1, Quality: 0 },
                            ..Default::default()
                        };
                        let props = D3D12_HEAP_PROPERTIES { Type: D3D12_HEAP_TYPE_DEFAULT, ..Default::default() };
                        let mut tex: Option<ID3D12Resource> = None;
                        device.CreateCommittedResource(
                            &props, D3D12_HEAP_FLAG_NONE, &desc, D3D12_RESOURCE_STATE_COPY_DEST, None, &mut tex,
                        ).map_err(|e| e.to_string())?;
                        let tex = tex.ok_or("a texture")?;
                        let mut footprint = D3D12_PLACED_SUBRESOURCE_FOOTPRINT::default();
                        let mut bytes = 0;
                        device.GetCopyableFootprints(&desc, 0, 1, 0, Some(&mut footprint), None, None, Some(&mut bytes));
                        let dimensions = footprint.Footprint;
                        assert_eq!((dimensions.Width, dimensions.Height, dimensions.Depth), (width, 4, 1));
                        let up = buffer(device, bytes, D3D12_HEAP_TYPE_UPLOAD, D3D12_RESOURCE_STATE_GENERIC_READ);
                        let mut q = std::ptr::null_mut::<std::ffi::c_void>();
                        up.Map(0, None, Some(&mut q)).map_err(|e| e.to_string())?;
                        for y in 0..4 {
                            let offset = footprint.Offset + u64::from(y * dimensions.RowPitch);
                            assert!(offset + u64::from(4 * width) <= bytes);
                            let row = q.cast::<u8>().add(offset as usize).cast::<f32>();
                            for x in 0..width {
                                row.add(x as usize).write((x + 128 * y) as f32);
                            }
                        }
                        up.Unmap(0, None);
                        let src = D3D12_TEXTURE_COPY_LOCATION {
                            pResource: std::mem::transmute_copy(&up),
                            Type: D3D12_TEXTURE_COPY_TYPE_PLACED_FOOTPRINT,
                            Anonymous: D3D12_TEXTURE_COPY_LOCATION_0 { PlacedFootprint: footprint },
                        };
                        let dst = D3D12_TEXTURE_COPY_LOCATION {
                            pResource: std::mem::transmute_copy(&tex),
                            Type: D3D12_TEXTURE_COPY_TYPE_SUBRESOURCE_INDEX,
                            Anonymous: D3D12_TEXTURE_COPY_LOCATION_0 { SubresourceIndex: 0 },
                        };
                        list.CopyTextureRegion(&dst, 0, 0, 0, &src, None);
                        list.ResourceBarrier(&[transition(
                            &tex, D3D12_RESOURCE_STATE_COPY_DEST, D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE,
                        )]);
                        device.CreateShaderResourceView(&tex, None, at);
                        _source.extend([tex, up]);
                    }
