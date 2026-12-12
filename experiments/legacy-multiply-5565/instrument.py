"""Add only the two ignored cache tests to a fresh export."""
from pathlib import Path
import sys

root=Path(sys.argv[1])/"crates/larp-gpu/src"
for path,source in (("shader_cache", "cache_probe.rs"),("pipeline/manifest", "manifest_probe.rs")):
    folder=root/path
    folder.mkdir(parents=True, exist_ok=True)
    with (folder/"cache_probe.rs").open("xb") as f:
        f.write(Path(__file__).with_name(source).read_bytes())
    with folder.with_suffix(".rs").open("a",encoding="utf-8",newline="\n") as f:
        f.write("\n#[cfg(test)]\nmod cache_probe;\n")
