#!/usr/bin/env bash
# Reconstruct the pinned Linux launchers and run them with a local Rust witness.
set -euo pipefail
repo="$(realpath "${1:?usage: bash check-launch.sh /path/to/larp [--merged]}")"
kit="$(cd "$(dirname "$0")" && pwd)"
work="$(mktemp -d)"
trap 'python3 -c "import shutil,sys; shutil.rmtree(sys.argv[1])" "$work"' EXIT
ref=496e1de90d7caca862964ba46108ed923e35ced6
case "${2:-}" in
    --merged)
        base=937c33e4953e199bf58b0486e19ca21261d26023
        ref="$(git -C "$repo" merge-tree --write-tree "$base" "$ref")"
        [[ "$ref" == 17c30f985d622419d3f9278ba703403af2a00451 ]]
        ;;
    '') ;;
    *) printf 'Unexpected argument %s\n' "$2" >&2; exit 2 ;;
esac
mkdir -p "$work"/{before,after} "$work/edit/linux"
for file in run.sh common.sh; do
    git -C "$repo" show "$ref:linux/$file" > "$work/before/$file"
    cp "$work/before/$file" "$work/edit/linux/$file"
done
chmod +x "$work/edit/linux/run.sh"
(
    cd "$work/edit"
    GIT_CEILING_DIRECTORIES="$work" git apply --whitespace=error-all --include=linux/run.sh "$kit/linux-options-low-caps.patch"
)
cp "$work/edit/linux/"{run.sh,common.sh} "$work/after/"
cp "$kit/fixture.rs" "$work/fixture.rs"
python3 "$kit/prepare.py" "$repo" "$work"
rustc --edition 2024 -A unused --crate-name low_cap_launch "$work/fixture.rs" -o "$work/cap-witness"
tools=()
for tool in awk bash basename cat chmod cp cut date dirname env find grep head id ln ls mkdir mktemp mv \
        nproc pkill readlink realpath rm sed seq sleep sort stat tail touch tr truncate uname unlink wc; do
    tools+=(--ro-bind "$(type -P "$tool")" "/usr/bin/$tool")
done
bwrap --unshare-all --die-with-parent --clearenv \
    --ro-bind /usr/lib /usr/lib --ro-bind /usr/lib64 /usr/lib64 \
    --symlink usr/bin /bin --symlink usr/lib /lib --symlink usr/lib64 /lib64 \
    "${tools[@]}" --proc /proc --dev /dev --tmpfs /tmp --dir /tmp/home --chdir /tmp \
    --ro-bind "$work/before" /fixture/before --ro-bind "$work/after" /fixture/after \
    --ro-bind "$work/cap-witness" /fixture/cap-witness --ro-bind "$kit/launch-fixture.sh" /fixture/check \
    --setenv PATH /usr/bin --setenv HOME /tmp/home --setenv TMPDIR /tmp --setenv LC_ALL C \
    -- bash /fixture/check
