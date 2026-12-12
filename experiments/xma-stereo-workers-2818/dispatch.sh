#!/usr/bin/env bash
# Run only after dispatch.py. Each sample gets a new process. No timing values are used.
set -euo pipefail
d=$(realpath -e "$1")
export LARP_AUDIO_LOCK=0 LARP_XMA_PRIORITY=1
unset LARP_XMA_DUMP LARP_VOICE_LOG COUNT_SCALAR
: "$WINE" "$WINEPREFIX"
export WINEPREFIX WINEDEBUG=-all WINEDLLOVERRIDES="mscoree=d;mshtml=d"
export VK_DRIVER_FILES="$d/absent-driver.json"
unset DISPLAY WAYLAND_DISPLAY VK_ICD_FILENAMES VK_ADD_DRIVER_FILES
export XDG_CACHE_HOME="$d/count-cache" TMPDIR="$d/count-tmp"
mkdir -p "$XDG_CACHE_HOME" "$TMPDIR"
dest="$d/dispatch"
mkdir "$dest"
for host in linux wine;do
  cmd=(taskset -c "${PROBE_CPUS:-4-7}")
  target=host
  if [[ $host == wine ]];then
    cmd+=(xvfb-run -a "$WINE")
    target=x86_64-pc-windows-gnu.exe
  fi
  for arm in base head;do
    exe="$d/count-$host/$arm-plain-$target"
    test -x "$exe"
    for mode in auto scalar;do
      unset COUNT_SCALAR
      if [[ $mode == scalar ]];then export COUNT_SCALAR=1;fi
      for case in idle balanced even odd;do
        for voices in 16 96;do
          if [[ $voices == 16 ]];then ring=12;else ring=4;fi
          log="$dest/$host-$arm-$mode-$case-$voices.txt"
          timeout --kill-after=3 30 "${cmd[@]}" "$exe" "$case" 20 "$voices" "$ring" 4 >"$log" 2>&1 || { tail -12 "$log";exit 1; }
          grep -q '^CALLS ' "$log"
        done
      done
    done
    echo "$host $arm counted"
  done
done
