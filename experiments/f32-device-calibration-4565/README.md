# FP32 FMad device selection and guest output verification

The exact integrated candidate is [2d024bc6](https://github.com/cjt42554-crypto/larp/commit/2d024bc6e2d0391e7f0c959b6b25b77eeec68d92), based on [fa29b64e](https://github.com/larpcity/larp/commit/fa29b64edab86746ee7b1dbbb99984b42e517077). Four new processes exercised the production D3D12 host initializer without any test setter. GE-Proton11-16 on AMD selected the marked FMad. The same AMD on stock VKD3D-Proton v3.1 and the NVIDIA adapter on both builds selected ordinary FMad. D3D12 shader dumps confirmed that both AMD hosts submitted the calibration pair and both NVIDIA hosts skipped it. The live D3D12 device's LUID identifies the adapter used in each run. [Startup harness, observations, timing samples and timeout evidence](startup/)

The independently built shader fixture then used the corresponding host decision in a separate process. Each of the 34 off/on DXIL files emitted by the final commit matched a physically submitted file byte-for-byte, including two independent FMad sites in the paired guest64-to-host32 path. Gated AMD and NVIDIA readback tables matched the previously published experimental AMD and baseline NVIDIA data respectively. This fixture exercises the shader library directly. The separate startup harness above exercises the runtime's actual automatic decision. [Exact-commit DXIL equivalence](guest/emitter-final-equivalence.tsv) · [Gated readback file hashes](guest/readback-gated-preview.tsv) · [Original readbacks and independent oracle](https://github.com/cjt42554-crypto/larp/tree/6fbdfdcd0f5bd7c8f190ab623c33d73de710222c/experiments/f32-fma-precision-4565/guest-shaders)

## Replay the shader outputs

Use an existing checkout containing the final candidate, Python 3.12 or later, and the project's Windows Rust toolchain. The startup directory includes separate replay instructions for the production host and the instrumented benchmark. For the shader-only harness:

```sh
git clone https://github.com/cjt42554-crypto/larp.git larp-source
git -C larp-source fetch origin refs/heads/fix/verify-f32-fma-backend
python3 guest/prepare.py larp-source scratch-fma \
  --revision 2d024bc6e2d0391e7f0c959b6b25b77eeec68d92 --calibration
```

Run `cargo test --locked -p larp-shader --lib readback_f32_production -- --ignored --nocapture --test-threads=1` in the staged source under native Windows or a Windows target with Wine. Set `PRODUCTION_F32_DIR` to the absolute Windows-visible path of `guest`, `PRODUCTION_F32_OUT` to a fresh output directory, and `PRODUCTION_F32_EMIT_ONLY=1`. Run once each with `PRODUCTION_F32_CALIBRATED=0` and `1`, using separate output directories. The case table and opcode table contain only synthetic inputs. The earlier experiment provides commands for repeats with real D3D12 dispatch and validated runtime SPIR-V.

Nine instrumented fresh processes on the AMD system spent 13.25–31.32 ms in the successful probe, with a median of 18.96 ms. The startup wait is limited to 100 ms. A delayed real GPU submission returned ordinary mode after 100.35 ms and retired on its worker after 262.14 ms. These are device-calibration measurements. Title load times and frame rates were outside the experiment. [Timing rows](startup/results/startup-results.tsv) · [Timeout recordings](startup/results/watchdog.tsv)
