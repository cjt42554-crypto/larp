#!/usr/bin/env python3
"""Export one of the signed-zero study candidates and add the standalone measurement module."""
from pathlib import Path
import sys

sources,repo,output=map(lambda p: Path(p).resolve(),sys.argv[1:4])
sys.path.insert(0,str(sources))
from probes import stage,EM,replace
for name in sys.argv[4:]:
    if name not in ("base","guarded","direct","integer","cross"):
        raise ValueError(name)
    stage(repo,output,name)
    dest=output/name/EM
    target=dest/"buffer_tests.rs"
    target.write_text(replace(target.read_text(),"mod gpu {\n","mod gpu {\n    mod chain;\n"))
    folder=dest/"buffer_tests/gpu"
    folder.mkdir(parents=True,exist_ok=True)
    with (folder/"chain.rs").open("xb") as f:
        f.write(Path(__file__).with_name("chain.rs").read_bytes())
