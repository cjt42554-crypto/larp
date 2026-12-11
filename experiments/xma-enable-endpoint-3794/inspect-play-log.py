#!/usr/bin/env python3
"""Summarize Larp's audio markers without publishing a raw play log."""

import argparse
from collections import Counter
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
import re


ANSI_CSI = re.compile(rb"\x1b\[[0-?]*[ -/]*[@-~]")
TIMESTAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z ")
COMMAND = re.compile(r"larp_hle::modules::audio: first coprocessor command of this kind command=(\d+)\b")
FIRST_PACKET = re.compile(r"first packet decoded process=(\d+)\b")
FORCE_STEREO = re.compile(r"\bforce_stereo=(Some\(\d+\)|None)(?![\w(])")


def elapsed_ms(start, end):
    if start is None or end is None:
        return None
    return round((end - start).total_seconds() * 1000, 3)


def scan(raw):
    rows = ANSI_CSI.sub(b"", raw).replace(b"\r\n", b"\n").decode("utf-8", errors="replace").split("\n")
    if rows and rows[-1] == "":
        rows.pop()
    result = {"sha256": sha256(raw).hexdigest(), "lines": len(rows)}
    result["series_profiles"] = [line.split("Xbox Series ", 1)[1].strip() for line in rows
                                 if re.match(r"^console\s+Xbox Series [SX]\b", line)]
    result["first_acp_commands"] = dict(sorted(Counter(int(match[1]) for line in rows
                                                        if (match := COMMAND.search(line))).items()))
    result["first_xapu_decoded_packets"] = dict(sorted(Counter(int(match[1]) for line in rows
                                                               if (match := FIRST_PACKET.search(line))).items()))
    markers = {
        "xma_thread": "XMA decoder:",
        "xma_thread_failed": "XMA decoder thread did not start",
        "xma_frame_failed": "XMA frame did not decode",
        "shape_context_allocation": "SHAPE context allocation",
        "flowgraph_acknowledged": "audio flowgraph acknowledged without processing",
        "xapu_decoder_connected": "audio decoder connected",
        "xapu_converter_connected": "XApu converter connected",
        "xapu_converter_command": "XApu converter pitch probe",
        "xapu_command_refused": "audio decoder: command refused",
        "spatial_init_failed": "audio: spatial init failed",
        "spatial_fallback_recovery": "audio: recovered spatial audio",
        "suspended_when_window_closed": "title: constraining then suspending (window closed)",
        "no_audio_output": "audio: the title found no audio output it could use",
    }
    result["markers"] = {name: sum(text in line for line in rows) for name, text in markers.items()}
    successes = [line for line in rows if "set up its spatial output on the default endpoint (no fallback)" in line]
    result["spatial_successes"] = len(successes)
    result["spatial_success_force_stereo"] = dict(Counter(
        (match[1] if (match := FORCE_STEREO.search(line)) else "unreported") for line in successes
    ))
    suspended_at = None
    delays = []
    for line in rows:
        if timestamp := TIMESTAMP.match(line):
            parsed = datetime.fromisoformat(timestamp[0].strip())
            if markers["suspended_when_window_closed"] in line:
                suspended_at = parsed
            if markers["no_audio_output"] in line:
                delays.append(elapsed_ms(suspended_at, parsed))
    result["no_audio_output_ms_after_window_closed"] = delays
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", type=Path)
    print(json.dumps(scan(parser.parse_args().log.read_bytes()), indent=2, sort_keys=True))
