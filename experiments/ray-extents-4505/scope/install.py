"""Install the rule-key comparison in a disposable baseline checkout."""

import json
from pathlib import Path
import re
import shutil
import sys

base = Path(sys.argv[1]).resolve() / "crates/larp-shader/src"
candidate = Path(sys.argv[2]).resolve() / "crates/larp-shader/src"
assert base != candidate
lib = (base / "lib.rs").read_text().split("pub fn sources()", 1)[1].split("pub fn scoped_sources()", 1)[0]
core = re.findall(r'include_str!\("([^"]+)"\)', lib)
assert core and all((base / p).read_bytes() == (candidate / p).read_bytes() for p in core)
print(f"{len(core)} global source inputs identical")
shutil.copyfile(candidate / "emit/rayquery.rs", base / "emit/rayquery-candidate.txt")
key_source = base / "emit/by_hash.rs"
text = key_source.read_text()
anchor = "mod tests {\n"
assert text.count(anchor) == 1 and "mod actual_ray_cache_scope;" not in text
test_path = Path(__file__).with_name("compare.rs").resolve().as_posix()
key_source.write_text(text.replace(anchor, anchor + f"    #[path = {json.dumps(test_path, ensure_ascii=False)}]\n    mod actual_ray_cache_scope;\n"))
