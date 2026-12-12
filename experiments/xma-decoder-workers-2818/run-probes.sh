#!/usr/bin/env bash
# Recreate one runtime's measurements in an external output directory.
set -euo pipefail
src="$(cd "$(dirname "$0")" && pwd)"
repo="$(realpath -e "${1:?usage: run-probes.sh CLONE OUT linux|wine}")"
out="$(realpath -m "${2:?choose an output directory}")"
platform="${3:?choose linux or wine}"
: "${RUSTUP_HOME:=$HOME/.rustup}"
export RUSTUP_HOME RUSTUP_TOOLCHAIN=1.100.1
export LARP_AUDIO_LOCK=0 LARP_XMA_PRIORITY=1
unset LARP_XMA_DUMP LARP_VOICE_LOG
export CARGO_INCREMENTAL=0 CARGO_NET_OFFLINE=true
build=(taskset -c "${BUILD_CPUS:-16-19}" python3 -B)
run=(taskset -c "${PROBE_CPUS:-4-7}")
target=()
runner=()
case "$platform" in
  linux) ;;
  wine)
    : "${WINE:?set WINE to an executable path}"
    : "${WINEPREFIX:?set WINEPREFIX to a disposable, initialized Wine prefix}"
    export WINEPREFIX WINEDEBUG=-all WINEDLLOVERRIDES='mscoree=d;mshtml=d'
    export VK_DRIVER_FILES="$out/no-gpu.json"
    unset DISPLAY WAYLAND_DISPLAY VK_ICD_FILENAMES VK_ADD_DRIVER_FILES
    target=(--target x86_64-pc-windows-gnu)
    runner=(--wine "$(realpath -e "$WINE")")
    run+=(xvfb-run -a)
    ;;
  *) echo 'Choose linux or wine' >&2; exit 2 ;;
esac
test -d "$RUSTUP_HOME/toolchains/1.100.1-x86_64-unknown-linux-gnu"
worker=5857cebf8d2724876c358f0f852a1095c274a86e
decoder=3c34ea6766d01a0a26b62dc8885d373018df0b37
merged=f4fa1c2935aa227a7937ca6d2d63e1b0e887b33c
test "$(git -C "$repo" merge-tree --write-tree "$worker" "$decoder")" = "$merged"
test "$(git -C "$repo" diff --name-only "$decoder" "$merged")" = "crates/larp-hle/src/modules/audio.rs"
git -C "$repo" diff --exit-code "$decoder" "$merged" -- crates/larp-formats
mkdir -p "$out"
mkdir "$out/started-$platform"
cd "$out"
if [[ ! -d kit ]]; then cp -r "$src/kit" ./kit; fi
for file in "$src/kit/"*; do
    if [[ -f "$file" ]]; then cmp "$file" "./kit/$(basename "$file")"; fi
done
"${build[@]}" "$src/kit/build.py" "$repo" bin --offline "${target[@]}"
"${build[@]}" "$src/kit/build.py" "$repo" bin --offline --latency "${target[@]}"
"${build[@]}" "$src/refill/build_refill.py" "$src/kit" "$repo" bin --offline "${target[@]}"
run+=(python3 -B)
common=("${target[@]}" "${runner[@]}")
for kind in plain latency; do
    "${run[@]}" "$src/kit/matrix.py" bin "smoke-$platform-$kind" --smoke --kind "$kind" "${common[@]}"
done
for shape in normal busy; do
    if [[ $shape == normal ]]; then config=(--ticks 400 --voices 16 --ring 12 --batch 4)
    else config=(--ticks 300 --voices 96 --ring 4 --batch 4); fi
    for kind in plain latency; do
        cases=(balanced even odd)
        if [[ $shape == normal && $kind == plain ]]; then cases=(idle balanced even odd); fi
        "${run[@]}" "$src/kit/matrix.py" bin "$platform-$shape-$kind" --rounds 6 --kind "$kind" \
            --scenarios "${cases[@]}" "${config[@]}" "${common[@]}"
    done
done
"${run[@]}" "$src/refill/refill_matrix.py" "$src/kit" bin "$platform-refill-smoke" --smoke "${common[@]}"
for shape in normal busy single; do
    case "$shape" in
        normal) config=(--ticks 400 --voices 16 --spec 12/4);;
        busy) config=(--ticks 300 --voices 96 --spec 4/4);;
        single) config=(--ticks 400 --voices 16 --spec 1/1);;
    esac
    "${run[@]}" "$src/refill/refill_matrix.py" "$src/kit" bin "$platform-refill-$shape" --rounds 6 --raw \
        --scenarios balanced even odd "${config[@]}" "${common[@]}"
done
"${run[@]}" "$src/kit/matrix.py" bin "$platform-single-plain" --kind plain --rounds 12 \
    --ticks 400 --voices 16 --ring 1 --batch 1 --scenarios balanced even odd "${common[@]}"
