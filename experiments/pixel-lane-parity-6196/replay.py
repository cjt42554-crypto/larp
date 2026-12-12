#!/usr/bin/env python3
"""Exercise the same integration test on either side of the inline-storage change."""
from pathlib import Path
from tempfile import TemporaryDirectory
import os
import hashlib
import subprocess as sp
import sys

HERE=Path(__file__).resolve().parent
PINS={"before":"1598d6cd90e659fe5b4ceccee1791e93993a7c25","after":"51ad22eaddbe897953f95523ba9ed7052b0bf22c"}
TEST="crates/larp-shader/tests/perf_parity.rs"


def harness(repo,fix):
    base=sp.check_output(["git","-C",repo,"show",PINS["after"]+":"+TEST],text=True)
    if fix:
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/TEST
            path.parent.mkdir(parents=True)
            path.write_text(base)
            sp.run(["git","apply","--whitespace=error-all",HERE/"target-signature.patch"],cwd=tmp,check=True)
            base=path.read_text()
    mark='        let hex = hash.to_hex();'
    if base.count(mark)!=1:
        raise ValueError(mark)
    base=base.replace(mark,mark+"""
        if let Some(dir) = std::env::var_os("PARITY_DXIL_DIR") {
            std::fs::write(std::path::Path::new(&dir).join(format!("{name}.dxil")), &shader.dxil).unwrap();
        }""")
    return base+(HERE/os.environ.get("PARITY_BODY","vcc-diagnostic.rs")).read_text()


def build(repo,out,arm):
    source=harness(repo,os.environ.get('FIX_TARGET')=='1')
    pin=PINS[arm]
    dest=out/arm
    dest.mkdir()
    target=Path(os.environ.get("CARGO_TARGET_DIR",out/"target")).resolve()
    with TemporaryDirectory(dir=out,prefix="trial-") as tmp:
        tree=Path(tmp)
        with sp.Popen(["git","-C",repo,"archive",pin],stdout=sp.PIPE) as proc:
            sp.run(["tar","-C",tree,"-xf","-"],stdin=proc.stdout,check=True)
            if proc.wait():
                raise RuntimeError("git archive failed")
        (tree/TEST).write_text(source)
        for file in (tree/"crates").rglob("*.rs"):
            file.touch()
        env={k:v for k,v in os.environ.items() if not k.startswith("LARP_")}
        env.update(PARITY_DXIL_DIR=str(dest),CARGO_TARGET_DIR=str(target),CARGO_PROFILE_TEST_DEBUG="0",
                   CARGO_INCREMENTAL="0",CARGO_NET_OFFLINE="true")
        for name,flags in [("wave32_and_wave64_dxil_parity",[]),("repeated_register_operand_parity",["--ignored"])]:
            cmd=["cargo","test","--offline","--locked","-j","3","-p","larp-shader","--test","perf_parity",name,
                 "--",*flags,"--exact","--nocapture","--test-threads=1"]
            log=dest/(name+".log")
            with log.open("x") as f:
                rc=sp.run(cmd,cwd=tree,env=env,stdout=f,stderr=sp.STDOUT,timeout=300)
            text=log.read_text()
            if rc.returncode or "test result: ok. 1 passed;" not in text:
                raise RuntimeError(arm+"\n"+text[-1800:])
            if not flags and "Compiling larp-shader" not in text:
                raise RuntimeError("library was not rebuilt")
        print(arm,pin,hashlib.sha256(source.encode()).hexdigest(),flush=True)


if __name__=="__main__":
    repo,out=[Path(s).resolve() for s in sys.argv[1:3]]
    out.mkdir(exist_ok=True)
    for arm in sys.argv[3:] or PINS:
        build(repo,out,arm)
