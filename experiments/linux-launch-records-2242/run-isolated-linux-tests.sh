#!/usr/bin/env bash
set -euo pipefail

tree="$(realpath -- "${1:?usage: $0 SOURCE_TREE [COMMAND...]}")"
shift

bind_tools=()
for tool in awk bash basename cat chmod cp cut date diff dirname env find grep head id ln ls mkdir mktemp mv nproc pkill readlink realpath rm sed seq sha256sum shellcheck sleep sort stat tail touch tr truncate uname wc; do
  bind_tools+=(--ro-bind "$(command -v "$tool")" "/usr/bin/$tool")
done

if [[ $# -eq 0 ]]; then
  # shellcheck disable=SC2016  # Variables are expanded by Bash inside bwrap.
  set -- bash -c '
    set -euo pipefail
    for script in linux/*.sh linux/tests/*.sh; do
      bash -n "$script"
    done
    printf "bash -n: passed\n"
    shellcheck -s bash linux/*.sh linux/tests/*.sh
    printf "ShellCheck: passed\n"
    status=0
    for script in linux/tests/*.sh; do
      printf "\n%s\n" "$script"
      bash "$script" || status=1
    done
    exit "$status"
  '
fi

# Expose only the Linux scripts and their system utilities to the tests.
exec bwrap --unshare-all --die-with-parent --clearenv \
  --ro-bind /usr/lib /usr/lib --ro-bind /usr/lib64 /usr/lib64 \
  --symlink usr/bin /bin --symlink usr/lib /lib --symlink usr/lib64 /lib64 \
  "${bind_tools[@]}" --ro-bind "$tree/linux" /source/linux \
  --proc /proc --dev /dev --tmpfs /tmp --dir /tmp/home --chdir /source \
  --setenv PATH /usr/bin --setenv HOME /tmp/home --setenv TMPDIR /tmp \
  --setenv LC_ALL C -- "$@"
