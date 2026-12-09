"""Assemble each labeled arithmetic fixture with LLVM's AMD assembler."""

from pathlib import Path
import re
import subprocess
import sys


def assemble(clang, target):
    source = Path(__file__).with_name(f"ops-{target}.s")
    listing = subprocess.check_output(
        [
            clang, "-cc1as", "-triple", "amdgcn-amd-amdhsa", "-target-cpu", target,
            "-show-encoding", "-filetype", "asm", str(source), "-o", "-",
        ],
        text=True,
    )
    sections = re.split(r"^(\w+):\s*$", listing, flags=re.MULTILINE)
    for name, block in zip(sections[1::2], sections[2::2], strict=True):
        encodings = re.findall(r"encoding: \[([^\]]+)\]", block)
        words = b"".join(bytes(int(byte, 16) for byte in row.split(",")) for row in encodings)
        assert words and len(words) % 4 == 0, name
        yield name, [int.from_bytes(words[i:i + 4], "little") for i in range(0, len(words), 4)]


clang = sys.argv[1] if len(sys.argv) > 1 else "clang"
for target in ("gfx1036", "gfx1010"):
    for label, opcodes in assemble(clang, target):
        print(label, *(f"{word:08x}" for word in opcodes), sep="\t")
