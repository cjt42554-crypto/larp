"""Attach the timing fixture to the ray-query module of a disposable source checkout."""

import json
from pathlib import Path
import sys

checkout = Path(sys.argv[1]).resolve()
source = checkout / "crates/larp-shader/src/emit/rayquery.rs"
text = source.read_text()
assert "fn emit_ray_valid(" in text and "mod guard_bench;" not in text
fixture = Path(__file__).with_name("guard_bench.rs").resolve().as_posix()
source.write_text(text + f'\n#[cfg(test)]\n#[path = {json.dumps(fixture, ensure_ascii=False)}]\nmod guard_bench;\n')
