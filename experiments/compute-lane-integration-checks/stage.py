"""Build clean combinations from the same PR merge, including the new shader cache APIs."""
from pathlib import Path
from hashlib import sha256
import subprocess as sp
import sys

MAIN="aad142541251e01b348beb1e5ea20ed6cae6f83e"
TOPIC="264d72cfed447d24831901996919443f19a37b58"
MERGED="824c3bca59db017dcaf390a15813f4cb56b8035d"
HERE=Path(__file__).resolve().parent
FILES=tuple("crates/larp-shader/src/emit/"+f for f in ["bitcode.rs","buffer_tests.rs","lower.rs","alike.rs","partial_wave_tests.rs"])+("crates/larp-shader/tests/perf_parity.rs",)
ORDER=("quotient","sign","center","target-signature","tested")


def stage(repo,dest,arm):
    label=arm.removeprefix("write-")
    if label not in ("upstream","combined","broadcast"):
        raise ValueError(label)
    if sp.check_output(["git","-C",repo,"merge-tree","--write-tree",MAIN,TOPIC],text=True).strip()!=MERGED:
        raise RuntimeError("unexpected merge tree")
    pin=MAIN if label=="upstream" else MERGED
    with sp.Popen(["git","-C",repo,"archive",pin],stdout=sp.PIPE) as proc:
        sp.run(["tar","-xf","-","-C",dest],stdin=proc.stdout,check=True)
        if proc.wait():
            raise RuntimeError("git archive failed")
    if label!="upstream":
        for name in (ORDER+(("linear",) if label=="broadcast" else ())):
            sp.run(["git","-C",dest,"apply","--whitespace=error-all",HERE/(name+".patch")],check=True)
    if arm.startswith("write-"):
        buf=dest/FILES[1]
        token="mod gpu {\n"
        s=buf.read_text()
        assert s.count(token)==1
        buf.write_text(s.replace(token,token+"    mod writer;\n"))
        folder=buf.with_suffix("")/"gpu"
        folder.mkdir(exist_ok=True,parents=True)
        with (folder/"writer.rs").open("xb") as out:
            out.write((HERE/"writer.rs").read_bytes())
    return [pin,*[sha256((dest/file).read_bytes()).hexdigest() for file in FILES]]


if __name__=="__main__":
    repo,out=map(lambda p:Path(p).resolve(),sys.argv[1:3])
    for case in sys.argv[3:]:
        d=out/case
        d.mkdir()
        print(case,*stage(repo,d,case),sep="\t")
