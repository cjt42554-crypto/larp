#!/usr/bin/env bash
# Usage: series.sh GRID EXE SERIES CONTROL CANDIDATE ROUNDS
set -euo pipefail
kit=$(cd "$(dirname "$0")" && pwd)
grid=$(realpath -e "$1")
exe=$(realpath -e "$2")
label=$3; control=$4; candidate=$5; n=$6
[[ $label =~ ^[a-z0-9]+$ && $control =~ ^[a-z0-9-]+$ && $candidate =~ ^[a-z0-9-]+$ ]]
[[ $n =~ ^[1-9][0-9]*$ ]]
test "$control" != "$candidate"
test -d "$PROBE_PREFIX"
: "$WINE" "$NVIDIA_ICD" "$RADEON_ICD"
for ((i=0; i<n; i++));do
    if ((i%2));then cards=(radeon nvidia);phase=reverse;else cards=(nvidia radeon);phase=time;fi
    if ((i%4==1 || i%4==2));then pair=("$candidate" "$control");else pair=("$control" "$candidate");fi
    for card in "${cards[@]}";do
        if [[ $card == nvidia ]];then export PROBE_ICD="$NVIDIA_ICD";else export PROBE_ICD="$RADEON_ICD";fi
        test -s "$PROBE_ICD"
        bash "$kit/clock.sh" "$grid" "$exe" "$phase" "$card" "$label-$i" "${pair[@]}"
    done
done
python3 -B "$kit/pairs.py" "$grid" "$label" "$control" "$candidate" "$n" "$grid/$label.tsv"
