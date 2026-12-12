#!/usr/bin/env python3
"""Install an isolated probe using the upstream test disk store, fake driver and warm decision."""
from pathlib import Path
from hashlib import sha256
import sys

ROOT = Path(__file__).resolve().parent
tree = Path(sys.argv[1]).resolve()
pipe = tree/"crates/larp-gpu/src/pipeline"


def edit(name, old, updated):
    p = pipe/name
    text = p.read_text()
    if text.count(old) != 1:
        raise ValueError(f"expected a single anchor in {name}")
    p.write_text(text.replace(old, updated))
    print(name, sha256(p.read_bytes()).hexdigest())


lookup = "lookup-v2.rs" if "const SCOPE: usize" in (pipe/"manifest.rs").read_text() else "lookup.rs"
edit("manifest.rs", "#[cfg(test)]\nmod tests {", "#[cfg(test)]\npub(super) mod tests {")
edit("manifest.rs", "    fn parts() -> Parts {", (ROOT/lookup).read_text() + "\n    fn parts() -> Parts {")
edit("make.rs", "\nfn warm_or_make<T>(", "\npub(super) fn warm_or_make<T>(")
test = pipe/"blobs/tests.rs"
test.write_text(test.read_text() + "\n" + (ROOT/"disk.rs").read_text())
print("blobs/tests.rs", sha256(test.read_bytes()).hexdigest())
