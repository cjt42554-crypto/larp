#!/usr/bin/env python3
"""Check the archived stereo worker witness against the packaged probe and fixture."""

import csv
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parent / "kit"
FRAME_SAMPLES = 512
CHANNELS = 2
SAMPLE_BYTES = 2
RATE = 48_000
BLOCK_BYTES = 256
PACKET_BYTES = 2048
HEADER_BITS = 32


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read_witness():
    line, = (HERE / "worker-smoke.txt").read_text(encoding="utf-8").splitlines()
    passed, *fields = line.split()
    require(passed == "PASS", "missing completed-worker witness")
    pairs = [field.split("=", 1) for field in fields]
    witness = {key: int(value) for key, value in pairs}
    require(len(witness) == len(pairs), "duplicate worker witness fields")
    return witness


def main():
    receipt = json.loads((HERE / "receipt.json").read_text(encoding="utf-8"))
    encoded = (KIT / "active-stereo.hex").read_bytes()
    frame = bytes.fromhex(encoded.decode("ascii"))
    require(digest(encoded) == receipt["bundle_hex_sha256"], "hex fixture text hash differs")
    require(digest(frame) == receipt["frame_sha256"], "decoded frame bytes hash differs")
    require(digest((KIT / "probe.rs").read_bytes()) == receipt["adapted_probe_sha256"],
            "kit probe differs from the worker witness source")

    bits = int.from_bytes(frame[:2], "big") >> 1
    require(len(frame) == (bits + 7) // 8 == 29 and bits == 226, "unexpected stereo frame length")
    bitstring = "".join(f"{byte:08b}" for byte in frame)
    require(bitstring[bits - 2:bits] == "00" and "1" not in bitstring[bits:],
            "expected clear trailer and zero storage padding")

    with (HERE / "decoder-reference.tsv").open(encoding="utf-8", newline="") as stream:
        reference, = csv.DictReader(stream, delimiter="\t")
    require(reference["fixture_sha256"] == digest(frame), "standalone reference uses another frame")
    require((int(reference["channels"]), int(reference["declared_bits"]), int(reference["bytes"]))
            == (CHANNELS, bits, len(frame)), "standalone reference geometry differs")
    require(int(reference["trailer_bits"]) == bits - int(reference["payload_consumed_bits"]) == 2,
            "standalone reference trailer differs")

    witness = read_witness()
    pcm_frames_per_block = BLOCK_BYTES // (SAMPLE_BYTES * CHANNELS)
    require(witness["worker_threads"] == 1 and witness["frames"] == 2,
            "unexpected worker or frame count")
    require((witness["packet_bytes"], witness["frame_bits"], witness["cursor_bits"])
            == (PACKET_BYTES, bits, HEADER_BITS), "worker packet or loop geometry differs")
    produced = witness["produced_per_channel"]
    require(produced == witness["frames"] * FRAME_SAMPLES
            == witness["output_ring_blocks"] * pcm_frames_per_block, "output frame geometry differs")
    require(witness["bytes"] == witness["output_ring_blocks"] * BLOCK_BYTES
            == produced * CHANNELS * SAMPLE_BYTES, "output ring byte count differs")
    require(witness["tick_ns"] == 4 * pcm_frames_per_block * 1_000_000_000 // RATE,
            "four-block default tick differs")
    for key in ("left_nonzero", "right_nonzero", "unequal"):
        first = witness[f"first_{key}"]
        total = witness[key]
        require(0 < first <= FRAME_SAMPLES and 0 < total - first <= produced - FRAME_SAMPLES,
                f"worker stereo count is inconsistent for {key}")

    sample_words = int(reference["samples_after_flush"])
    counts = [int(reference[k]) for k in ("negative", "zero", "positive")]
    flush_words = FRAME_SAMPLES // 2 * CHANNELS
    require(all(count >= 0 for count in counts) and sum(counts) == sample_words
            == produced * CHANNELS + flush_words, "standalone reference sample count differs")
    published_nonzero = witness["left_nonzero"] + witness["right_nonzero"]
    require(0 <= counts[0] + counts[2] - published_nonzero <= flush_words,
            "worker prefix and standalone reference sign counts disagree")
    print(f"PCM receipt verified: {bits}-bit stereo frame, {witness['bytes']} ring bytes, "
          f"{witness['left_nonzero']}/{witness['right_nonzero']} nonzero L/R samples, "
          f"{witness['unequal']} unequal pairs")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError) as error:
        raise SystemExit(f"PCM receipt failed: {error}") from error
