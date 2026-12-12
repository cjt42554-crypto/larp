#!/usr/bin/env bash
# Executed inside a private mount and PID namespace by check-launch.sh.
set -euo pipefail
[[ "$HOME" == /tmp/home && -f /fixture/cap-witness ]]
mkdir -p /tmp/bin /tmp/pkg/{bin,linux} /tmp/proton /tmp/data /tmp/logs
touch /tmp/game.exe /tmp/proton/proton /tmp/pkg/bin/larp.exe
cat > /tmp/bin/umu-run <<'STUB'
#!/usr/bin/env bash
set -euo pipefail
if [[ "${1:-}" == reg ]]; then
    exit 0
fi
[[ $# == 3 && $1 == cmd && $2 == /c ]]
batch="${3#Z:}"
[[ -s "${batch//\\//}" ]]
printf '%s\t' "${LARP_FRAME_RATE-unset}" > /tmp/reached
/fixture/cap-witness reload /tmp/save.ini > /tmp/witness
grep "^audit" /tmp/witness >> /tmp/reached
STUB
chmod +x /tmp/bin/umu-run
export PATH="/tmp/bin:$PATH" LARP_LINUX_CONFIG=/tmp/test.env
export LARP_LINUX_DATA=/tmp/data LARP_LINUX_CACHE=/tmp/cache LARP_LINUX_GPU=amd
export WINEPREFIX=/tmp/prefix PROTONPATH=/tmp/proton
cd /tmp/pkg
printf '[picture]\nframe_rate = default\n' > /tmp/save.ini
/fixture/cap-witness edit /tmp/save.ini 15 >/dev/null
grep -qx 'frame_rate = 15' /tmp/save.ini

check_cap() {
    local label="$1" ini="$2" caller="$3" wanted="$4" warnings="$5" config="${6:-}"
    local exported tag saved displayed locked cap interval lines
    local -a vars=()
    if [[ "$ini" == absent ]]; then
        if [[ -f options.ini ]]; then unlink options.ini; fi
    else
        printf '%b\n' "$ini" > options.ini
    fi
    printf '%s\n' "$config" > /tmp/test.env
    if [[ "$caller" != unset ]]; then vars+=("LARP_FRAME_RATE=$caller"); fi
    : >/tmp/reached
    if ! env "${vars[@]}" bash linux/run.sh --dry-run --no-tail /tmp/game.exe > /tmp/stdout 2> /tmp/stderr; then
        printf 'Launcher failed in %s %s\n' "$variant" "$label" >&2
        cat /tmp/stdout /tmp/stderr >&2
        exit 1
    fi
    IFS=$'\t' read -r exported tag saved displayed locked cap interval </tmp/reached
    lines=$(grep -c '^warning: .*options\.ini: .*frame_rate' /tmp/stderr || true)
    if [[ "$exported" != "$wanted" || "$tag" != audit || "$saved" != 15 || "$displayed" != "$wanted" ||
          "$locked" != true || "$cap" != "$wanted" || "$interval" != "$((1000000000 / wanted))" ||
          "$lines" != "$warnings" ]]; then
        printf 'Failure in %s %s\n' "$variant" "$label" >&2
        cat /tmp/reached /tmp/stderr >&2
        exit 1
    fi
    grep -qx 'frame_rate = 15' /tmp/save.ini
    printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' \
        "$variant" "$label" "$exported" "$saved" "$displayed" "$locked" "$cap" "$interval" "$lines"
}

printf 'variant\tcase\texported\tsaved\tdisplayed\tlocked\tclock_cap\tinterval_ns\twarnings\n'
for variant in before after; do
    cp "/fixture/$variant/run.sh" "/fixture/$variant/common.sh" linux/
    for rate in 15 20 25 30 40 60; do
        if [[ "$variant" == before && "$rate" -lt 30 ]]; then
            check_cap "choice-$rate" "frame_rate = $rate" unset 60 1
        else
            check_cap "choice-$rate" "frame_rate = $rate" unset "$rate" 0
        fi
    done
    new=25
    warn=0
    if [[ "$variant" == before ]]; then new=60; warn=1; fi
    check_cap missing absent unset 60 0
    check_cap default 'frame_rate = default' unset 60 1
    check_cap invalid 'frame_rate = 45' unset 60 1
    check_cap commented '; frame_rate = 20' unset 60 0
    check_cap blank 'frame_rate =' unset 60 0
    check_cap crlf 'Frame_Rate = 25 ; cap\r' unset "$new" "$warn"
    check_cap duplicate 'frame_rate=30\nframe_rate=25' unset "$new" "$warn"
    check_cap section 'frame_rate=25\n[picture]\nframe_rate=40' unset "$new" "$warn"
    check_cap section-only '[picture]\nframe_rate=25' unset 60 0
    check_cap empty-caller 'frame_rate=25' '' "$new" "$warn"
    check_cap caller-first 'frame_rate=40' 20 20 0
    check_cap config-first 'frame_rate=40' unset 25 0 LARP_FRAME_RATE=25
    check_cap explicit-override 'frame_rate=25' 20 20 0 LARP_FRAME_RATE=30
    check_cap independent-budget 'stream_budget=2500\nframe_rate=25' unset "$new" "$warn"
done
