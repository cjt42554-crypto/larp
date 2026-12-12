#!/usr/bin/env bash
set -euo pipefail

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
package="$work/package"
mkdir -p "$package/linux" "$package/bin" "$work/bin" "$work/proton"
cp linux/run.sh linux/common.sh "$package/linux/"
touch "$work/game.exe" "$package/bin/larp.exe" "$work/proton/proton"

cat > "$work/bin/umu-run" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
[[ $# -eq 3 && $1 == cmd && $2 == /c ]]
batch="${3#Z:}"
[[ -f "${batch//\\//}" ]]
printf '%s\n' "$LARP_FRAME_RATE"
EOF
chmod +x "$work/bin/umu-run"

check_case() {
  local label="$1" ini="$2" override="$3" cap warnings
  local -a cap_env=()
  [[ "$override" == unset ]] || cap_env+=("LARP_FRAME_RATE=$override")

  if [[ "$ini" == absent ]]; then
    rm -f "$package/options.ini"
  else
    printf '%b\n' "$ini" > "$package/options.ini"
  fi

  cap="$(env -i PATH="$work/bin:$PATH" HOME="$HOME" \
    LARP_LINUX_CONFIG=/dev/null LARP_LINUX_DATA="$work/data" \
    LARP_LINUX_CACHE="$work/cache" LARP_LINUX_GPU=amd \
    WINEPREFIX="$work/prefix" PROTONPATH="$work/proton" \
    "${cap_env[@]}" bash "$package/linux/run.sh" \
    --no-tail "$work/game.exe" 2> "$work/stderr")"
  [[ "$cap" =~ ^[0-9]+$ ]]
  warnings="$(grep -c '^warning: .*options\.ini: .*frame_rate' "$work/stderr" || true)"
  printf '%s\t%s\t%s\n' "$label" "$cap" "$warnings"
}

printf 'case\texported_cap\tframe_rate_warnings\n'
for rate in 15 20 25 30 40 60; do
  check_case "file $rate" "frame_rate = $rate" unset
done
check_case 'file missing' absent unset
check_case 'option commented out' '; frame_rate = 20' unset
check_case 'option blank' 'frame_rate =  ' unset
check_case 'file 45' 'frame_rate = 45' unset
check_case 'file default' 'frame_rate = default' unset
check_case 'environment 20 over file 40' 'frame_rate = 40' 20
check_case 'environment 17 over file 45' 'frame_rate = 45' 17
check_case 'empty environment, file 25' 'frame_rate = 25' ''
