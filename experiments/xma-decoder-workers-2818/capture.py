#!/usr/bin/env python3
"""Collect one profile's summaries only after verifying source and executable receipts locally."""
from pathlib import Path
import json
from hashlib import sha256
import sys

def collect(run,out):
    out.mkdir()
    records=sorted((run/"bin").glob("*.json"))
    summaries=sorted(run.glob("*/summary.tsv"))
    if len(records)!=12 or len(summaries)!=22:
        raise ValueError((len(records),len(summaries)))
    for path in records:
        rec=json.loads(path.read_text())
        exe=path.with_suffix(".exe" if rec["build_target"]=="x86_64-pc-windows-gnu" else "")
        if sha256(exe.read_bytes()).hexdigest()!=rec["binary_sha256"]:
            raise ValueError(exe.name)
    paths=[(src,out/"measurements"/src.relative_to(run)) for src in records+summaries]
    files=[p for folder in ("check-basic","check-refill","check-single") for p in (run/folder).glob("*.tsv")]
    for f in files+[run/"check-raw.tsv"]:
        paths.append((f,out/f.relative_to(run)))
    for src,dst in paths:
        if not src.is_file() or src.is_symlink() or src.suffix not in (".tsv",".json"):
            raise ValueError(src.name)
        dst.parent.mkdir(exist_ok=True,parents=True)
        with dst.open("xb") as writer:
            writer.write(src.read_bytes())
    print("Verified 12 executables and copied",len(paths),"summary files")


if __name__=="__main__":
    collect(Path(sys.argv[1]).resolve(),Path(sys.argv[2]).resolve())
