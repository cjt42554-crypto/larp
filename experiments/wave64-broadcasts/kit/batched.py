#!/usr/bin/env python3
"""Change only the timed interval. Eight dispatches share seven internal UAV barriers."""

from pathlib import Path
import sys


def make(dest, source=None):
    src = (Path(source) if source else Path(__file__).with_name("clock.rs")).read_text()
    pattern = """                    list.Dispatch(groups, 1, 1);
                    list.EndQuery(&queries, D3D12_QUERY_TYPE_TIMESTAMP, tick + 1);"""
    assert src.count(pattern) == 1
    result = src.replace(
        pattern,
        """                    for dispatch in 0..8 {
                        list.Dispatch(groups, 1, 1);
                        if dispatch < 7 {
                            list.ResourceBarrier(std::slice::from_ref(&barrier));
                        }
                    }
                    list.EndQuery(&queries, D3D12_QUERY_TYPE_TIMESTAMP, tick + 1);""",
    )
    with dest.open("x") as out:
        out.write(result)


if __name__ == "__main__":
    make(Path(sys.argv[1]), sys.argv[2] if len(sys.argv) > 2 else None)
