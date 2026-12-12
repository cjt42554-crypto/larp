#!/usr/bin/env python3
"""DXV results, input hashes and the two pixel bodies on each side of the IR change."""
import csv
from hashlib import sha256
from pathlib import Path
import re
import subprocess as sp
import sys

STOCK=("cs_w32_loop","cs_w32_skip_join","cs_w64_skip_join_h32","cs_w64_skip_join_h64","cs_w64_early_out_h32",
       "cs_w32_large","cs_w64_large_h32","ps_w32_lane","ps_w64_lane")
EXTRA=("alias-wave32","alias-wave64")
NAMES=STOCK+EXTRA
FIELDS="signature compiler case bytes blake3 sha256 dxv"
H=lambda data:sha256(data).hexdigest()


def collect(dxc,dxv,old,new,out):
    out.mkdir()
    records=[]
    programs={}
    for revision,root in [("original",old),("corrected",new)]:
        for compiler in ("before","after"):
            path=root/compiler
            ordinary=(path/"wave32_and_wave64_dxil_parity.log").read_text()
            aliases=(path/"repeated_register_operand_parity.log").read_text()
            assert all("test result: ok. 1 passed;" in t for t in (ordinary,aliases))
            rows=re.findall(r"PARITY (\w+): len=(\d+) blake3=([0-9a-f]{64})",ordinary)
            rows+=[("alias-"+name,n,h) for name,n,h in re.findall(r"ALIAS_PARITY (wave\d+) len=(\d+) blake3=([0-9a-f]{64})",aliases)]
            assert tuple(row[0] for row in rows)==NAMES
            assert {f.stem for f in path.glob("*.dxil")}==set(NAMES)
            for name,n,h in rows:
                f=path/(name+".dxil")
                raw=f.read_bytes()
                assert raw.startswith(b"DXBC") and len(raw)==int(n)
                assert programs.setdefault((revision,name),raw)==raw
                p=sp.run([dxv,f],stdout=sp.PIPE,stderr=sp.STDOUT,text=True)
                fails=name.startswith("ps_") and revision=="original"
                if fails:
                    assert p.returncode!=0 and "SV_Coverage" in p.stdout
                else:
                    assert p.returncode==0 and "Validation succeeded." in p.stdout
                records.append((revision,compiler,name,n,h,H(raw),"coverage-error" if fails else "passed"))
                if name.startswith("ps_"):
                    dump=sp.check_output([dxc,"-dumpbin",f],text=True)
                    for suffix,body in [("ll",dump),("txt",p.stdout)]:
                        text="\n".join(line.rstrip() for line in body.strip().splitlines())+"\n"
                        dest=out/(revision+"-"+name+"."+suffix)
                        if compiler=="before":
                            dest.write_text(text)
                        assert dest.read_text()==text
    for name in NAMES:
        assert (programs["original",name]==programs["corrected",name])== (not name.startswith("ps_"))
    with (out/"programs.tsv").open("x") as f:
        w=csv.writer(f,delimiter="\t",lineterminator="\n")
        w.writerow(FIELDS.split())
        w.writerows(records)
    print(len(records),"programs, 22 byte-identical pairs across compiler revisions. Only the two pixel programs change with the correction.")


if __name__=="__main__":
    if not __debug__:
        raise RuntimeError("Use without -O")
    collect(*map(Path,sys.argv[1:]))
