#!/usr/bin/env bash
set -euo pipefail

root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
dest=$(realpath -m -- "${1:?new output directory}")
qemu=${QEMU_X86_64:-qemu-x86_64}
rustc_bin=${RUSTC:-rustc}
command -v "$rustc_bin" >/dev/null
command -v "$qemu" >/dev/null
mkdir -- "$dest"
cd -- "$dest"
mkdir -p sources/{old,head,darner}
larp=https://raw.githubusercontent.com/larpcity/larp
fixture_source=https://git.gtahub.st/TrustNo1/Darner/raw/commit/35006bc3fe3f91c875658a7f5ac97fb285a7b844
src=crates/larp-formats/src

fetch_source() {
    local url=$1 path=$2
    if [[ -n "${BCPACK_SOURCE_CACHE:-}" ]]; then
        cp -- "$BCPACK_SOURCE_CACHE/$path" "sources/$path"
    else
        curl --fail --silent --show-error --location --retry 2 \
            --connect-timeout 10 --max-time 60 --proto '=https' --proto-redir '=https' \
            --output "sources/$path" "$url"
    fi
}
for arm in old head;do
    if [[ $arm == old ]];then
        commit=6b17f56a7543fe8ccda2e81741f2aaf2c234d3bc
        version=0.1.2
    else
        commit=a3a4714435067bee7a40b77d7535315758950a8c
        version=0.2.0
    fi
    for item in bcpack.rs bcpack-tables.bin;do fetch_source "$larp/$commit/$src/$item" "$arm/$item";done
    fetch_source "https://static.crates.io/crates/fast-bcpack/fast-bcpack-$version.crate" "fast-bcpack-$version.crate"
done
for bc in 1 3 4 5 6 7; do
    fetch_source "$fixture_source/crates/darner-formats/src/bcpack_goldens/bc$bc.rs" "darner/bc$bc.rs"
done
(cd sources && sha256sum -c "$root/sources.txt")
for arm in head old; do
    version=0.2.0
    if [[ $arm == old ]];then version=0.1.2;fi
    mkdir "$arm"
    cp "$root/check.rs" "$arm/check.rs"
    cp -r "sources/$arm" "$arm/head"
    cp -r sources/darner "$arm/"
    tar -xf "sources/fast-bcpack-$version.crate" -C "$arm"
    (
        cd "$arm"
        CARGO_PKG_VERSION="$version" "$rustc_bin" --edition=2021 -O --crate-type=rlib --crate-name=fast_bcpack \
            "fast-bcpack-$version/src/lib.rs" -o libfast_bcpack.rlib
        "$rustc_bin" --edition=2024 -O --extern fast_bcpack=libfast_bcpack.rlib check.rs -o check
        "$rustc_bin" --edition=2024 -O --extern fast_bcpack=libfast_bcpack.rlib --test head/bcpack.rs -o wrapper-tests
        sha256sum check wrapper-tests
        for cpu in native qemu-scalar qemu-avx2;do
            cmd=()
            case "$cpu" in
                qemu-scalar) cmd=("$qemu" -cpu max,avx2=off);;
                qemu-avx2) cmd=("$qemu" -cpu max);;
            esac
            "${cmd[@]}" ./wrapper-tests --test-threads=1 >"../$cpu-$arm.txt"
            "${cmd[@]}" ./check "$cpu" >"../$cpu-$arm.tsv"
            echo "$arm $cpu completed"
        done
    )
done
python3 -B "$root/summarize.py" "$dest" >matrix.tsv
