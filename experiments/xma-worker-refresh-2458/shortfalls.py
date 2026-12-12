#!/usr/bin/env python3
"""Extract timing-only records and check the two observed one-block deficits independently."""
from pathlib import Path
from collections import defaultdict
import csv
import gzip
import sys

PLACE=Path(__file__).resolve().parent
PERIOD=2_666_666
RUNS=[("linux-refill-single","01-even-1x1-head.log.gz","even","head"),
      ("wine-single-plain","07-odd-base.log","odd","base")]


def require(value,note):
    if not value:
        raise ValueError(note)


def extract(run,dest):
    dest.mkdir()
    timelines,voices=[],[]
    for group,log,scenario,arm in RUNS:
        release,published={},{}
        read=gzip.open if log.endswith(".gz") else open
        with read(run/group/log,"rt") as f:
            for line in f:
                name,*tags=line.split()
                v=dict(x.split("=",1) for x in tags)
                if name=="RUN":
                    require((v["arm"],v["scenario"],v["ring"],v["batch"])==(arm,scenario,"1","1"),group)
                    require(int(v["nominal_period_ns"])==PERIOD and v["ticks"]=="400",group)
                if name=="PHASE":
                    require((v["underrun_ticks"],v["missing"],v["dispatch_late_at_least_period"])==("1","16","0"),v)
                if name=="VOICE":
                    voices.append([group]+[v[c] for c in ("slot","demand","delivered","missing","underruns","published_total","good_frames_total","ring_blocks_after_phase")])
                if name=="RELEASE":
                    k=int(v["slot"]),int(v["request"])
                    seq=k[1]+1
                    require(k not in release and (int(v["first_seq"]),int(v["last_seq"]),v["accepted"])==(seq,seq,"1"),k)
                    require(v["first_ns"]==v["last_ns"],k)
                    release[k]=(int(v["at_ns"]),int(v["last_ns"]))
                if name=="PUBLICATION":
                    k=int(v["slot"]),int(v["seq"])
                    require(k not in published and v["worker"]=="0",k)
                    published[k]=int(v["at_ns"])
        if arm=="head":
            require((len(release),len(published))==(6384,6400),"event count")
            for (slot,n),(t,delay) in sorted(release.items()):
                require(published[slot,n+1]-t==delay,(slot,n))
                timelines.append((slot,n,t,published[slot,n],published[slot,n+1]))
        else:
            require(not release and not published,"unexpected timing hooks")
    for name,fields,rows in [
        ("voice","dataset slot requested delivered missing underruns published frames remaining",voices),
        ("timeline","slot accepted_index read_ns consumed_publication_ns replacement_publication_ns",timelines),
    ]:
        with (dest/(name+".tsv")).open("w") as f:
            w=csv.writer(f,delimiter="\t",lineterminator="\n")
            w.writerow(fields.split())
            w.writerows(rows)


def check(dest):
    def read(name):
        with (dest/(name+".tsv")).open() as f:
            rows=csv.reader(f,delimiter="\t")
            next(rows)
            return list(rows)
    records=read("voice")
    require(len(records)==32,"voice coverage")
    for kind,offset in [("linux-refill-single",0),("wine-single-plain",1)]:
        cases={int(r[1]):list(map(int,r[2:])) for r in records if r[0]==kind}
        require(cases=={i:[400,399,1,1,400,100,1] for i in range(offset,32,2)},kind)
    per_slot=defaultdict(dict)
    for r in read("timeline"):
        slot,n,read_at,old,new=map(int,r)
        tick=(read_at+PERIOD//2)//PERIOD
        require(abs(read_at-tick*PERIOD)<PERIOD//4 and old<=read_at<=new,r)
        require(n not in per_slot[slot],r)
        per_slot[slot][n]=(tick,read_at,old,new)
    require(set(per_slot)==set(range(0,32,2)),"slot set")
    publish=[]
    for slot,items in per_slot.items():
        require(sorted(items)==list(range(1,400)),slot)
        require([items[n][0] for n in sorted(items)]==[t for t in range(1,401) if t!=16],slot)
        require(all(items[n][3]==items[n+1][2] for n in range(1,399)),slot)
        publish.append(items[15][3])
    with (dest.parent/"results/check-refill/timed_shortfalls.tsv").open() as f:
        event,=csv.DictReader(f,delimiter="\t")
    require((event["dataset"],event["case"],event["arm"],event["round"])==("linux-refill-single","even-1x1","head","1"),event)
    late=int(event["dispatch_late_max_ns"])
    require(min(publish)>16*PERIOD+late,"publication could have met the next dispatch")
    print("Missed tick 16, target",16*PERIOD,"ns, maximum dispatch lateness",late,
          "ns, replacement publication range",min(publish),max(publish),"ns.")
    print("Both events affected all 16 voices. The plain Wine run has no per-request timestamps.")


if __name__=="__main__":
    dest=Path(sys.argv[2]) if len(sys.argv)==3 else PLACE/"events"
    if len(sys.argv)==3:
        extract(Path(sys.argv[1]),dest)
    check(dest)
