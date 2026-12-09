"""Assert the trace is capped and each tested PCM hash agrees with the unmodified source."""
import argparse
from pathlib import Path
import re
from collections import Counter

TAGS = re.compile(r"(?:PCM_PITCH|PCM_FIFO|OPUS_CONVERT|OPUS_DECODE_ONLY) .+\bfnv1a64=[0-9a-f]{16}")


def parse(path):
    text = path.read_text(encoding="utf-8-sig")
    assert "test result: ok. 4 passed; 0 failed" in text, path
    lines = text.splitlines()
    tones = [match[0] for line in lines if (match := TAGS.search(line))]
    assert len(tones) == 8
    return lines, tones


def counts(lines, marker):
    values = [re.search(r"\bprocess=([23])\b", line)[1] for line in lines if marker in line]
    return Counter(values)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("logs", type=Path)
    args = parser.parse_args()
    data = {name: parse(args.logs / f"{name}.log") for name in ("baseline", "disabled", "enabled")}
    first = data["baseline"][1]
    for name, (lines, measurements) in data.items():
        assert measurements == first, name
        connected = counts(lines, 'XApu converter connected')
        converted = counts(lines, 'XApu converter pitch probe')
        if name == "enabled":
            assert connected == {"2": 1, "3": 1}
            assert converted == {"2": 8, "3": 8}
            for line in lines:
                if 'XApu converter pitch probe' in line:
                    assert all(f"{field}=" in line for field in (
                        "target_pitch", "pitch_ramp", "input_length", "output_frames", "output_bytes",
                        "queued_before", "queued_after", "pitch_before", "result_pitch",
                    ))
        else:
            assert not connected and not converted
    print("Eight synthetic output signatures identical in all three runs. Disabled trace emits zero lines. Enabled yields 2 connection and 16 command lines.")


if __name__ == "__main__":
    main()
