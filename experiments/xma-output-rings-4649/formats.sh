#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail

repo="$(cd "${1:?Git repository}" && pwd)"
kit="$(cd "$(dirname "$0")" && pwd)"
mkdir -- "${2:?new output directory}"
out="$(realpath -e "$2")"
cd "$out"
printf 'source\tplat\texit\tpassed\tfailed\tignored\txma_sha256\n' > formats.tsv
export WINEDEBUG=-all WINEDLLOVERRIDES='mscoree=d;mshtml=d' VK_DRIVER_FILES="$out/no-gpu.json"
for arm in ${XMA_FORMAT_ARMS:-red corrected combined buffered signed-4649 signed-2818}; do
    case "$arm" in
        red|corrected|signed-4649)
            base=f21a0d60205695cc03ee99715e7e8bba13082cec
            patch=pcm-exact.patch
            if [[ "$arm" == red ]]; then patch=pcm-regression.patch; fi ;;
        combined) base=145c11692b41ed418526c09f40c88cd2551d57ca; patch=combined-on-main.patch ;;
        signed-2818) base=06e452d9de222c1e224c3f56ea218608aed0d3d6; patch=signed-2818.patch ;;
        buffered) base=06e452d9de222c1e224c3f56ea218608aed0d3d6; patch=buffered-bits-2818.patch ;;
        *) echo "Unknown arm $arm" >&2;exit 2 ;;
    esac
    mkdir "$arm"
    git -C "$repo" archive "$base" crates/larp-formats | tar -xf - -C "$arm"
    git -C "$arm" apply --whitespace=error-all "$kit/$patch"
    if [[ "$arm" == signed-4649 ]]; then
        git -C "$arm" apply --whitespace=error-all "$kit/signed-4649.patch"
    fi
    src="$arm/crates/larp-formats/src"
    sha="$(sha256sum "$src/xma.rs" | cut -d' ' -f1)"
    for plat in linux wine scalar;do
        cmd=()
        options=()
        filter=()
        exe="$out/$arm-linux.exe"
        case "$plat" in
            wine)
                if [[ -z "${XMA_WINEPREFIX:-}" ]];then continue; fi
                export WINEPREFIX="$XMA_WINEPREFIX"
                options=(--target x86_64-pc-windows-gnu -C "linker=${CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER:?set MinGW linker}" -C link-arg=-static)
                cmd=(xvfb-run -a "${XMA_WINE:-wine}")
                exe="$out/$arm-wine.exe" ;;
            scalar)
                if [[ -z "${QEMU_X86_64:-}" ]]; then continue; fi
                cmd=("$QEMU_X86_64" -cpu "max,avx2=off")
                filter=(xma::tests::) ;;
        esac
        if [[ $plat != scalar ]]; then
            rustc --edition 2024 --test -Copt-level=2 -Ctarget-cpu=x86-64 -Cdebuginfo=0 "${options[@]}" "$src/lib.rs" -o "$exe"
        fi
        if [[ "$arm" == red ]]; then
            filter=(decoded_stereo_pcm_matches_scalar_on_the_complete_frame avx2_overlap_and_pcm_match_scalar_peak_and_rms)
        fi
        log="$arm-$plat.log"
        rc=0
        timeout --kill-after=5 180 "${cmd[@]}" "$exe" --test-threads=1 --nocapture "${filter[@]}" >"$log" 2>&1 || rc=$?
        if [[ $arm == red && $plat != scalar ]]; then
            [[ $rc == 101 ]]
            grep -Fq 'frame 0, interleaved lane 651' "$log"
            grep -Eq '^ *left: 640' "$log"
            grep -Eq '^ *right: 641' "$log"
            grep -Fq 'mono PCM peak diff 32768 LSB' "$log"
            grep -Fq '0 passed; 2 failed;' "$log"
        else
            [[ $rc == 0 ]]
            grep -Eq 'test result: ok\. [1-9][0-9]* passed; 0 failed;' "$log"
        fi
        awk -v arm="$arm" -v p="$plat" -v rc="$rc" -v sha="$sha" 'BEGIN {OFS="\t"} /^test result:/ {print arm,p,rc,$4,$6,$8,sha}' "$log" | tee -a formats.tsv
    done
done
