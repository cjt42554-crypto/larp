#!/usr/bin/env bash
# Run inside the existing Bubblewrap fixture with only synthetic inputs.
set -euo pipefail
[[ "$HOME" == /tmp/home && -f /source/linux/run.sh ]]
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
package="$work/package"
mkdir -p "$package/linux" "$package/bin" "$work/bin" "$work/proton" "$work/dlss"
cp linux/run.sh linux/common.sh "$package/linux/"
touch "$work/game.exe" "$package/bin/larp.exe" "$work/proton/proton"

cat > "$work/bin/umu-run" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
[[ $# -eq 3 && $1 == cmd && $2 == /c ]]
batch="${3#Z:}"
line="$(sed -n '2p' "${batch//\\//}")"
command="${line%% > *}"
read -r -a argv <<< "$command"
[[ ${argv[1]:-} == run && ${argv[2]:-} == Z:*game.exe && ${argv[3]:-} == --execute ]]
budget=unset
form=unset
count=0
for ((i = 4; i < ${#argv[@]}; i++)); do
  case "${argv[i]}" in
    --stream-budget)
      budget="${argv[i+1]}"
      form=separate
      count=$((count + 1))
      ;;
    --stream-budget=*)
      budget="${argv[i]#*=}"
      form=equals
      count=$((count + 1))
      ;;
  esac
done
env_value() {
  local name="$1"
  if [[ ! -v $name ]]; then
    printf 'unset'
  elif [[ -z "${!name}" ]]; then
    printf 'empty'
  else
    printf '%s' "${!name}"
  fi
}
printf '%s\t%s\t%s\t%s\t%s\t%s\n' \
  "$(env_value LARP_FRAME_RATE)" "$budget" "$form" "$count" \
  "$(env_value LARP_FRAME_GENERATION)" "$(env_value LARP_FRAME_GENERATOR)"
EOF
chmod +x "$work/bin/umu-run"

check() {
  local label="$1" ini="$2" config="$3" expected="$4"
  shift 4
  local trace cap budget form copies generation generator cap_warnings budget_warnings actual
  local -a caller=()
  while [[ $1 != -- ]]; do
    caller+=("$1")
    shift
  done
  shift
  if [[ "$ini" == absent ]]; then
    rm -f "$package/options.ini"
  else
    printf '%b\n' "$ini" > "$package/options.ini"
  fi
  printf '%b\n' "$config" > "$work/linux.env"
  if ! trace="$(env -i PATH="$work/bin:$PATH" HOME="$HOME" \
    LARP_LINUX_CONFIG="$work/linux.env" LARP_LINUX_DATA="$work/data" \
    LARP_LINUX_CACHE="$work/cache" LARP_LINUX_DLSS_DIR="$work/dlss" \
    WINEPREFIX="$work/prefix" PROTONPATH="$work/proton" \
    "${caller[@]}" bash "$package/linux/run.sh" --gpu nvidia --no-tail "$work/game.exe" \
    -- --console series-s "$@" 2> "$work/stderr")"; then
    printf 'launcher failed in %s\n' "$label" >&2
    cat "$work/stderr" >&2
    exit 1
  fi
  IFS=$'\t' read -r cap budget form copies generation generator <<< "$trace"
  cap_warnings="$(grep -c '^warning: .*options\.ini: .*frame_rate' "$work/stderr" || true)"
  budget_warnings="$(grep -c '^warning: .*options\.ini: .*stream_budget' "$work/stderr" || true)"
  actual="$cap $budget $form $copies $cap_warnings $budget_warnings $generation $generator"
  if [[ "$actual" != "$expected" ]]; then
    printf '%s: expected %s, got %s\n' "$label" "$expected" "$actual" >&2
    cat "$work/stderr" >&2
    exit 1
  fi
  printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' \
    "$label" "$cap" "$budget" "$form" "$copies" "$cap_warnings" "$budget_warnings" "$generation" "$generator"
}

printf 'case\tcap\tbudget\tbudget_form\tbudget_copies\tcap_warnings\tbudget_warnings\tframe_generation\tframe_generator\n'
check config-over-file 'frame_rate=15' LARP_FRAME_RATE=30 '30 unset unset 0 0 0 unset unset' --
check caller-over-config 'frame_rate=15' LARP_FRAME_RATE=30 '20 unset unset 0 0 0 unset unset' LARP_FRAME_RATE=20 --
check empty-caller-clears-config 'frame_rate=25' LARP_FRAME_RATE=30 '25 unset unset 0 0 0 unset unset' LARP_FRAME_RATE= --
check empty-caller-invalid-file 'frame_rate=45' LARP_FRAME_RATE=30 '60 unset unset 0 1 0 unset unset' LARP_FRAME_RATE= --
check empty-config 'frame_rate=20' LARP_FRAME_RATE= '20 unset unset 0 0 0 unset unset' --
check invalid-caller-forwarded 'frame_rate=25' LARP_FRAME_RATE=30 'invalid unset unset 0 0 0 unset unset' LARP_FRAME_RATE=invalid --
check invalid-config-forwarded 'frame_rate=25' LARP_FRAME_RATE=invalid 'invalid unset unset 0 0 0 unset unset' --
check crlf-case-duplicate-section 'FRAME_RATE=15\r\nframe_Rate=25 # cap\r\n[picture]\r\nframe_rate=40\r' '' \
  '25 unset unset 0 0 0 unset unset' --

for value in 1 1048575 1048576; do
  check "budget-$value" "frame_rate=20\nstream_budget=$value" '' "20 $value separate 1 0 0 unset unset" --
done
for value in 0 -1 +1 01 1048577 9999999 10000000 18446744073709551617; do
  check "budget-rejected-$value" "frame_rate=20\nstream_budget=$value" '' '20 unset unset 0 0 1 unset unset' --
done
printf -v very_long '%0256d' 1
very_long="${very_long//0/9}"
check budget-256-digits "frame_rate=20\nstream_budget=$very_long" '' '20 unset unset 0 0 1 unset unset' --
check budget-default 'frame_rate=20\nstream_budget=default' '' '20 unset unset 0 0 0 unset unset' --
check budget-blank 'frame_rate=20\nstream_budget=   ' '' '20 unset unset 0 0 0 unset unset' --
check budget-missing absent '' '60 unset unset 0 0 0 unset unset' --
check budget-cli-separate 'frame_rate=20\nstream_budget=1048576' '' '20 1800 separate 1 0 0 unset unset' -- --stream-budget 1800
check budget-cli-equals 'frame_rate=20\nstream_budget=1048576' '' '20 1800 equals 1 0 0 unset unset' -- --stream-budget=1800
check budget-cli-with-invalid-file 'frame_rate=20\nstream_budget=1048577' '' '20 1800 equals 1 0 1 unset unset' -- --stream-budget=1800

touch "$work/dlss/nvngx_dlss.dll" "$work/dlss/nvngx_dlssg.dll"
check fg-dlssg-default 'frame_rate=25\nstream_budget=1048576' '' '25 1048576 separate 1 0 0 2x unset' --
check fg-explicit-fsr 'frame_rate=25\nstream_budget=1048576' '' '25 1048576 separate 1 0 0 2x fsr' LARP_FRAME_GENERATOR=fsr --
check fg-explicit-multiplier 'frame_rate=25\nstream_budget=1048576' '' '25 1048576 separate 1 0 0 4x unset' LARP_FRAME_GENERATION=4x --
check fg-explicit-empty-generator 'frame_rate=25\nstream_budget=1048576' '' '25 1048576 separate 1 0 0 2x empty' LARP_FRAME_GENERATOR= --
rm "$work/dlss/nvngx_dlssg.dll"
check fg-no-dlssg 'frame_rate=25\nstream_budget=1048576' '' '25 1048576 separate 1 0 0 unset unset' --
