#!/usr/bin/env python3
"""Rebuild the same 49-workload fixture around the unmodified upstream planner."""
from pathlib import Path
from hashlib import sha256
import subprocess as sp
import sys

HERE = Path(__file__).resolve().parent
PIN = "35746f06691f80007b0e9f7753aaadeacc196983"
PARENT = "80f1aad68e17f09d46f2bdb71d6b377487f1c9d1"
SRC = "crates/larp-gpu/src/host/sendprep.rs"
repo, out = (Path(x).resolve() for x in sys.argv[1:])
out.mkdir()
with sp.Popen(["git", "-C", repo, "archive", PIN], stdout=sp.PIPE) as child:
    sp.run(["tar", "-xf", "-", "-C", out], stdin=child.stdout, check=True)
    assert child.wait() == 0
p = out / SRC
control = p.read_text()
old = sp.check_output(["git", "-C", repo, "show", f"{PARENT}:{SRC}"]).decode()
impl = "impl Prefix {"
edge = "/// Whether `[from, to)` of `copy`"
safety = "fn is_cut_safe("
planning = "fn plan_bounds("
end = "/// Cheap zero-allocation"


def common(text):
    return (text[:text.index(impl)], text[text.index(edge):text.rindex("/// Returns ",0,text.index(safety))],
            text[text.index(end):text.index("#[cfg(test)]\nmod tests")])


def apply(name):
    sp.run(["git","-C",out,"apply","--whitespace=error-all",HERE/(name+".patch")], check=True)
    return p.read_text()


def swap(text, old, new):
    assert text.count(old) == 1
    return text.replace(old, new)


assert common(old) == common(control)
combined = apply("stack-on-main")
assert common(combined) == common(control)
assert sha256(combined.encode()).hexdigest() == "60fee1d9028dde2638922c7c1873074fee5488c9353d13825765330cb2f661cb"
p.write_text(old)
early = apply("candidate-early")
assert common(early) == common(control)
assert apply("candidate-followup") == combined
pieces = []
for name, text in (("inplace",old),("early",early),("both",combined)):
    add = text[text.index(impl):text.index(edge)]
    safe = text[text.index(safety):text.index("/// Computes group boundaries")]
    plan = text[text.index(planning):text.index(end)]
    method = f"append_{name}("
    pieces.append(swap(add, "fn take(", "fn " + method))
    pieces.append(swap(safe, safety, f"fn safe_{name}("))
    plan = swap(plan, planning, f"fn {name}_probe(")
    plan = swap(plan, "prefix.take(", "prefix." + method)
    pieces.append(swap(plan, "is_cut_safe(", f"safe_{name}("))
    print(name,sha256(text.encode()).hexdigest())
p.write_text(control + "\n" + "".join("#[cfg(test)]\n" + s for s in pieces)
             + '#[cfg(test)]\n#[path = "parts.rs"]\nmod planner_probe;\n')
fixture = (HERE/"parts.rs").read_text()
fixture = swap(fixture, '''("inplace", plan_bounds),
            ("early", super::early_probe),
            ("envelope", super::envelope_probe),''', '''("main", plan_bounds),
            ("inplace", super::inplace_probe),
            ("early", super::early_probe),''')
p.with_name("parts.rs").write_text(fixture)
print("assembled", sha256(p.read_bytes()).hexdigest())
print("fixture", sha256(fixture.encode()).hexdigest())
