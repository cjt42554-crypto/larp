#!/usr/bin/env bash
# Run serially on a given adapter. The source may be shared with a second adapter.
set -euo pipefail
harness=$(realpath -e "$1")
source_root=$(realpath -e "$2")
series=$(realpath -e "$3")
destination=$(realpath -m "$4")
gpu=$5
launcher=${6:-base}
case "$gpu" in
  radeon) export LEGACY_ICD="$RADEON_DRIVER";;
  nvidia) export LEGACY_ICD="$NVIDIA_DRIVER";;
  *) exit 2;;
esac
test -f "$source_root/$launcher-larp-shader.exe"
test -d "$source_root/container"
test -d "$source_root/guest"
test -s "$LEGACY_ICD" && test -s "$series" && test -d "$LEGACY_PREFIX"
mkdir -p "$destination/$gpu"
for entry in guest container;do
    ln -s "$source_root/$entry" "$destination/$gpu/$entry"
done
ln -s "$source_root/$launcher-larp-shader.exe" "$destination/$gpu/base-larp-shader.exe"
unset LEGACY_KIND
export LEGACY_TIMING=1
for pass in t1 t2;do
    order=cat
    if [[ $pass == t2 ]];then order=tac;fi
    "$order" "$series" | while read -r a b;do
        if [[ $pass == t2 ]];then x=$a;a=$b;b=$x;fi
        [[ $a =~ ^[a-z0-9]+$ && $b =~ ^[a-z0-9]+$ ]]
        name="$pass-$gpu-$a-$b"
        log="$destination/$gpu/$name.log"
        bash "$harness" "$destination/$gpu" "$gpu" "$a" "$b" "$pass" >"$log" 2>&1 || { tail -16 "$log" >&2; exit 1; }
        case_dir="$destination/$gpu/$name"
        test "$(wc -l <"$case_dir/reads.txt")" = 61
        awk -F '\t' -v tag="$name" 'NR>1 {if ($8<=0||$9<=0) bad++; n++} END {print tag,n,bad+0; if(n!=3840||bad>0) exit 1}' "$case_dir/pairs.tsv"
        ln -s "$gpu/$name" "$destination/$name"
    done | tee "$destination/$gpu-$pass.log"
done
