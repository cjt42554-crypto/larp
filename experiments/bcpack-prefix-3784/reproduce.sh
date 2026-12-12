#!/usr/bin/env bash
set -euo pipefail

if [[ "$(uname -sm)" != 'Linux x86_64' || $# -ne 1 ]]; then
    printf 'Usage on AVX2 Linux: bash reproduce.sh NEW_OUTPUT_DIRECTORY\n' >&2
    exit 2
fi

root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
dest=$(realpath -m -- "$1")
rustc_bin=${RUSTC:-rustc}
qemu_bin=${QEMU_X86_64:-qemu-x86_64}
command -v "$rustc_bin" >/dev/null
command -v "$qemu_bin" >/dev/null
mkdir -- "$dest"
cd -- "$dest"
mkdir -p sources/{base/bcpack,head,darner}

base=3c5225dc3d700eaf8676961a5338e5af30123dfe
head=6b17f56a7543fe8ccda2e81741f2aaf2c234d3bc
larp=https://raw.githubusercontent.com/larpcity/larp
fixture_source=https://git.gtahub.st/TrustNo1/Darner/raw/commit/35006bc3fe3f91c875658a7f5ac97fb285a7b844
src=crates/larp-formats/src

fetch() {
    local url=$1 path=$2
    if [[ -n "${BCPACK_TAIL_SOURCE_CACHE:-}" ]]; then
        cp -- "$BCPACK_TAIL_SOURCE_CACHE/$path" "sources/$path"
    else
        curl --fail --silent --show-error --location --retry 2 \
            --connect-timeout 10 --max-time 60 --proto '=https' --proto-redir '=https' \
            --output "sources/$path" "$url"
    fi
}

for basename in bcpack.rs bcpack-tables.bin; do
    fetch "$larp/$base/$src/$basename" "base/$basename"
    fetch "$larp/$head/$src/$basename" "head/$basename"
done
for basename in avx2.rs bc7_fast.rs reference.rs; do
    fetch "$larp/$base/$src/bcpack/$basename" "base/bcpack/$basename"
done
for bc in 1 3 4 5 6 7; do
    fetch "$fixture_source/crates/darner-formats/src/bcpack_goldens/bc$bc.rs" "darner/bc$bc.rs"
done
fetch https://static.crates.io/crates/fast-bcpack/fast-bcpack-0.1.2.crate fast-bcpack-0.1.2.crate
(cd sources && sha256sum -c "$root/sources.sha256")

for version in original patched; do
    mkdir "$version"
    cp -- "$root/check.rs" "$version/check.rs"
    cp -r -- sources/base/. "$version/"
    cp -r -- sources/{head,darner} "$version/"
    tar -xf sources/fast-bcpack-0.1.2.crate -C "$version"
    (
        cd -- "$version"
        flags=()
        if [[ "$version" == patched ]]; then
            patch --batch --forward -d fast-bcpack-0.1.2 -p1 < "$root/fast-bcpack-prefix.patch"
            patch --batch --forward -d head -p4 < "$root/larp-wrapper.patch"
            flags+=(--cfg patched)
        fi
        CARGO_PKG_VERSION=0.1.2 "$rustc_bin" --edition=2021 -O --crate-type=rlib --crate-name=fast_bcpack \
            fast-bcpack-0.1.2/src/lib.rs -o libfast_bcpack.rlib
        "$rustc_bin" --edition=2024 -O --extern fast_bcpack=libfast_bcpack.rlib \
            "${flags[@]}" check.rs -o check
        env -u LARP_BCPACK_OLD_BC7 ./check native > ../"native-$version.tsv"
        env -u LARP_BCPACK_OLD_BC7 "$qemu_bin" -cpu max,avx2=off ./check qemu-scalar > ../"qemu-$version.tsv"
    )
done

python3 "$root/summarize.py" native-original.tsv native-patched.tsv qemu-original.tsv qemu-patched.tsv > matrix.tsv
printf 'Wrote %s/matrix.tsv\n' "$dest"
