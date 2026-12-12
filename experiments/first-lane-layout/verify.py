#!/usr/bin/env python3
"""Recheck the three recorded experiments and optionally reconstruct their exact source."""
from pathlib import Path
import re
import os
import sys
import tempfile
from hashlib import sha256
import subprocess as sp

import cost_build
import cost_check
import geometry_check
import dimension
from stage import HERE,MAIN,PREVIOUS,EM,stage
from suites import DATA,table,check,BUILDS

FIX="56dedf046d5372bb1911cf4eef22abb354254fd0"
BASE="variant pin lower_sha256 buffer_tests_sha256 alike_sha256 partial_wave_tests_sha256 binary_sha256"
PERF="arm source perf_parity lower alike executable"
GEO="arm source lower alike buffer_tests executable"
ARMS={"prior":"numeric-opt","trial":"prototype-opt","cached":"bounded-opt"}


def verify_sources(repo,geos,waves,perf):
    os.environ["GIT_NO_LAZY_FETCH"]="1"
    for arm,source,*values in geos+waves:
        with tempfile.TemporaryDirectory() as temp:
            actual=stage(repo,Path(temp),arm)
            assert actual==[source,*values[:-1]],arm
    for arm,source,*values in perf:
        with tempfile.TemporaryDirectory() as temp:
            assert cost_build.prepare(repo,Path(temp),arm)==values[:-1],arm
    print("Rebuilt all six geometry overlays, four test overlays and three timing overlays from Git.")
    # Match the archived control receipt and delivered files to the Git snapshots.
    def digest(rev,name):
        s=sp.check_output(["git","-C",repo,"show",rev+":"+(EM/name).as_posix()])
        return sha256(s).hexdigest()
    old,=table(DATA/"baseline.tsv",BASE)
    assert sp.check_output(["git","-C",repo,"rev-parse",PREVIOUS+"^"],text=True).strip()==old[1]
    assert sp.check_output(["git","-C",repo,"rev-parse",FIX+"^"],text=True).strip()==PREVIOUS
    assert [digest(PREVIOUS,n+".rs") for n in ("lower","buffer_tests","alike","partial_wave_tests")]==old[2:6]
    delivered=next(row for row in waves if row[0]=="wave-green-debug")
    assert [digest(FIX,n+".rs") for n in ("lower","partial_wave_tests","alike","buffer_tests")]==delivered[2:6]
    print("The earlier suite and delivered sources match the numeric parent and child commits.")
    # Independently apply just the implementation to the numeric fix.
    with tempfile.TemporaryDirectory() as temp:
        path=Path(temp)
        lower=path/EM/"lower.rs"
        lower.parent.mkdir(parents=True)
        lower.write_bytes(sp.check_output(["git","-C",repo,"show",PREVIOUS+":"+(EM/"lower.rs").as_posix()]))
        sp.run(["git","-C",path,"apply","--whitespace=error-all",HERE/"standalone.patch"],check=True)
        assert sha256(lower.read_bytes()).hexdigest()==next(r[2] for r in waves if r[0]=="wave-green-debug")


def main():
    if not __debug__:
        raise RuntimeError("Use with assertions")
    assert len(sys.argv)<=2
    assert (HERE/"fix.patch").read_bytes()==(HERE/"standalone.patch").read_bytes()+(HERE/"new-tests.patch").read_bytes()
    assert dimension.check_model()[1]==2560
    evidence=geometry_check.check()
    print(evidence["readbacks"],"dispatches,",evidence["words"],"words,",evidence["candidate_words"],"correct across four candidates.")
    check()
    cost_check.check()
    geos=table(DATA/"builds.tsv",GEO)
    waves=table(DATA/"wave-builds.tsv",BUILDS)
    perf=table(DATA/"cost-builds.tsv",PERF)
    idx={x[0]:(x[2],x[3]) for x in geos}
    old,=table(DATA/"baseline.tsv",BASE)
    assert old[:2]==["clean-debug","83dd1af615c19d35ec785069f89cf1d80f44560e"]
    assert all(re.fullmatch("[a-f0-9]{64}",v) for v in old[2:])
    assert (old[2],old[4])==idx["numeric-opt"] and old[3]==waves[0][5] and old[5]!=waves[0][3]
    assert [x[0] for x in perf]==list(ARMS)
    assert len({r[2] for r in perf})==1
    for arm,source,test,lower,alike,binary in perf:
        assert source==MAIN and (lower,alike)==idx[ARMS[arm]]
        assert all(re.fullmatch("[a-f0-9]{64}",h) for h in (test,binary))
    for arm,source,lower,test,alike,buf,exe in waves:
        assert (lower,alike)==idx["numeric-opt" if arm.startswith("wave-red-") else "bounded-opt"]
    print("Source identities agree between the layout, library and timing experiments.")
    if len(sys.argv)==2:
        verify_sources(Path(sys.argv[1]).resolve(),geos,waves,perf)


if __name__=="__main__":
    main()
