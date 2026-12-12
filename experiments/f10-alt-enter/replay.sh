#!/usr/bin/env bash
set -euo pipefail

kit="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source_dir=
ref=
patch_path=
expect=record
out=
withheld=0
while (( $# )); do
    case "$1" in
        --source) source_dir="${2:?source directory required}"; shift 2 ;;
        --ref) ref="${2:?Git revision required}"; shift 2 ;;
        --patch) patch_path="${2:?patch path required}"; shift 2 ;;
        --expect) expect="${2:?expectation required}"; shift 2 ;;
        --out) out="${2:?output file required}"; shift 2 ;;
        --withhold-enter-release) withheld=1; shift ;;
        -h|--help)
            printf '%s\n' 'replay.sh --source DIR [--ref REV] [--patch FILE] --out LOG' \
                '          [--expect baseline|mixed|safe|record] [--withhold-enter-release]'
            exit 0
            ;;
        *) printf 'Unknown option %s\n' "$1" >&2; exit 2 ;;
    esac
done
case "$expect" in baseline|mixed|safe|record) ;; *) printf 'Invalid expectation %s\n' "$expect" >&2; exit 2 ;; esac
[[ -d "$source_dir" && -n "$out" ]] || { printf '%s\n' '--source and --out are required' >&2; exit 2; }
source_dir="$(realpath -- "$source_dir")"
out="$(realpath -m -- "$out")"
[[ -f "$source_dir/Cargo.toml" && -d "$source_dir/crates/larp-hle" ]]
[[ ! -e "$out" ]] || { printf 'Output already exists at %s\n' "$out" >&2; exit 2; }
if [[ -n "$patch_path" ]]; then patch_path="$(realpath -- "$patch_path")"; fi

toolchain="${F10_RUST_TOOLCHAIN:?set F10_RUST_TOOLCHAIN to Rust 1.100.1 with Windows GNU std}"
mingw="${F10_MINGW_BIN:?set F10_MINGW_BIN to the MinGW-w64 POSIX bin directory}"
wine="${F10_WINE:?set F10_WINE to Wine or the standalone GE-Proton Wine binary}"
export DXC="${DXC:?set DXC to the Linux shader compiler executable}"
toolchain="$(realpath -- "$toolchain")"
mingw="$(realpath -- "$mingw")"
wine="$(realpath -- "$wine")"
DXC="$(realpath -- "$DXC")"
export DXC
[[ -x "$toolchain/bin/cargo" && -x "$toolchain/bin/rustc" && -x "$DXC" && -x "$wine" ]]
"$toolchain/bin/rustc" --version
"$wine" --version
scratch_root="$(realpath -- "${F10_WITNESS_TMPDIR:-${TMPDIR:-/tmp}}")"
scratch="$(mktemp -d "$scratch_root/larp-f10-XXXXXXXX")"
cleanup() {
    python3 - "$scratch_root" "$scratch" <<'CLEAN'
from pathlib import Path
import shutil
import sys

root = Path(sys.argv[1])
work = Path(sys.argv[2])
assert not work.is_symlink() and work.resolve().parent == root
assert work.name.startswith("larp-f10-")
shutil.rmtree(work)
CLEAN
}
trap cleanup EXIT
mkdir -p -- "$scratch"/{source,tmp,runtime,home,output}
copy="$scratch/source"

if [[ -n "$ref" ]]; then
    source_id="$(git -C "$source_dir" rev-parse --verify "$ref^{object}")"
    git -C "$source_dir" archive "$source_id" | tar -x -C "$copy"
elif [[ "$(git -C "$source_dir" rev-parse --show-toplevel 2>/dev/null || true)" == "$source_dir" ]]; then
    source_id="$(git -C "$source_dir" rev-parse HEAD)+working-tree"
    git -C "$source_dir" ls-files --cached -z | tar -c -C "$source_dir" --null --files-from=- | tar -x -C "$copy"
