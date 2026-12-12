#!/usr/bin/env bash
set -euo pipefail
dir=$(realpath -m "$1")
mkdir "$dir"
hlsl="$(dirname "$0")/fixtures.hlsl"
for name in GFX_ROOT OTHER_ROOT COMPUTE_ROOT;do
    "$DXC" -T rootsig_1_1 -E "$name" -Fo "$dir/$name.root" "$hlsl"
done
for spec in vs:vertex ps:pixel ps:alternate gs:geometry ms:triangles cs:compute cs:alternate_compute;do
    name=${spec#*:}
    stage=${spec%%:*}
    "$DXC" -T "${stage}_6_6" -E "$name" -Fo "$dir/$name.dxil" "$hlsl"
    "$DXV" "$dir/$name.dxil" >"$dir/$name.validation" 2>&1 ||{ tail -6 "$dir/$name.validation";exit 1; }
    grep -q 'Validation succeeded.' "$dir/$name.validation"
done
(cd "$dir";sha256sum ./*.root ./*.dxil >shader-inputs.txt)
for fn in compute changed;do
    "$DXC" -T cs_6_6 -E "$fn" -Fo "$dir/root-$fn.dxil" "$(dirname "$0")/compute.hlsl"
    "$DXV" "$dir/root-$fn.dxil" >"$dir/root-$fn.validation" 2>&1 ||{ tail -6 "$dir/root-$fn.validation";exit 1; }
    grep -q 'Validation succeeded.' "$dir/root-$fn.validation"
done
(cd "$dir";sha256sum root-*.dxil >root-compute.txt)
