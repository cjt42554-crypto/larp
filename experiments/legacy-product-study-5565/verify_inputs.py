#!/usr/bin/env python3
"""Match all staged Rust source digests and regenerate both-width guest encodings."""
from hashlib import sha256
from pathlib import Path
import csv
from importlib.util import spec_from_file_location,module_from_spec
import os
import subprocess as sp
import sys
from tempfile import TemporaryDirectory
import re

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE/"product"))
EM=Path("crates/larp-shader/src/emit")


def load(name):
    mod=spec_from_file_location(name,HERE/name/"stage.py")
    value=module_from_spec(mod)
    mod.loader.exec_module(value)
    return value


def dig(path):
    return sha256(path.read_bytes()).hexdigest()


def verify(repo,clang):
    fix=load("fix")
    product=load("product")
    with (HERE/"inputs.tsv").open() as f:
        rows=list(csv.DictReader(f,delimiter="\t"))
    assert len(rows)==len({(r["study"],r["arm"]) for r in rows})==19
    for row in rows:
        assert re.fullmatch("[0-9a-f]{64}",row["executable"])
        study,arm=row["study"],row["arm"]
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            if study=="fix":
                actual=fix.stage(repo,root,arm,True)
            elif study=="product":
                bitcode,lower,tests=product.stage(repo,root,arm)
                actual=[bitcode,tests,lower]
                hook=root/EM/"buffer_tests/gpu"
                assert dig(hook/"chain.rs")==dig(HERE/"bench/chain.rs")
                module=(HERE/"port/compare.rs").read_bytes()
                if arm in ("original","candidate"):
                    module+=(HERE/"fix/accumulate.rs").read_bytes()
                assert module==(hook/"compare.rs").read_bytes()
            else:
                assert study=="bench"
                # This staging receipt precedes insertion of the test-only chain module.
                text=sp.check_output([sys.executable,"-B",HERE/"bench/stage.py",HERE/"port",repo,root,arm],text=True)
                label,lower,bitcode,tests=text.strip().split("\t")
                assert label==arm
                folder=root/arm/EM
                current=(folder/"buffer_tests.rs").read_bytes()
                attach=b"    mod chain;\n"
                assert current.count(attach)==1 and sha256(current.replace(attach,b"")).hexdigest()==tests
                assert dig(folder/"buffer_tests/gpu/chain.rs")==dig(HERE/"bench/chain.rs")
                actual=[bitcode,tests,lower]
            assert actual==[row[n] for n in ("bitcode","buffer_tests","lower")],(arm,study)
    print("Matched all 19 source exports and the exact three-file fix commit.")
    with TemporaryDirectory() as tmp:
        out=Path(tmp)/"guest"
        sp.run([sys.executable,"-B",HERE/"bench/guest.py",clang,out],check=True)
        assert dig(out/"shaders.tsv")==dig(HERE/"bench/guest-receipts.tsv")
    sp.run([sys.executable,"-B",HERE/"fix/accumulated.py",clang],check=True)


if __name__=="__main__":
    if not __debug__:
        raise RuntimeError("Run without -O")
    os.environ["GIT_NO_LAZY_FETCH"]="1"
    verify(Path(sys.argv[1]).resolve(),sys.argv[2] if len(sys.argv)>2 else "clang-21")
