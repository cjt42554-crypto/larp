#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Show the two required changes relative to Git's automatic combination."""

import difflib
from pathlib import Path
import re

from verify_input import HERE, INPUT, func, git


def main():
    path = f"{INPUT}/mouse.rs"
    repo = HERE / "full-history"
    a = (HERE / "meta/merge-3247-3173.txt").read_text().splitlines()
    b = (HERE / "meta/merge-3173-3247.txt").read_text().splitlines()
    assert a == b and len(a) == 1 and re.fullmatch(r"[0-9a-f]{40}", a[0]), (a, b)
    original = git(repo, "show", f"{a[0]}:{path}")
    output = HERE / "integration"
    output.mkdir(exist_ok=True)
    (output / "git-auto.rs").write_text(original, encoding="utf-8")

    # The #3173 signature adds yield_radio. Preserve the #3247 tests' original
    # contexts by supplying false. No other call site uses this old signature.
    names = ("classic_ctrl_sends_b_while_driving_and_in_cinematic_vehicle_menus",
             "modern_ctrl_still_suppresses_horn_while_leaning")
    signatures = original
    changed = 0
    for name in names:
        test = func(original, name, "    ")
        adapted, n = re.subn(r"(eval_buttons\(&cfg, &(?:ctrl|shift), 0, true, (?:false|true), false)\)",
                            r"\1, false)", test)
        signatures = signatures.replace(test, adapted)
        changed += n
    assert changed == 6, changed
    (output / "signatures-only.rs").write_text(signatures, encoding="utf-8")

    driving = func(signatures, "apply_driving_overrides")
    old = "        *left_y = on(0x10) - on(0x11);\n    }\n}"
    new = "    }\n    if !cinematic {\n        *left_y = on(0x10) - on(0x11);\n    }\n}"
    assert driving.count(old) == 1
    combined = signatures.replace(driving, driving.replace(old, new))
    (output / "combined.rs").write_text(combined, encoding="utf-8")
    patch = difflib.unified_diff(original.splitlines(keepends=True), combined.splitlines(keepends=True),
                                 fromfile=f"a/{path}", tofile=f"b/{path}")
    (output / "integration.patch").write_text("".join("\n" if line == " \n" else line for line in patch), encoding="utf-8")


if __name__ == "__main__":
    main()
