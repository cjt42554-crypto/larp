"""Verify the archived 96-voice event and the 64 confirmation runs."""
import csv
from pathlib import Path
import re
from collections import Counter

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PINS = {"base":"0605797f0bc087caba53f2f2488270c45a0731d1",
        "head":"3535caa608a11ef59cd2a14df3d3b118c0566f84"}
PERIOD = 10_666_666


def read(path):
    with path.open() as f:
        return list(csv.DictReader(f, delimiter="\t"))


def event():
    summary, = read(ROOT / "replication/check-refill/timed_shortfalls.tsv")
    assert [summary[k] for k in ("dataset","case","round","arm","order")] == [
        "wine-refill-busy", "even-4x4", "6", "head", "BA"]
    assert int(summary["nominal_period_ns"]) == PERIOD
    assert int(summary["dispatch_late_max_ns"]) == 155000
    assert (int(summary["missing"]),int(summary["underrun_ticks"])) == (366,1)
    data = read(HERE / "tick-204.tsv")
    assert [int(x["slot"]) for x in data] == list(range(0,192,2))
    points = []
    by_slot = {}
    for row in data:
        slot = int(row["slot"])
        before, after = int(row["tick203_ns"]), int(row["tick205_ns"])
        assert 203*PERIOD <= before < 203*PERIOD + PERIOD//4
        assert 205*PERIOD <= after < 205*PERIOD + PERIOD//4
        assert row["tick205_accepted"] == "4"
        pubs = [int(row[f"publish{i}_ns"]) for i in range(813,817)]
        assert all(a <= b for a,b in zip([before]+pubs,pubs+[after]))
        points.extend((ns,slot,i) for i,ns in enumerate(pubs,813))
        by_slot[slot] = pubs[-1]-before
        n = int(row["tick204_accepted"])
        assert n + int(row["tick204_missing"]) == 4
        assert n == int(20 <= slot <= 54)
        if n:
            assert pubs[0] <= int(row["tick204_accepted_ns"]) < pubs[1]
        else:
            assert row["tick204_accepted_ns"] == "NA"
    points.sort()
    assert (min(by_slot.values()),max(by_slot.values())) == (14023400,14209800)
    assert max((b[0]-a[0],a,b) for a,b in zip(points,points[1:])) == (
        13522000,(2165514900,54,813),(2179036900,56,813))
    assert Counter(int(r["tick204_accepted"]) for r in data) == {0:78,1:18}
    assert sum(int(r["tick204_missing"]) for r in data) == 366
    assert (300-1)*96*4+18 == int(summary["accepted_blocks"])


def confirm():
    rows = read(HERE / "confirmation.tsv")
    receipt = {(v["series"],v["filename"]):v for v in rows}
    assert len(receipt) == len(rows) == 64
    demand = 0
    for group in ("first","second"):
        for kind in ("plain","refill"):
            sub = f"{group}-{kind}"
            sample = read(HERE / sub / "summary.tsv")
            assert len(sample) == 16
            for i,r in enumerate(sample):
                turn = i//2 + 1
                arm = ("base","head")[(i%2) ^ ((turn-1)%2)]
                case = "even-4x4" if kind == "refill" else "even"
                ext = ".gz" if kind == "refill" else ""
                key = sub, f"{turn:02d}-{case}-{arm}.log{ext}"
                proof = receipt.pop(key)
                assert re.fullmatch("[0-9a-f]{64}", proof["log_sha256"])
                assert int(r["round"]) == turn and int(r["pair_position"]) == i%2+1
                assert r["arm"] == arm and r["commit"] == PINS[arm]
                assert r["case"] == case and r["target"] == "x86_64-pc-windows-gnu"
                assert r["scenario"] == "even" and int(r["workers"]) == 1 + (arm == "head")
                assert r["audio_lock"] == r["period_overridden"] == r["latency_hooks"] == "false"
                assert r["requested_win_priority"] == "1"
                assert [int(r[k]) for k in ("voices","contexts","ring","batch","ticks","nominal_period_ns")] == [
                    96,192,4,4,300,PERIOD]
                assert proof["delivered"] == r["delivered"] == r["demand"] == "115200"
                assert r["missing"] == r["slot_underruns"] == r["underrun_ticks"] == "0"
                if kind == "refill":
                    assert r["accepted_blocks"] == r["paired_blocks"] == r["demand"]
                    assert r["paired_requests"] == "28800"
                    assert r["partial_requests"] == r["unpaired_requests"] == "0"
                    assert int(proof["publications"]) == 96*4 + 115200
                else:
                    assert proof["publications"] == "NA"
                demand += int(r["demand"])
    assert demand == 7372800 and not receipt


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Use Python assertions")
    event()
    confirm()
    print("Verified the 366-block event and 7,372,800/7,372,800 follow-up deliveries.")
