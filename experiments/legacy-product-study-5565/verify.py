#!/usr/bin/env python3
"""Run all offline checks and cross-check the numerical evidence and code digests."""
import csv
import re
from hashlib import sha256
from pathlib import Path
import subprocess as sp
import sys

HERE=Path(__file__).resolve().parent
TRIALS={"legacy-bench":"bench/series.txt","legacy-product":"product/series.txt",
        "specialized":"product/extra-series.txt","final":"fix/series.txt"}


def rows(path):
    with (HERE/path).open() as f:
        return list(csv.DictReader(f,delimiter="\t"))


def run(script,*args,output=None):
    cmd=[sys.executable,"-B",HERE/script,*args]
    if output is None:
        sp.run(cmd,check=True)
    else:
        assert sp.check_output(cmd)==(HERE/output).read_bytes(),output


def suites():
    inventory=rows("fix/results/tests.tsv")
    records=rows("fix/results/suites.tsv")
    names={r["name"] for r in inventory}
    assert len(inventory)==len(names)==291
    keys={(card,arm) for card in ("radeon","nvidia") for arm in ("fresh","tests","corrected")}
    binaries={r["arm"]:r["executable"] for r in rows("inputs.tsv") if r["study"]=="fix"}
    assert len(records)==len(keys)==6
    assert list(inventory[0])[0]=="name" and set(inventory[0])=={"name",*(c+"_"+a for c,a in keys)}
    prefix="emit::buffer_tests::gpu::"
    skip=None
    for r in records:
        c,a=r["adapter"],r["arm"]
        keys.remove((c,a))
        k=c+"_"+a
        assert r["binary_sha256"]==binaries[a]
        for tag in ("passed","ignored","failed"):
            assert int(r[tag])==sum(t[k]==tag for t in inventory)
        assert all(t[k] in ("passed","ignored","failed") for t in inventory)
        ignored={t["name"] for t in inventory if t[k]=="ignored"}
        if skip is None:
            skip=ignored
        assert len(skip)==6 and ignored==skip
        wanted={"a6_norm_quotient_nvidia_fma_and_w10_shift_exact"}
        if c=="radeon":
            wanted.update({"a7_mbcnt_all_ones_fast_path_eliminates_countbits",
                           "point_samples_on_a_texel_edge_read_the_texel_after_it"})
            if a!="corrected":
                wanted.add("legacy_mul_of_zero_is_plus_zero_whatever_the_signs")
        assert {t["name"] for t in inventory if t[k]=="failed"}=={prefix+x for x in wanted}
    print("Matched 291 library tests and six full failure sets.",flush=True)


def timing():
    n=0
    for trial,sequence in TRIALS.items():
        ref=HERE/"timing/reference"/trial
        assert (ref/"series.txt").read_bytes()==(HERE/sequence).read_bytes()
        run("timing/audit.py","verify",ref)
        for kind in ("program","case"):
            run("timing/audit.py","summary",ref,"--detail",kind,output=f"timing/results/{trial}-{kind}.tsv")
        run("timing/audit.py","self-test",ref,output=f"timing/results/{trial}-mutations.txt")
        n+=len(rows(ref/"runs.tsv"))
    assert n==112
    print(n,"physical runs,",n*3840,"paired dispatch timings,",n*60,"readback records",flush=True)


def identities():
    chain={}
    for sub in ("product","fix"):
        for r in rows(sub+"/results/chain.tsv"):
            chain[r["arm"],r["card"],r["program"]]=r["sha256"]
    assert len(chain)==330
    inputs=rows("bench/guest-receipts.tsv")
    assert len(inputs)==15
    for row in rows("isa/results/observations.tsv"):
        if row["study"]=="product":
            assert chain[row["arm"],"radeon",row["kind"]+"-"+row["depth"]]==row["dxil_sha256"]
    comparisons=rows("bench/containers.tsv")
    assert len(comparisons)==480
    keys=set()
    for r in comparisons:
        arm,card,program=r["arm"],r["card"],r["program"]
        study=r["study"]
        key=(study,arm,card,program)
        assert key not in keys
        keys.add(key)
        assert r["validation"]=="passed"
        for field in ("dxil_sha256","ir_sha256"):
            assert re.fullmatch("[0-9a-f]{64}",r[field])
        if study=="product":
            assert r["dxil_sha256"]==chain[arm,card,program]
    table={(r["study"],r["arm"],r["card"],r["program"]):(r["dxil_sha256"],r["ir_sha256"]) for r in comparisons}
    changes=0
    for c in ("radeon","nvidia"):
        for r in inputs:
            name=r["kind"]+"-"+r["steps"]
            get=lambda study,arm:table[study,arm,c,name]
            assert get("port","base")==get("product","base")==get("product","original")
            assert get("port","integer")==get("product","source")
            bits=get("product","bits")
            candidate=get("product","candidate")
            assert bits[1]==candidate[1]
            changed=bits[0]!=candidate[0]
            assert changed==(r["kind"] in ("ss","su","us"))
            changes+=int(changed)
    for r in rows("isa/results/observations.tsv"):
        assert table[r["study"],r["arm"],"radeon",r["kind"]+"-"+r["depth"]][0]==r["dxil_sha256"]
    assert changes==18
    print("480 chain containers,",changes,"prototype/patch byte changes with identical DXC listings.",flush=True)


if __name__=="__main__":
    if not __debug__:
        raise RuntimeError("Run without -O")
    for path in sorted(HERE.rglob("*.sh")):
        sp.run(["bash","-n",path],check=True)
    run("port/verify.py")
    run("recheck/verify.py")
    run("product/verify.py")
    run("product/verify.py",HERE/"fix/results","--exact")
    run("fix/accumulated.py")
    suites()
    run("isa/verify.py")
    identities()
    timing()
    run("timing/repeat.py")