else
    # A standalone, exported source directory has no Git index. Copy only
    # the workspace's build inputs, which exclude top-level settings and saves.
    files=(Cargo.toml Cargo.lock crates apps)
    for name in rust-toolchain.toml .cargo docs shaders locales linux tools; do
        if [[ -e "$source_dir/$name" ]]; then files+=("$name"); fi
    done
    source_id="source-directory"
    tar -c -C "$source_dir" -- "${files[@]}" | tar -x -C "$copy"
fi
if [[ -n "$patch_path" ]]; then
    git -C "$copy" apply --check --whitespace=error "$patch_path"
    git -C "$copy" apply --whitespace=error "$patch_path"
    hash="$(sha256sum "$patch_path" | cut -d' ' -f1)"
    source_id+="+patch-$hash"
fi
python3 "$kit/prepare.py" "$copy"

export PATH="$toolchain/bin:$mingw:$PATH"
export RUSTC="$toolchain/bin/rustc" RUSTDOC="$toolchain/bin/rustdoc"
export CARGO_TARGET_DIR="$scratch/target" TMPDIR="$scratch/tmp"
export CARGO_INCREMENTAL=0 CARGO_PROFILE_TEST_DEBUG=0
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER="$mingw/x86_64-w64-mingw32-gcc-posix"
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_RUSTFLAGS="-Clink-arg=-static -Clink-arg=-luuid"
export CC_x86_64_pc_windows_gnu="$CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER"
export CXX_x86_64_pc_windows_gnu="$mingw/x86_64-w64-mingw32-g++-posix"
export AR_x86_64_pc_windows_gnu="$mingw/x86_64-w64-mingw32-ar"
export LARP_FOCUS_BUILD_REVISION="$source_id"
for dll in libstdc++-6.dll libgcc_s_seh-1.dll libwinpthread-1.dll; do
    runtime="$("$CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER" -print-file-name="$dll")"
    [[ -f "$runtime" ]]
    ln -s -- "$(realpath -- "$runtime")" "$scratch/output/$dll"
done
if ! "$toolchain/bin/cargo" test --manifest-path "$copy/Cargo.toml" --locked --offline \
    --jobs "${F10_JOBS:-3}" --target x86_64-pc-windows-gnu -p larp-hle --lib --no-run \
    --message-format=json >"$scratch/build.jsonl"; then
    jq -r 'select(.reason == "compiler-message" and .message.level == "error") | .message.rendered' "$scratch/build.jsonl" >&2
    exit 1
fi
artifact="$(jq -er 'select(.reason == "compiler-artifact" and .target.name == "larp_hle" and .profile.test) | .executable' "$scratch/build.jsonl")"
cp -- "$artifact" "$scratch/output/witness.exe"
status=0
env -u DISPLAY -u WAYLAND_DISPLAY -u XAUTHORITY xvfb-run -a \
    -s '-screen 0 1024x768x24 -nolisten tcp' bash "$kit/wine-run.sh" "$scratch" "$wine" "$withheld" || status="$?"
python3 - "$scratch/runtime/witness.log" "$out" <<'FILTER'
from pathlib import Path
import sys

source, public = map(Path, sys.argv[1:])
if not source.is_file():
    raise SystemExit("The isolated witness did not produce a result log")
rows = []
for line in source.read_text(encoding="utf-8").splitlines():
    if "REVISION " in line:
        rows.append(line[line.index("REVISION "):])
    elif line.startswith(("EVENT ", "OBS ", "MENU ", "GAMMA ", "EDGE ", "test result: ")):
        rows.append(line)
with public.open("x", encoding="utf-8") as out:
    out.write("\n".join(rows) + "\n")
FILTER
if (( status != 0 )); then
    printf 'The isolated Wine witness exited with status %s\n' "$status" >&2
    exit "$status"
fi
check=(--expect "$expect")
if (( withheld )); then check+=(--withheld); fi
python3 "$kit/check-run.py" "$out" "${check[@]}"
if [[ "$expect" == safe ]]; then
    python3 "$kit/check-edges.py" "$out" --expect safe
fi
