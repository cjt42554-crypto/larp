#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Instrument the same native CreateHeap point in two separate source snapshots."""

import argparse
from hashlib import sha256
from pathlib import Path
import shutil
import subprocess
import tarfile

BASE = "fa29b64edab86746ee7b1dbbb99984b42e517077"
BASE_BLOB = "9316b32"
PATCH_SHA = "38909f50823454fa7d0b246d1e4d7b6d22109a3e824b30766d9bf7057c6977b2"
HEAPS = Path("crates/larp-gpu/src/heaps.rs")

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("repo", type=Path)
parser.add_argument("root", choices=("src-base", "src-candidate"))
args = parser.parse_args()
lab = Path(__file__).resolve().parent
destination = lab / args.root
destination.mkdir()

with subprocess.Popen(["git", "-C", args.repo, "archive", BASE], stdout=subprocess.PIPE) as proc:
    with tarfile.open(fileobj=proc.stdout, mode="r|") as stream:
        stream.extractall(destination, filter="data")
    assert proc.wait() == 0

source = destination / HEAPS
if args.root == "src-candidate":
    data = (lab / "heaps-candidate.rs").read_bytes()
    assert sha256(data).hexdigest() == PATCH_SHA
    source.write_bytes(data)
else:
    blob = subprocess.check_output(["git", "hash-object", source], text=True).strip()
    assert blob.startswith(BASE_BLOB), blob

text = source.read_text()
hook = "    let made = unsafe { device.CreateHeap(&desc, &mut heap) };"
assert text.count(hook) == 1
instrumented = text.replace(hook, "    #[cfg(test)]\n    fit_bench::count_native_creation();\n" + hook)
source.write_text(instrumented + '\n#[cfg(test)]\n#[path = "heap_fit_cost.rs"]\nmod fit_bench;\n')
shutil.copyfile(lab / "heap_fit_cost.rs", source.with_name("heap_fit_cost.rs"))
