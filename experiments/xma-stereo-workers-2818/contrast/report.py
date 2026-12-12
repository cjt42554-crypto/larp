#!/usr/bin/env python3
"""Produce a compact, paired summary for the two stereo captures."""
import argparse
import csv
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
LABELS={"four":"First", "repeat":"Rebuild"}
CASES=(("linux",16),("linux",96),("wine",16),("wine",96))
EFFECTS=(("combined","Both changes","D vs A"),
         ("workers_at_stock_decoder","Second worker with the stock decoder","B vs A"),
         ("workers_at_avx2_decoder","Second worker with the AVX2 decoder","D vs C"),
         ("avx2_with_one_worker","AVX2 with one worker","C vs A"),
         ("avx2_with_two_workers","AVX2 with two workers","D vs B"))
METRICS=(("first_p95_ns","First-block P95"),("last_p95_ns","Last-block P95"),
         ("process_cpu_ns","Process CPU"))
CAPTIONS={"linux":"Linux","wine":"Wine"}


def load(file):
    with file.open() as f:
        return list(csv.DictReader(f,delimiter="\t"))


def pct(x):
    return "NA" if x=="NA" else f"{float(x):+.1f}%"


def series(folder):
    name=ROOT/folder
    rows=load(name/"factor.tsv")
    assert len(rows)==384
    contrasts=load(name/"analysis/contrasts.tsv")
    assert len(contrasts)==720
    summary={(r["platform"],int(r["voices"]),r["effect"],r["metric"],r["stratum"]):r
             for r in contrasts if r["metric"] in dict(METRICS)
             and r["effect"] in {e[0] for e in EFFECTS}}
    assert len(summary)==4*3*5*3
    return rows,summary


def delivery(name,rows):
    value=lambda field,items:sum(int(r[field]) for r in items)
    total=value("demand",rows)
    sent=value("delivered",rows)
    short=value("missing",rows)
    assert sent+short==total
    instrumented=[r for r in rows if r["kind"]=="refill"]
    pairs=value("paired_requests",instrumented)
    blocks=value("paired_blocks",instrumented)
    tail=value("tail_published_blocks",instrumented)
    delayed=value("dispatch_late_at_least_period",rows)
    return f"| [{LABELS[name]}](../{name}/factor.tsv) | {total:,} | {sent:,} | {short:,} | {pairs:,} | {blocks:,} | {tail:,} | {delayed:,} |"


def report():
    runs={key:series(key) for key in LABELS}
    yield "# Stereo comparison across two acquisitions"
    yield ""
    yield "Each acquisition used 384 processes, split evenly between the plain and publication-observer probes. Demand and delivery count both probes. Pairing and tail counts apply only to the observer. A late tick here means dispatch was at least one nominal period late."
    yield ""
    yield "| Series | Demand | Delivered | Missing | Paired requests | Paired blocks | Blocks published in tail | Late ticks |"
    yield "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"
    for run,(rows,data) in runs.items():
        yield delivery(run,rows)
    yield ""
    yield "## Reading the tables"
    yield ""
    yield "Each change is the median of 12 paired percent differences, with the number of pairs where the candidate was lower in parentheses. The first and last publication metrics use per-process P95s. Process CPU comes from separate plain processes. The two order columns each show the paired percent medians for the six candidate-first pairs followed by the six candidate-second pairs, separated by a slash. The two captures stay separate throughout."
    yield ""
    yield "Absolute values, ties, interactions and smaller strata remain available in the [first](../four/analysis/contrasts.tsv) and [rebuild](../repeat/analysis/contrasts.tsv) tables. A zero comparator has no defined percentage. Separate timing and counter probes are described in the [study](../README.md)."
    for effect,caption,tag in EFFECTS:
        yield ""
        yield f"## {caption} ({tag})"
        yield ""
        yield "| Endpoint | Platform | Voices | First | Rebuild | First by order | Rebuild by order |"
        yield "| --- | --- | ---: | ---: | ---: | ---: | ---: |"
        for metric,label in METRICS:
            for host,voices in CASES:
                key=host,voices,effect,metric
                totals=[]
                stratified=[]
                for entries,stats in runs.values():
                    a,b,c=[stats[(*key,order)] for order in ("ALL","candidate_first","candidate_second")]
                    assert [int(x["blocks_with_delta"]) for x in (a,b,c)]==[12,6,6]
                    totals.append(pct(a["paired_pct_median"])+f' ({a["lower"]}/12)')
                    stratified.append(" / ".join(pct(x["paired_pct_median"]) for x in (b,c)))
                cells=[label,CAPTIONS[host],str(voices),*totals,*stratified]
                yield "| "+" | ".join(cells)+" |"


if __name__=="__main__":
    if not __debug__:
        raise RuntimeError("Use without -O")
    ap=argparse.ArgumentParser()
    ap.add_argument("--write",action="store_true")
    args=ap.parse_args()
    path=ROOT/"contrast/paired.md"
    body="\n".join(report())+"\n"
    if args.write:
        with path.open("x") as f:
            f.write(body)
    else:
        assert body==path.read_text()
        print("Both acquisitions reproduce the 60 paired comparison rows and the complete coverage table.")
