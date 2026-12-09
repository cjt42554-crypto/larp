"""Ask LLVM to assemble the canonical operands and pass its bytes to Larp."""

from pathlib import Path
import re
import subprocess


source = Path(__file__).with_name("larp-ops.s")
assembly = subprocess.check_output(
    [
        "clang", "-cc1as", "-triple", "amdgcn-amd-amdhsa", "-target-cpu", "gfx1036",
        "-show-encoding", "-filetype", "asm", str(source), "-o", "-",
    ],
    text=True,
)
encodings = re.findall(r"encoding: \[([^\]]+)\]", assembly)
words = [bytes(int(x, 16) for x in form.split(",")) for form in encodings]
assert [len(word) for word in words] == [4] * 5
source.with_suffix(".bin").write_bytes(b"".join(words))
print(assembly, end="")
