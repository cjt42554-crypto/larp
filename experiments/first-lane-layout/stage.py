"""Test input for ordinary first-lane reads and two production candidates."""
import subprocess as sp
from pathlib import Path
from hashlib import sha256
import dimension

HERE=Path(__file__).resolve().parent
MAIN="aad142541251e01b348beb1e5ea20ed6cae6f83e"
PREVIOUS="06e8798f3e9c76b8ba8e75fde53cc263900c2fde"
EM=Path("crates/larp-shader/src/emit")


def stage(repo,dest,arm):
    name=arm.removesuffix("-debug").removesuffix("-opt")
    patch={"upstream":None,"numeric":"aware","prototype":"experiment","bounded":"bounded",
           "wave-parent":None,"wave-red":"new-tests","wave-green":"fix"}[name]
    origin=PREVIOUS if name.startswith("wave-") else MAIN
    with sp.Popen(["git","-C",repo,"archive",origin],stdout=sp.PIPE) as process:
        sp.run(["tar","-C",dest,"-xf","-"],stdin=process.stdout,check=True)
        if process.wait():
            raise RuntimeError("export failure")
    if patch:
        sp.run(["git","-C",dest,"apply","--whitespace=error-all",HERE/(patch+".patch")],check=True)
    if name.startswith("wave-"):
        files=("lower.rs","partial_wave_tests.rs","alike.rs","buffer_tests.rs")
        return [origin,*[sha256((dest/EM/f).read_bytes()).hexdigest() for f in files]]
    buf=dest/EM/"buffer_tests.rs"
    lookup=dimension.rust_words(list(dimension.collect("clang-21")))
    assert lookup.rstrip()==(HERE/"words.txt").read_text().rstrip()
    buf.write_text(dimension.insert(buf.read_text(),lookup))
    return [MAIN,*[sha256((dest/EM/f).read_bytes()).hexdigest() for f in ("lower.rs","alike.rs","buffer_tests.rs")]]
