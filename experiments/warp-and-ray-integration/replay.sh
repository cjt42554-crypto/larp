#!/usr/bin/env bash
set -euo pipefail

action="${1:?choose build or run}"
root="$(realpath "${2:?prepared replay directory}")"
case "$action" in
    build)
        toolchain="${LARP_REPLAY_RUST:-1.100.1}"
        mingw="${LARP_REPLAY_MINGW_BIN:?absolute directory of MinGW-w64 POSIX tools}"
        export CARGO_PROFILE_TEST_DEBUG=0 CARGO_INCREMENTAL=0
        export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER="$mingw/x86_64-w64-mingw32-gcc-posix"
        export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_RUSTFLAGS="-Clink-arg=-static -Clink-arg=-luuid"
        export CC_x86_64_pc_windows_gnu="$mingw/x86_64-w64-mingw32-gcc-posix"
        export CXX_x86_64_pc_windows_gnu="$mingw/x86_64-w64-mingw32-g++-posix"
        export AR_x86_64_pc_windows_gnu="$mingw/x86_64-w64-mingw32-ar"
        for role in main warp ray combined matrix-main matrix-combined
        do
            export CARGO_TARGET_DIR="$root/target-$role"
            cd "$root/source-$role"
            rustc "+$toolchain" -vV > "$root/toolchain-$role.log"
            cargo "+$toolchain" test --locked -j 2 --target x86_64-pc-windows-gnu \
                -p larp-shader --lib --no-run --message-format json > "$root/build-$role.json"
            jq -er 'select(.reason=="compiler-artifact" and .target.name=="larp_shader" and .profile.test and .executable!=null) | .executable' \
                "$root/build-$role.json" > "$root/exe-$role.path"
            sha256sum "$(cat "$root/exe-$role.path")" > "$root/exe-$role.sha256"
        done
        ;;
    run)
        driver="${3:?radeon or nvidia}"
        case "$driver" in radeon|nvidia) ;; *) exit 2 ;; esac
        wine="${LARP_REPLAY_WINE:?GE-Proton Wine executable}"
        dxv="${LARP_REPLAY_DXV:?Microsoft DXV executable}"
        validator="$(realpath "$(dirname "$dxv")/dxil.dll")"
        export WINEPREFIX="${LARP_REPLAY_PREFIX:?prepared DXVK/VKD3D-Proton Wine prefix}"
        export VK_DRIVER_FILES="${LARP_REPLAY_ICD:?single physical Vulkan adapter ICD}"
        export LARP_DXIL="Z:${validator//\//\\}"
        export WINEDEBUG=-all WINEDLLOVERRIDES='d3d12,d3d12core,dxgi=n;mscoree=d;mshtml=d'
        export DXVK_CONFIG='dxgi.hideNvidiaGpu = False' DXVK_LOG_LEVEL=info
        export VKD3D_DEBUG=info VKD3D_SHADER_CACHE=0
        unset DISPLAY WAYLAND_DISPLAY LARP_WARP LARP_D3D12_DEBUG LARP_HOST_FLOAT LARP_SHADER_OPT
        unset LARP_HOST_MAX_WAVE VKD3D_SHADER_DUMP_PATH RADV_DEBUG VK_ICD_FILENAMES VK_ADD_DRIVER_FILES
        mkdir -- "$root/run-$driver"
        export DXVK_LOG_PATH="$root/run-$driver"
        cd "$root/run-$driver"
        run_test() {
            local role="$1"
            shift
            timeout --kill-after=5s 180s "$wine" "$(cat "$root/exe-$role.path")" \
                "$@" --test-threads=1 --nocapture
        }
        run_test warp explicit_warp_selection_requires_a_software_adapter > "$root/warp-test-$driver.log" 2>&1
        for role in main warp ray combined
        do
            tag="$root/lib-$role-$driver"
            rc=0
            run_test "$role" > "$tag.log" 2>&1 || rc=$?
            printf '%s\n' "$rc" > "$tag.status"
            rg -q '^test result:' "$tag.log"
        done
        export RAY_PROBE_MATRIX=1
        for role in main combined
        do
            for mode in dynamic zero
            do
                test=ray_valid_clamps_negative_tmin_and_rejects_nan_or_negative_tmax_on_gpu
                if [[ "$mode" == zero ]]; then
                    test=ray_valid_with_constant_zero_tmin_on_gpu
                fi
                tag="$root/matrix-$role-$driver-$mode"
                path="$tag.dxil"
                export RAY_PROBE_DXIL="Z:${path//\//\\}"
                rc=0
                run_test "matrix-$role" "emit::lower::rayquery::tests::$test" --exact > "$tag.log" 2>&1 || rc=$?
                printf '%s\n' "$rc" > "$tag.status"
                "$wine" "$dxv" "$RAY_PROBE_DXIL" > "$tag.dxv.log" 2>&1
                rg -qi 'validation succeeded' "$tag.dxv.log"
            done
        done
        ;;
    *) exit 2 ;;
esac
