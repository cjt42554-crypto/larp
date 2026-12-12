#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Copy a compiled Larp shader-replace tree for a formula-only A/B."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat

FORMULA = "0aa7934094794dbf.compute"
WIDE = "heap-2097152/"
FORMULA_FILES = {
    prefix + FORMULA + ".dxil"
    for prefix in ("", WIDE, "nvidia-od/", "nvidia-od/" + WIDE, "rt-counts/", "rt-counts/" + WIDE)
} | {FORMULA + ".interface", FORMULA + ".views"}


def sha256(path):
    with path.open("rb") as data:
        return hashlib.file_digest(data, "sha256").hexdigest()


def require_real_entry(path, is_dir):
    info = path.lstat()
    matches = stat.S_ISDIR if is_dir else stat.S_ISREG
    windows_reparse = getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    if not matches(info.st_mode) or windows_reparse:
        raise ValueError(f"expected a regular {'directory' if is_dir else 'file'} at {path}")


def listing_error(error):
    raise error


def split(source, destination):
    source = source.resolve(strict=True)
    destination = destination.resolve()
    if destination.is_relative_to(source):
        raise ValueError("choose an output directory outside the replacement tree")
    require_real_entry(source, is_dir=True)
    formula = source / (FORMULA + ".dxil")
    if not formula.is_file():
        raise ValueError(f"the compiled replacement tree needs its root {formula.name}")
    require_real_entry(formula, is_dir=False)

    destination.mkdir()
    try:
        on = destination / "formula-on"
        off = destination / "formula-off"
        shared = {}
        formula_only = {}
        for parent, directories, files in os.walk(source, onerror=listing_error):
            directory = Path(parent)
            relative = directory.relative_to(source)
            (on / relative).mkdir()
            (off / relative).mkdir()
            for name in directories:
                require_real_entry(directory / name, is_dir=True)
            for name in files:
                incoming = directory / name
                require_real_entry(incoming, is_dir=False)
                path = relative / name
                key = path.as_posix()
                shutil.copyfile(incoming, on / path)
                digest = sha256(on / path)
                if key.casefold() in FORMULA_FILES:
                    formula_only[key] = digest
                    continue
                shutil.copyfile(on / path, off / path)
                if sha256(off / path) != digest:
                    raise OSError(f"the two copies of {key} differ")
                shared[key] = digest

        if FORMULA + ".dxil" not in formula_only:
            raise ValueError(f"the root filename must be exactly {formula.name}")
        manifest = {"shared_sha256": shared, "formula_on_only_sha256": formula_only}
        (destination / "manifest.json").write_text(
            json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
    except BaseException:
        shutil.rmtree(destination)
        raise
    return len(shared), len(formula_only)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="compiled shader-replace folder")
    parser.add_argument("destination", type=Path, help="a new directory outside source")
    args = parser.parse_args()
    try:
        shared, formula_only = split(args.source, args.destination)
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")
    print(f"Copied {shared} common files and {formula_only} formula-only files")


if __name__ == "__main__":
    main()
