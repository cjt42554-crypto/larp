#!/usr/bin/env python3
"""Prepare isolated exports with a single test inside the real manifest test module."""

from pathlib import Path
from hashlib import sha256
import subprocess as sp
import sys

KIT=Path(__file__).resolve().parent
PINS = {
    "main": "35746f06691f80007b0e9f7753aaadeacc196983",
    "6192": "4b92c07c467209639a1ffe6aa80d15fd2bcb66fe",
    "6194": "2c455ccada7851e2b0cd8fd090f9874c0c228eb2",
    "5928": "5276e1a3fad2c0b490b7884bbde510fb8d76f70b",
    "5926": "4038282aa0e6d59be65000b39a72b619a2ca404e",
    "5983": "033221e4deef244b90663011620250c23b8f1e83",
}
SRC="crates/larp-gpu/src/pipeline/manifest.rs"


def install(out):
    path=out/SRC
    text=path.read_text()
    old=sha256(path.read_bytes()).hexdigest()
    anchor="    fn parts() -> Parts {"
    if text.count(anchor)!=1:
        raise RuntimeError("expected one manifest test constructor")
    v2="const SCOPE: usize" in text
    code=(KIT/"entry.rs").read_text()
    code=code.replace("__ROW__", "(key, [9; SCOPE], blob)" if v2 else "(key, blob)")
    code=code.replace("__VALUE__", "([9; SCOPE], blob)" if v2 else "blob")
    path.write_text(text.replace(anchor, code+"\n"+anchor))
    return ("v2" if v2 else "v1",old,sha256(path.read_bytes()).hexdigest())


def prepare(repo, out, name):
    pin = PINS[name]
    out.mkdir()
    with sp.Popen(["git","-C",repo,"archive",pin], stdout=sp.PIPE) as child:
        sp.run(["tar","-xf","-","-C",out],stdin=child.stdout,check=True)
        if child.wait():
            raise RuntimeError("Git export failed")
    print(name,pin,*install(out),sep="\t")


if __name__=="__main__":
    repo, out, name = sys.argv[1:]
    prepare(Path(repo).resolve(),Path(out).resolve(),name)
