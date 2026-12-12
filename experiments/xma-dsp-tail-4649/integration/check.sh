#!/usr/bin/env bash
# Run Windows GNU library tests from the three isolated exports prepared by prepare.py.
set -euo pipefail
out="$(realpath -e "${1:?export root}")"
: "${XMA_WINEPREFIX:?select a disposable Wine prefix}"
export WINEPREFIX="$XMA_WINEPREFIX" WINEDEBUG=-all WINEDLLOVERRIDES="mscoree=d;mshtml=d" VK_DRIVER_FILES="$out/no-device.json"
export CARGO_PROFILE_TEST_DEBUG=0 CARGO_INCREMENTAL=0 CARGO_TARGET_DIR="$out/cargo"
export XDG_CACHE_HOME="$out/cache" TMPDIR="$out/tmp" RUST_BACKTRACE=0
mkdir -p "$TMPDIR" "$XDG_CACHE_HOME"
wine=${XMA_WINE:-wine}
path=$(printf '%s' "$TMPDIR" | tr / '\\')
export TEMP="Z:$path" TMP="Z:$path"
unset DISPLAY WAYLAND_DISPLAY VK_ICD_FILENAMES VK_ADD_DRIVER_FILES
printf 'arm\tcrate\tpassed\tfailed\tignored\tfiltered\tbinary_sha256\n' >"$out/suites.tsv"
for arm in original head rebased;do
  cd "$out/$arm"
  for unit in larp-formats larp-hle;do
    file="$out/$arm-$unit"
    # The same profile is used for both crates and all three sources.
    touch "crates/$unit/src/lib.rs"
    cargo test --locked --offline --target x86_64-pc-windows-gnu --lib -j 3 -p "$unit" --no-run --message-format=json >"$file.jsonl" 2>"$file.build" || {
       tail -6 "$file.build"
       jq -r 'select(.reason=="compiler-message" and .message.level=="error")|.message.rendered' "$file.jsonl" |head -24
       exit 1
    }
    exe=$(jq -er --arg name "${unit//-/_}" 'select(.reason=="compiler-artifact" and .target.name==$name and .profile.test and .fresh==false)|.executable' "$file.jsonl")
    cp "$exe" "$file.exe"
    hash=$(sha256sum "$file.exe"|cut -f1 -d' ')
    rc=0
    timeout --kill-after=8 450 xvfb-run -a "$wine" "$file.exe" --test-threads=1 --nocapture >"$file.log" 2>&1 || rc=$?
    if [[ "$arm" == head && "$unit" == larp-hle && "$rc" == 101 ]];then
      grep -Fxq '    modules::xgamesave::crash_tests::a_kept_blob_past_the_link_limit_is_copied' "$file.log"
      grep -Fq 'the temp folder must be on NTFS, which allows 1024 links to a file: ()' "$file.log"
      grep -Eq '^test result: FAILED\..*; 1 failed;' "$file.log"
      echo "Head HLE only: the filesystem accepted link 1025. Recording this as a failure." >&2
    else
      [[ "$rc" == 0 ]] || { tail -12 "$file.log"; exit 1; }
      grep -Eq '^test result: ok\. [1-9][0-9]* passed; 0 failed;' "$file.log"
    fi
    awk -v arm="$arm" -v unit="$unit" -v hash="$hash" 'BEGIN{OFS="\t"} /^test result:/ {print arm,unit,$4,$6,$8,$12,hash}' "$file.log" |tee -a "$out/suites.tsv"
  done
done
for arm in head rebased; do grep -q 'e2e_xma_parity n=6000' "$out/$arm-larp-hle.log";done
for name in resume_rejects_non_finite_samples_without_clobbering_state stereo_pcm_rounds_ties_across_the_vector_tail decoded_stereo_pcm_matches_scalar_on_the_complete_frame;do
   grep -q "test xma::tests::$name " "$out/rebased-larp-formats.log"
done
