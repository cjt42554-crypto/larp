#!/usr/bin/env python3
"""Keep only fixture labels, digests, booleans, test counts and the two expected type errors."""
from pathlib import Path
import re
import sys

ARMS=("main","6192","6194","5928","5926","5983","combined-v1","combined-v2")


def write(dst, name, header, rows):
    (dst/name).write_text(header+"\n"+"".join("\t".join(row)+"\n" for row in rows))


def counts(log):
    summaries=re.findall(r"^test result: ok\. (\d+) passed; 0 failed; (\d+) ignored; 0 measured; (\d+) filtered out;",log,re.M)
    if len(summaries)!=1:
        raise ValueError("expected one successful libtest result")
    return summaries[0]


def run(src, dst):
    dst.mkdir()
    entries, inputs, disks, totals, drivers = [], [], [], [], []
    for arm in ARMS:
        directory = src/("integrated" if arm.startswith("combined") else "audit")
        def source(folder):
            row,=[s.split("\t") for s in (folder/"inputs.tsv").read_text().splitlines()[1:] if s.split("\t")[0]==arm]
            return row
        if source(directory)!=source(src/"all"):
            raise ValueError(f"different source before disk probe in {arm}")
        inputs.append(source(directory))
        batches=[]
        for folder,kind in [(directory,"entry"),(src/"all","disk")]:
            log=(folder/(arm+".log")).read_text()
            totals.append((kind,arm,*counts(log)))
            batches.append([(arm,*s.split("\t")[1:]) for s in log.splitlines() if s.startswith("ROW\t")])
            if kind=="disk":
                disks.extend((arm,*s.split("\t")[1:]) for s in log.splitlines() if s.startswith("DISK\t"))
                files=[s.split() for s in (folder/(arm+".hashes")).read_text().splitlines()]
                if [f for f,_ in files]!=["manifest.rs","manifest.rs","make.rs","blobs/tests.rs"]:
                    raise ValueError("unexpected file sequence")
                drivers.append((arm,*[h for _,h in files[1:]]))
        if batches[0]!=batches[1]:
            raise ValueError(f"disk and standalone entry results differ in {arm}")
        entries.extend(batches[0])

    for arm in ["alias","patched"]:
        log=(src/"common"/(arm+".log")).read_text()
        totals.append(("trial",arm,*counts(log)))
    errors=(src/"common"/"arena.errors").read_text()
    codes=re.findall(r"^error(?:\[(\w+)\])?",errors,re.M)
    positions=re.findall(r"^ +--> (crates/larp-gpu/src/pipeline/manifest\.rs:\d+:\d+)$",errors,re.M)
    if codes!=["E0308","E0308"] or len(positions)!=2:
        raise ValueError("expected only the two type errors")
    write(dst,"errors.tsv","code\tlocation",zip(codes,positions))
    write(dst,"inputs.tsv","arm\tpin\tformat\tmanifest_sha256\twith_test_sha256",inputs)
    write(dst,"probes.tsv","arm\tmanifest_sha256\tmake_sha256\tblobs_tests_sha256",drivers)
    write(dst,"entries.tsv","arm\tspelling\tabsent_to_set\tvalue_to_value\twarm_decision",entries)
    write(dst,"disk.tsv","arm\tlayout\tswitch\tlisted\tdescription_closure_entered\twarm_driver_calls\tresident_accepted",disks)
    write(dst,"tests.tsv","suite\tarm\tpassed\tignored\tfiltered",totals)


if __name__=="__main__":
    run(Path(sys.argv[1]),Path(sys.argv[2]))
