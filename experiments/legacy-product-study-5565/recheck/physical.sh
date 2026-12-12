#!/usr/bin/env bash
set -euo pipefail
out=$(realpath -e "$1")
here=$(cd "$(dirname "$0")" && pwd)
export LEGACY_FILTER=emit::buffer_tests::gpu::legacy_mul_of_zero_is_plus_zero_whatever_the_signs
for card in radeon nvidia;do
    if [[ $card == radeon ]];then
        export LEGACY_ICD="$RADEON_DRIVER" LEGACY_DEVICE='Found device: AMD .*RADV'
    else
        export LEGACY_ICD="$NVIDIA_DRIVER" LEGACY_DEVICE='Found device: NVIDIA .*5060'
    fi
    for n in 1 2 3 4;do
        arms=(mainline signed)
        if (( n%2==0 ));then arms=(signed mainline);fi
        bash "$here/../fix/suite.sh" "$out" "sign-$card-$n" "${arms[@]}"
    done
done
