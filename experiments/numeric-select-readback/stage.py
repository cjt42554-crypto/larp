"""Instrument the exact stock adapter harness in an isolated source export."""
from hashlib import sha256
from pathlib import Path
import subprocess as sp

HERE=Path(__file__).resolve().parent
PIN="8a86de912177b9271b9cd854f6706515b9d57d87"
LOWER="crates/larp-shader/src/emit/lower.rs"
BUFFER="crates/larp-shader/src/emit/buffer_tests.rs"


def change(s,a,b):
    assert s.count(a)==1,a
    return s.replace(a,b)


def add_probe(dest):
    buf=dest/BUFFER
    text=buf.read_text()
    begin=text.index("    fn build_two_view_cs(body: &[u32]) -> HostShader {")
    end=text.index("\n    }",begin)+6
    body=text[begin:end]
    body=change(body,"fn build_two_view_cs(body: &[u32])","fn build_select_cs(body: &[u32], threads: u32, wave64: bool)")
    body=change(body,"wave64: false,","wave64,")
    body=change(body,"threads: [32, 1, 1]","threads: [threads, 1, 1]")
    probe=change((HERE/"gpu.rs").read_text(),"            // TEST_WORDS",(HERE/"encoded.txt").read_text().rstrip())
    buf.write_text(text[:end]+"\n\n"+body+"\n\n"+probe+text[end:])


def stage(repo,dest,arm):
    name=arm.removesuffix("-opt").removesuffix("-debug")
    assert name in ("base","fixed")
    with sp.Popen(["git","-C",repo,"archive",PIN],stdout=sp.PIPE) as p:
        sp.run(["tar","-C",dest,"-xf","-"],stdin=p.stdout,check=True)
        if p.wait():
            raise RuntimeError("export failure")
    if name=="fixed":
        sp.run(["git","-C",dest,"apply","--whitespace=error-all",HERE/"select.patch"],check=True)
    add_probe(dest)
    return [PIN,*[sha256((dest/path).read_bytes()).hexdigest() for path in (LOWER,BUFFER)]]
