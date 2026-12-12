#!/usr/bin/env python3
"""Test both unmodified Linux library exports."""
from pathlib import Path
import os
import subprocess as sp
import sys
from tempfile import TemporaryDirectory
from stage import PARENT,HEAD

ROOT=Path(__file__).resolve().parent
PINS={"main":PARENT,"head":HEAD}


def test(repo,out,label):
    pin=PINS[label]
    with TemporaryDirectory(dir=out) as tmp:
        source=Path(tmp)
        with sp.Popen(["git","-C",repo,"archive",pin],stdout=sp.PIPE) as child:
            sp.run(["tar","-C",source,"-xf","-"],stdin=child.stdout,check=True)
            if child.wait():
                raise RuntimeError("failed to read pin")
        for path in (source/"crates/larp-shader").rglob("*.rs"):
            path.touch()
        env=os.environ.copy()
        env.update(CARGO_INCREMENTAL="0",CARGO_TARGET_DIR=str(out/"target"),CARGO_PROFILE_TEST_DEBUG="0",
                   CARGO_NET_OFFLINE="true")
        with (out/(label+".txt")).open("x") as f:
            sp.run(["cargo","test","--lib","--locked","--offline","-j","3","-p","larp-shader",
                    "--","--test-threads=2"],cwd=source,env=env,stdout=f,stderr=sp.STDOUT,check=True)
        text=(out/(label+".txt")).read_text()
        if "Compiling larp-shader" not in text or "test result: ok." not in text:
            raise RuntimeError("expected a new compiler invocation and passing tests")
        print(label,pin,next(line for line in text.splitlines() if line.startswith("test result: ")),flush=True)


if __name__=="__main__":
    repo,out=map(lambda s:Path(s).resolve(),sys.argv[1:3])
    out.mkdir(exist_ok=True)
    for label in sys.argv[3:] or ("main","head"):
        test(repo,out,label)
