#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail
kit="$(cd "$(dirname "$0")" && pwd)"
repo="$(realpath -e "${1:?local larp repository}")"
mkdir -- "${2:?new output directory}"
out="$(realpath -e "$2")"
cd "$out"
export WINEDEBUG=-all WINEDLLOVERRIDES='mscoree=d;mshtml=d' VK_DRIVER_FILES="$out/no-gpu.json"
printf 'arm\ttarget\texit\tpassed\tfailed\tignored\tfiltered\txma_sha256\n' > library.tsv
for arm in 4649-head 4649-fixed 2818-head;do
  case "$arm" in
     4649-head) pin=f21a0d60205695cc03ee99715e7e8bba13082cec; patch=stereo-tail-head.patch;;
     4649-fixed) pin=86471f994acbd0e5bdb2e668bf298663e8b0edc8; patch=stereo-tail-test.patch;;
     2818-head) pin=06e452d9de222c1e224c3f56ea218608aed0d3d6; patch=stereo-tail-2818.patch;;
  esac
  mkdir "$arm"
  git -C "$repo" archive "$pin" crates/larp-formats |tar -xf - -C "$arm"
  git -C "$arm" apply --whitespace=error-all "$kit/evidence/$patch"
  src="$arm/crates/larp-formats/src"
  code=$(sha256sum "$src/xma.rs" |cut -d' ' -f1)
  for target in linux wine scalar;do
    options=()
    cmd=()
    filter=()
    binary="$out/$arm-linux"
    case "$target" in
       wine)
          if [[ -z "${XMA_WINEPREFIX:-}" ]];then continue;fi
          export WINEPREFIX="$XMA_WINEPREFIX"
          binary="$out/$arm-win.exe"
          cmd=(xvfb-run -a "${XMA_WINE:-wine}")
          options=(--target x86_64-pc-windows-gnu -C "linker=${CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER:?configure MinGW}" -C link-arg=-static);;
       scalar)
          if [[ -z "${QEMU_X86_64:-}" ]];then continue;fi
          cmd=("$QEMU_X86_64" -cpu "max,avx2=off")
          filter=(--exact xma::tests::stereo_pcm_rounds_ties_across_the_vector_tail);;
    esac
    if [[ $target != scalar ]];then
      rustc --edition 2024 --test -Copt-level=2 -Ctarget-cpu=x86-64 -Cdebuginfo=0 "${options[@]}" "$src/lib.rs" -o "$binary"
    fi
    rc=0
    file="$arm-$target.log"
    timeout --kill-after=5 180 "${cmd[@]}" "$binary" --nocapture --test-threads=1 "${filter[@]}" >"$file" 2>&1||rc=$?
    test "$(grep -c '^test result:' "$file")" = 1
    if [[ $arm == 4649-head && $target != scalar ]];then
        test "$rc" = 101
        grep -q 'stereo pair count 9' "$file"
        grep -Fq '  left: [640, -640, 640, -640, 640, -640, 640, -640, 640, -640, 640, -640, 640, -640, 640, -640, 641, -641]' "$file"
        grep -Eq '^test result: FAILED\..*; 1 failed;' "$file"
    else
        test "$rc" = 0
        grep -q 'stereo_pcm_rounds_ties_across_the_vector_tail .* ok' "$file"
        grep -Eq '^test result: ok\. [1-9][0-9]* passed; 0 failed;' "$file"
    fi
    awk -v a="$arm" -v t="$target" -v rc="$rc" -v hash="$code" 'BEGIN{OFS="\t"} /^test result:/ { print a,t,rc,$4,$6,$8,$12,hash }' "$file" |tee -a library.tsv
  done
done
