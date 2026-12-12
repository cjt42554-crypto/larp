#!/usr/bin/env python3
"""Extract medians from the ignored, alternating upstream benchmark and check every observation."""
from pathlib import Path
import csv
import math
import re
import statistics as stat
import sys

NAMES=("native","windows")
ARMS=("oldsimd","simd")
MEASURES=("kernel","decoder")
CHANNELS=("mono","stereo")
COLUMNS="platform revision process section channels scalar_us avx2_us reported_ratio".split()


def captures(output):
    if {f.name for f in output.glob("*.log")}!={f"{p}-{a}-{n}.log" for p in NAMES for a in ARMS for n in range(1,7)}:
        raise ValueError("need exactly the 24 upstream benchmark logs")
    for p in NAMES:
        for a in ARMS:
            for n in range(1,7):
                text=(output/f"{p}-{a}-{n}.log").read_text()
                if text.count("test result: ok. 1 passed; 0 failed;")!=1:
                    raise ValueError((p,a,n))
                for section,word in zip(MEASURES,("overlap+PCM","Decoder::decode end-to-end 512-sample frame")):
                    line,=[s for s in text.splitlines() if f"XMA2 {word} (median 5x20000)" in s]
                    for typ in CHANNELS:
                        found,=re.findall(typ+r" scalar=(\d+\.\d+) us, avx2=(\d+\.\d+) us \((\d+\.\d+)x\)",line)
                        yield p,a,str(n),section,typ,*found


def summarize(rows):
    table={}
    for p,a,n,section,typ,left,right,ratio in rows:
        key=(p,a,section,typ)
        s,v,r=map(float,(left,right,ratio))
        if not all(math.isfinite(x) and x>0 for x in (s,v,r)):
            raise ValueError(key)
        if v<=.005 or not (s-.005)/(v+.005)-.0051<=r<=(s+.005)/(v-.005)+.0051:
            raise ValueError(f"ratio beyond two-place print precision for {key}")
        table.setdefault(key,{})
        if n in table[key]:
            raise ValueError("duplicate process")
        table[key][n]=(s,v,r)
    expected={(p,a,s,c) for p in NAMES for a in ARMS for s in MEASURES for c in CHANNELS}
    if set(table)!=expected:
        raise ValueError("missing case")
    yield "platform revision section channels scalar_us avx2_us speedup min_speedup max_speedup".split()
    for key,samples in sorted(table.items()):
        if set(samples)!={str(k) for k in range(1,7)}:
            raise ValueError(key)
        left,right,ratio=zip(*samples.values())
        yield (*key,*[f"{v:.3f}" for v in (stat.median(left),stat.median(right),stat.median(ratio),min(ratio),max(ratio))])


def save(path,rows):
    with path.open("w") as f:
        csv.writer(f,delimiter="\t",lineterminator="\n").writerows(rows)


def recompute(out):
    with (out/"measurements.tsv").open() as f:
        reader=csv.reader(f,delimiter="\t")
        if next(reader)!=COLUMNS:
            raise ValueError("unexpected benchmark columns")
        rows=list(reader)
    return list(summarize(rows))


if __name__=="__main__":
    if len(sys.argv)==3:
        data=Path(sys.argv[2])
        save(data/"measurements.tsv",[COLUMNS,*captures(Path(sys.argv[1]))])
        save(data/"medians.tsv",recompute(data))
    else:
        data=Path(__file__).resolve().parent/"reference"
    observed="\n".join("\t".join(row) for row in recompute(data))+"\n"
    if observed!=(data/"medians.tsv").read_text():
        raise ValueError("benchmark summary mismatch")
    print("24 fresh processes, 96 measurements, 16 medians checked")
