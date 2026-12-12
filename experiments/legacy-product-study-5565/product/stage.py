#!/usr/bin/env python3
"""Test several ways to canonicalize zero for two direct 32-bit integer conversions."""
from pathlib import Path
from hashlib import sha256
import subprocess as sp
import sys
from specialize import SPECIAL,specialize

HERE=Path(__file__).resolve().parent
PIN="b6326a02c7b50753c6aadac8d33d157a94c67be3"
FIXPIN="2b581cc9c85a508a43ccb9dfa9870f22e5bc1831"
EM=Path("crates/larp-shader/src/emit")
SCHEMES={
    "bits":"""            let bits = self.as_int(m);
            let negative_zero = self.s.m.i32(0x8000_0000);
            let needs_zero = self.s.m.cmp(c, pred::EQ, bits, negative_zero);
            let positive_zero = self.s.m.i32(0);
            let value = self.s.m.select(c, needs_zero, positive_zero, bits);
            return self.as_float(value);""",
    "float":"""            let needs_zero = self.s.m.cmp(c, pred::OEQ, m, zero);
            return self.s.m.select(c, needs_zero, zero, m);""",
    "add":"""            return self.s.m.bin(c, Bin::Add, m, zero);""",
    "mad":"""            return self.fmad(a, b, zero);""",
}


def replace(s,before,after):
    if s.count(before)!=1:
        raise ValueError(before)
    return s.replace(before,after)


def stage(repo,dest,variant,probes=True):
    if variant not in ("base","source",*SCHEMES,*SPECIAL,"original","candidate"):
        raise ValueError(variant)
    exact=variant in ("original","candidate")
    with sp.Popen(["git","-C",repo,"archive",FIXPIN if exact else PIN],stdout=sp.PIPE) as child:
        sp.run(["tar","-xf","-","-C",dest],stdin=child.stdout,check=True)
        if child.wait():
            raise RuntimeError("git archive failed")
    target=dest/EM
    f=target/"lower.rs"
    original=f.read_text()
    if variant=="candidate":
        sp.run(["git","-C",dest,"apply","--whitespace=error-all",HERE.parent/"fix/sign.patch"],check=True)
    if not exact and variant!="base":
        sp.run(["git","-C",dest,"apply","--whitespace=error-all",HERE.parent/"port/legacy-zero-int32-guards.patch"],check=True)
    if variant in SCHEMES:
        start=original.index('    fn legacy_mul(')
        end=original.index('    // ---- lane booleans',start)
        segment=original[start:end]
        marker="        let az = self.s.m.cmp(c, pred::OEQ, a, zero);"
        body="""        // Two direct i32/u32 conversions have a finite product. Its only
        // exceptional zero sign is a negative factor multiplied by +0.
        if self.s.m.int32_to_f32_source(a).is_some() && self.s.m.int32_to_f32_source(b).is_some() {
"""+SCHEMES[variant]+"\n        }\n"
        f.write_text(original[:start]+replace(segment,marker,body+marker)+original[end:])
    if variant in SPECIAL:
        specialize(target,original,variant,replace)
    if probes:
        f=target/"buffer_tests.rs"
        s=f.read_text()
        marker="    mod host_float_tests {\n        use super::*;\n"
        code=(HERE.parent/"port/strict.rs").read_text()
        for k,v in (("@REVISION@",variant),("@HAS_GATE@","false"),("@OVERRIDE@",""),("@ENABLED@","false")):
            code=replace(code,k,v)
        f.write_text(replace(s,marker,"    mod compare;\n    mod chain;\n\n"+marker+"\n"+code))
        test=target/"buffer_tests/gpu"
        test.mkdir(exist_ok=True,parents=True)
        for name in ("compare.rs","chain.rs"):
            with (test/name).open("xb") as writer:
                common="port" if name=="compare.rs" else "bench"
                writer.write((HERE.parent/common/name).read_bytes())
                if exact and name=="compare.rs":
                    writer.write((HERE.parent/"fix/accumulate.rs").read_bytes())
    return [sha256((target/name).read_bytes()).hexdigest() for name in ("bitcode.rs","lower.rs","buffer_tests.rs")]


if __name__=="__main__":
    repo,folder,variant=sys.argv[1:]
    print(variant,*stage(Path(repo).resolve(),Path(folder).resolve(),variant),sep="\t")
