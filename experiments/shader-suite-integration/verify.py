#!/usr/bin/env python3
"""Check test identity, signal from each correction and the serialized output footprint."""
from collections import Counter
import csv
from hashlib import sha256
from itertools import product
from pathlib import Path
import re
import subprocess as sp
import sys
from harvest import A6,A7,LEGACY,EDGE,WRITER,CUBE,PARTIAL,require,CARDS,ARMS

HERE=Path(__file__).resolve().parent
DATA=Path(sys.argv[1]) if len(sys.argv)>1 else HERE/"evidence"


def table(name):
    with (DATA/(name+".tsv")).open() as f:
        return list(csv.DictReader(f,delimiter="\t"))


def checks():
    tests=table("tests")
    names={r["case"] for r in tests}
    require(len(tests)==len(names)==291 and WRITER in names,"test inventory")
    ignored={r["case"] for r in tests if r["trial_radeon"]=="ignored"}
    require(len(ignored)==6 and {CUBE,PARTIAL}<=ignored,"opt-in set")
    records=table("suites")
    require(len(records)==4,"expected four suites")
    for arm,host in product(ARMS,CARDS):
        key=arm+"_"+host
        record,=[r for r in records if (r["revision"],r["device"])==(arm,host)]
        counts=Counter(t[key] for t in tests)
        require(set(counts)<={"passed","failed","ignored"},key)
        require(all(counts[k]==int(record[k]) for k in ("passed","failed","ignored")),key)
        require(ignored=={t["case"] for t in tests if t[key]=="ignored"},key)
        want=({A6,A7,LEGACY,EDGE} if host=="radeon" else {A6}) if arm=="main" else set()
        require(want=={t["case"] for t in tests if t[key]=="failed"},key)
    for arm in ARMS:
        require(len({r["test_binary_sha256"] for r in records if r["revision"]==arm})==1,arm)
    extra=table("extra")
    want={(arm,case,host) for arm,case in product(ARMS,ignored) for host in
          (CARDS if case==PARTIAL else ("tools",) if case==CUBE else ("release",))}
    require(len(extra)==len(want)==14,"extra count")
    for r in extra:
        require(r["result"]=="passed",r)
        want.remove((r["revision"],r["case"],r["backend"]))
    digests=[r["module_digest"] for r in extra if r["module_digest"]!="-"]
    require(len(digests)==2 and len(set(digests))==1 and re.fullmatch("[a-f0-9]{64}",digests[0]),"50-module digest")
    print("Matched 291 test names across four default suites and all 14 explicit invocations.")


def shaders():
    data=table("serialization")
    expected=set()
    differences=set()
    for host in ("amd","nvidia"):
        for mode,off,t,listed in product((0,1,2,3,6),(-8,0,7),(0,1),(0,1)):
            k=f"{host}-point-{mode}-{off}-{t}-{listed}"
            expected.add(k)
            if not t and listed:
                differences.add(k)
        for label in ("ss","su","us","uu","chain-1","chain-16","chain-64","chain-256"):
            k=host+"-"+label
            expected.add(k)
            if label in ("ss","su","us"):
                differences.add(k)
    require(len(data)==len(expected)==136,"corpus size")
    for r in data:
        name=r["program"]
        expected.remove(name)
        require(all(re.fullmatch("[a-f0-9]{64}",r[k]) for k in r if k.endswith("sha256")),name)
        require(r["main_binding_sha256"]==r["trial_binding_sha256"],name)
        require((r["main_sha256"]!=r["trial_sha256"])==(name in differences),name)
    print("136 programs, 36 expected byte changes and unchanged bindings.")
    output=sp.check_output([sys.executable,"-B",HERE/"math/check.py"])
    require(output==(HERE/"math/results.txt").read_bytes(),"CPU model")
    reference=HERE/"point-imul-proof"
    result=sp.check_output([sys.executable,"-B",reference/"proof.py"],cwd=reference)
    require(result==(reference/"results.txt").read_bytes(),"independent index model")
    print("Both CPU references reproduced byte for byte.")


if __name__=="__main__":
    if not __debug__:
        raise RuntimeError("Enable assertions for the math checks")
    checks()
    shaders()
