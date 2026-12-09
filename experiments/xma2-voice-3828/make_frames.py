#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Materialize two synthetic stereo frame payloads, optionally check the packet stream with FFmpeg."""
import argparse
import array
from pathlib import Path
import struct
import subprocess
import tempfile

BITS = 546
NAMES = ("stereo-frame-valid", "stereo-inverted-valid")
# Generated with LarpCity's stereo_frame() at 1bbec0a4. The second signal
# reverses the vec4 coefficient sign pattern. Both use two trailer bits.
FRAMES = (
    bytes.fromhex("04450001e2020000fffffe7fffff4150541505415054150541505415054150541505124924924924ab4150541505415054150541505415054150541505124924924924ab00"),
    bytes.fromhex("04450001e2020000fffffe7fffff40b02c0b02c0b02c0b02c0b02c0b02c0b02c0b02924924924924ab40b02c0b02c0b02c0b02c0b02c0b02c0b02c0b02924924924924ab00"),
)


def wave_file(density, fixed_frame=None):
    packets = []
    for p in range(20):
        packet = bytearray(b"\xff" * 2048)
        packet[:4] = (density << 26).to_bytes(4, "big")
        for j in range(density):
            frame = FRAMES[(p+j) % 2 if fixed_frame is None else fixed_frame]
            for k in range(BITS):
                more = k == BITS-1
                bit = int(j+1 < density) if more else (frame[k//8] >> (7-k%8)) & 1
                pos = 32+j*BITS+k
                flag = 1 << (7-pos%8)
                packet[pos//8] = (packet[pos//8] & ~flag) | (bit << (7-pos%8))
        packets.append(packet)
    data = b"".join(packets)
    samples = 512 * density * len(packets)
    fmt = struct.pack("<HHIIHHH", 0x166, 2, 48000, round(len(data)*48000/samples), 2048, 16, 34)
    fmt += struct.pack("<HIIIIIIIBBH", 1, 3, samples, 2048, 0, samples, 0, 0, 0, 4, len(packets))

    def chunk(name, payload):
        return name + struct.pack("<I", len(payload)) + payload + b"\x00" * (len(payload)%2)

    body = b"WAVE" + chunk(b"fmt ", fmt) + chunk(b"data", data)
    return b"RIFF" + struct.pack("<I", len(body)) + body


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--out", type=Path, default=Path(__file__).resolve().parent)
    cli.add_argument("--verify-ffmpeg", action="store_true")
    args = cli.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    for name, data in zip(NAMES, FRAMES):
        assert len(data) == (BITS+7)//8 and int.from_bytes(data[:2], "big") >> 1 == BITS
        (args.out / (name + ".bin")).write_bytes(data)
    if args.verify_ffmpeg:
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "synthetic.wav"
            for density in (3, 24):
                path.write_bytes(wave_file(density))
                raw = subprocess.check_output(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-xerror",
                                               "-i", str(path), "-c:a", "pcm_s16le", "-f", "s16le", "pipe:1"])
                samples = array.array("h")
                samples.frombytes(raw)
                peak = max(map(abs, samples))
                assert peak > 0
                print(f"{density} frames per packet: {len(samples)//2} stereo sample frames, peak {peak}")


if __name__ == "__main__":
    main()
