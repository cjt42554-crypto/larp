# SPDX-License-Identifier: GPL-3.0-or-later
"""Compare core cap behavior and the launcher's real exported value."""
import os
from pathlib import Path
import subprocess


ROOT = Path(__file__).resolve().parent
WITNESS = ROOT / "cap-witness"
LAUNCH = ROOT / "linux-excerpt.sh"
UNCHANGED = ROOT / "linux-no-auto-cap.sh"
OPTIONS_PR = ROOT / "linux-2242-excerpt.sh"
CONFIG = ROOT / "synthetic-linux.env"
SETTINGS = ROOT / "synthetic-settings.ini"
PACKAGE = ROOT / "synthetic-package"
OPTIONS = PACKAGE / "options.ini"


def trial(role, stage, saved, cap, locked, caller=None, config="", shim=None, options=None, warning=False):
    CONFIG.write_text(config)
    if options is None:
        OPTIONS.unlink(missing_ok=True)
    else:
        OPTIONS.write_text(options)
    env = {
        "PATH": os.defpath,
        "LARP_LINUX_CONFIG": str(CONFIG),
        "LARP_LINUX_DATA": str(ROOT / "synthetic-data"),
        "LARP_LINUX_CACHE": str(ROOT / "synthetic-cache"),
        "REPO_ROOT": str(PACKAGE),
    }
    if caller is not None:
        env["LARP_FRAME_RATE"] = caller
    call = [str(WITNESS), stage, str(SETTINGS)]
    if stage == "edit":
        call.append(str(saved))
    if shim is not None:
        call = ["bash", "-c", 'source "$1"; shift; exec "$@"', "fixture-launch", str(shim), *call]
    proc = subprocess.run(call, cwd=ROOT, env=env, check=True, capture_output=True, text=True, timeout=10)
    lines = [line.removeprefix("audit\t") for line in proc.stdout.splitlines() if line.startswith("audit\t")]
    assert len(lines) == 1, proc.stdout
    recovered, shown, fixed, effective, interval = lines[0].split("\t")
    assert (recovered, shown, fixed) == (str(saved), str(cap), str(locked).lower()), (role, lines)
    assert (int(effective), int(interval)) == (cap, 1_000_000_000 // cap), (role, lines)
    assert f"frame_rate = {saved}" in SETTINGS.read_text().splitlines()
    actual_warning = "frame_rate is 30, 40 or 60" in proc.stderr
    assert actual_warning == warning, (role, proc.stderr)
    print(f"{role}\t{lines[0]}\t{str(actual_warning).lower()}")


def main():
    (out, line) = (LAUNCH.read_text(), 'export LARP_FRAME_RATE="${LARP_FRAME_RATE:-60}"\n')
    assert out.count(line) == 1
    UNCHANGED.write_text(out.replace(line, ""))
    PACKAGE.mkdir(exist_ok=True)
    print("case\tsaved_choice\tdisplayed\tenvironment_locked\tclock_cap\tinterval_ns\toptions_warning")
    for cap in [15, 20, 25, 30, 40, 60]:
        SETTINGS.write_text("[picture]\nframe_rate = default\n")
        trial(f"F10_edit_{cap}", "edit", cap, cap, False)
        trial(f"direct_restart_{cap}", "reload", cap, cap, False)

    SETTINGS.write_text("[picture]\nframe_rate = 15\n")
    trial("launcher_unset", "reload", 15, 60, True, shim=LAUNCH)
    trial("launcher_empty_caller", "reload", 15, 60, True, caller="", shim=LAUNCH)
    trial("launcher_empty_config", "reload", 15, 60, True, config="LARP_FRAME_RATE=''\n", shim=LAUNCH)
    trial("launcher_config_25", "reload", 15, 25, True, config="LARP_FRAME_RATE=25\n", shim=LAUNCH)
    trial("launcher_caller_20", "reload", 15, 20, True, caller="20", config="LARP_FRAME_RATE=25\n", shim=LAUNCH)
    trial("direct_empty_caller", "reload", 15, 15, False, caller="")
    trial("launcher_omit_default_unset", "reload", 15, 15, False, shim=UNCHANGED)
    trial("launcher_omit_default_empty", "reload", 15, 15, False, caller="", shim=UNCHANGED)
    trial("launcher_omit_default_config_25", "reload", 15, 25, True, config="LARP_FRAME_RATE=25\n", shim=UNCHANGED)
    trial("launcher_omit_default_caller_20", "reload", 15, 20, True, caller="20",
          config="LARP_FRAME_RATE=25\n", shim=UNCHANGED)
    trial("2242_missing_options", "reload", 15, 60, True, shim=OPTIONS_PR)
    trial("2242_empty_options", "reload", 15, 60, True, shim=OPTIONS_PR, options="")
    trial("2242_only_budget", "reload", 15, 60, True, shim=OPTIONS_PR, options="stream_budget = 2500\n")
    trial("2242_commented_frame_rate", "reload", 15, 60, True, shim=OPTIONS_PR, options="; frame_rate = 40\n")
    trial("2242_blank_frame_rate", "reload", 15, 60, True, shim=OPTIONS_PR, options="frame_rate =\n")
    trial("2242_explicit_default", "reload", 15, 60, True, shim=OPTIONS_PR, options="frame_rate = default\n", warning=True)
    for cap in [15, 20, 25]:
        trial(f"2242_low_options_{cap}", "reload", 15, 60, True, shim=OPTIONS_PR,
              options=f"frame_rate = {cap}\n", warning=True)
    for cap in [30, 40, 60]:
        trial(f"2242_valid_options_{cap}", "reload", 15, cap, True, shim=OPTIONS_PR,
              options=f"FRAME_RATE = {cap} ; inline comment\r\n")
    trial("2242_env20_over_options40", "reload", 15, 20, True, shim=OPTIONS_PR,
          caller="20", options="frame_rate = 40\n")
    trial("2242_env20_over_rejected_options25", "reload", 15, 20, True, shim=OPTIONS_PR,
          caller="20", options="frame_rate = 25\n")
    trial("2242_env_config25_over_options40", "reload", 15, 25, True, shim=OPTIONS_PR,
          config="LARP_FRAME_RATE=25\n", options="frame_rate = 40\n")


if __name__ == "__main__":
    main()
