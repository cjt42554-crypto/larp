"""Create the release host-list probe in a disposable Git archive."""
from pathlib import Path
from subprocess import run, Popen, PIPE
import sys
import shutil

ROOT = Path(__file__).resolve().parent
REF = "6bf24d1fb2da9621ddd9af4710727e5f2d2781ae"
SRC = "crates/larp-gpu/src/host/sendprep.rs"
repo, out = [Path(f).resolve() for f in sys.argv[1:]]
out.mkdir()
with Popen(["git", "-C", repo, "archive", REF], stdout=PIPE) as proc:
    run(["tar", "-xf", "-", "-C", out], stdin=proc.stdout, check=True)
    assert proc.wait() == 0
p = out/SRC

def plan(s):
    return s[s.index("fn plan_bounds("):s.index("/// Cheap zero-allocation")]

def apply(name):
    run(["git", "-C", out, "apply", "--whitespace=error-all", ROOT/name], check=True)
    return p.read_text()

original = p.read_text()
early = apply("planner-stop.patch")
batched = apply("add-batching-and-tests.patch")
conditional = apply("conditional-reads.patch")
take = original[original.index("impl Prefix {"):original.index("/// Whether `[from, to)` of `copy`")]
assert take.count("fn take(") == 1
single = take.replace("fn take(", "fn add_single(")
plain = plan(original).replace("fn plan_bounds(", "fn baseline_probe(").replace("prefix.take(", "prefix.add_single(")
stop = plan(early).replace("fn plan_bounds(", "fn early_probe(").replace("prefix.take(", "prefix.add_single(")
one = (ROOT / "single.rs").read_text()
local = (ROOT / "in-place.rs").read_text()
direct = plan(conditional).replace("fn plan_bounds(", "fn single_probe(").replace("prefix.take(", "prefix.from_slice(")
inplace = plan(conditional).replace("fn plan_bounds(", "fn inplace_probe(").replace("prefix.take(", "prefix.inline_ranges(")
probes = "".join("#[cfg(test)]\n" + fn for fn in (single, one, local, plain, direct, inplace))
p.write_text(conditional + "\n" + probes + '#[cfg(test)]\n#[path = "parts.rs"]\nmod planner_probe;\n')
shutil.copyfile(ROOT / "parts.rs", p.with_name("parts.rs"))
