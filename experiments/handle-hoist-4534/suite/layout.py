"""Extract final heap and typed UAV annotation locations for the changed fixtures."""

from pathlib import Path
import re
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ATOMIC_TEST = "heap_atomics_go_typed_through_integer_views_and_raw_elsewhere"


def layout(text):
    block = "entry"
    handles = []
    annotations = 0
    typed = {}
    for line in text.splitlines():
        if match := re.match(r"^;\s*<label>:(\d+)", line):
            block = match[1]
        if re.search(r"\bcall .*createHandleFromHeap\(", line):
            handles.append(block)
        if re.search(r"\bcall .*annotateHandle\(", line):
            annotations += 1
            if match := re.search(r"resource: RWTypedBuffer<([UI]32)>", line):
                assert match[1] not in typed
                typed[match[1]] = block
    return len(handles), ",".join(handles), annotations, typed["U32"], typed["I32"]


print("fixture\tmask\theap_calls\theap_blocks\tannotations\tU32_annotation_block\tI32_annotation_block")
for fixture, index in (("add", "000"), ("compare_exchange", "002")):
    for mask in (127, 255):
        case = HERE / "runs" / f"opt{mask}" / ATOMIC_TEST / f"{index}.dxil"
        text = subprocess.check_output([sys.argv[1], "-dumpbin", case], text=True)
        print(fixture, mask, *layout(text), sep="\t")
