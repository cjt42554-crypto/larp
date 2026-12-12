#!/usr/bin/env python3
"""Keep the emitter identical while varying only the two cache identity additions."""
from pathlib import Path
from probes import PIN, HERE, EM, replace
import subprocess as sp
import sys

repo,out=map(lambda x:Path(x).resolve(),sys.argv[1:])
root="crates/larp-gpu/src/"
for tag in ("keyed","unkeyed"):
    d=out/tag
    d.mkdir()
    with sp.Popen(["git","-C",repo,"archive",PIN],stdout=sp.PIPE) as child:
        sp.run(["tar","-xf","-","-C",d],stdin=child.stdout,check=True)
        if child.wait():
            raise RuntimeError("failed export")
    options=[] if tag=="keyed" else ["--exclude="+root+"shader_cache.rs","--exclude="+root+"pipeline/manifest.rs"]
    sp.run(["git","-C",d,"apply","--whitespace=error-all",*options,HERE/"guarded.patch"],check=True)
    for parent,name in (("shader_cache","cache"),("pipeline/manifest","manifest")):
        target=d/root/parent
        target.mkdir(exist_ok=True,parents=True)
        with (target/"profile_test.rs").open("xb") as f:
            f.write((HERE/(name+"-probe.rs")).read_bytes())
        with target.with_suffix(".rs").open("a") as f:
            f.write("\n#[cfg(test)]\nmod profile_test;\n")
    f=d/(EM+"buffer_tests.rs")
    source=f.read_text()
    code=(HERE/"strict.rs").read_text()
    code=replace(code,"@REVISION@",tag)
    code=replace(code,"@HAS_GATE@","true")
    code=replace(code,"@OVERRIDE@","lower::TEST_LEGACY_MUL_FORM.set(None);")
    code=replace(code,"@ENABLED@","lower::legacy_mul_selects_operands()")
    code=replace(code,'label: "amd-wave64-form-off", nvidia: false, max_wave: 64, amd_on_wine: false',
                 'label: "amd-unknown", nvidia: false, max_wave: 0, amd_on_wine: true')
    marker="    mod host_float_tests {\n        use super::*;\n"
    f.write_text(replace(source,marker,marker+"\n"+code))
    assert (d/(EM+"lower.rs")).read_bytes()==(out/"guarded"/(EM+"lower.rs")).read_bytes()
    print(tag,flush=True)
