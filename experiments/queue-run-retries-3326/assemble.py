"""Build four copies of the production planner inside one isolated HostList test binary."""

from hashlib import sha256
from pathlib import Path
from subprocess import run, Popen, PIPE, check_output
import sys
import shutil

ROOT = Path(__file__).resolve().parent
REF = "80f1aad68e17f09d46f2bdb71d6b377487f1c9d1"
SRC = "crates/larp-gpu/src/host/sendprep.rs"
repo, out = [Path(f).resolve() for f in sys.argv[1:]]
out.mkdir()
with Popen(["git", "-C", repo, "archive", REF], stdout=PIPE) as proc:
    run(["tar", "-xf", "-", "-C", out], stdin=proc.stdout, check=True)
    assert proc.wait() == 0
p = out / SRC
original = p.read_text()
assert p.read_bytes() == check_output(["git", "-C", repo, "show", REF + ":" + SRC])
probes = []
for role in ("early", "envelope", "both"):
    p.write_text(original)
    if role in ("envelope", "both"):
        run(["git", "-C", out, "apply", "--whitespace=error-all", ROOT / "adjacent-envelope.patch"], check=True)
    if role in ("early", "both"):
        run(["git", "-C", out, "apply", "--whitespace=error-all", ROOT / "defer-prefix.patch"], check=True)
    text = p.read_text()
    take = text[text.index("impl Prefix {"):text.index("/// Whether `[from, to)` of `copy`")]
    safe = text[text.index("fn is_cut_safe("):text.index("/// Computes group boundaries")]
    plan = text[text.index("fn plan_bounds("):text.index("/// Cheap zero-allocation")]
    assert take.count("fn take(") == 1 and plan.count("prefix.take(") == 1
    assert plan.count("is_cut_safe(") == 1
    method = "append_" + role + "("
    probes.append(take.replace("fn take(", "fn " + method))
    probes.append(safe.replace("fn is_cut_safe(", "fn safe_" + role + "("))
    probes.append(plan.replace("fn plan_bounds(", f"fn {role}_probe(").replace("prefix.take(", "prefix." + method)
                      .replace("is_cut_safe(", "safe_" + role + "("))
    print(role, sha256(text.encode()).hexdigest())
p.write_text(original + "\n" + "".join("#[cfg(test)]\n" + code for code in probes)
             + '#[cfg(test)]\n#[path = "parts.rs"]\nmod planner_probe;\n')
shutil.copyfile(ROOT / "parts.rs", p.with_name("parts.rs"))
print("assembled", sha256(p.read_bytes()).hexdigest())
