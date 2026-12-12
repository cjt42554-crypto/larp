#!/usr/bin/env python3
"""Test the real queue slot declarations with controlled method bodies and mutations."""
import argparse
from pathlib import Path
import re
import csv
import subprocess
import os

PIN = "6bf24d1fb2da9621ddd9af4710727e5f2d2781ae"
SOURCE = "crates/larp-gpu/src/queue.rs"
HERE = Path(__file__).resolve().parent
COMMON = {0:"query", 2:"release", 7:"parent_device", 10:"execute", 11:"set_marker",
          12:"begin_event", 13:"end_event", 14:"signal", 15:"wait", 16:"timestamp_frequency",
          21:"suspend", 22:"resume", 26:"desc", 30:"present", 33:"execute_x", 32:"signal2_x"}
ADDITIONS = {14:"insert_gpu_marker", 15:"insert_timing_marker"}
MUTATIONS = {
    "shift": ("if slot >= 14 { slot + 2 }", "if slot >= 14 { slot + 1 }"),
    "swap": ("(21, suspend),", "(21, resume),"),
    "missing": ("(22, resume),", "(25, resume),"),
    "wrong_same_body": ("(22, resume),", "(22, duplicate_success),"),
    "wrong_signature": ("(22, resume),", "(22, wrong_abi),"),
    "newer_overwrite": ("(14, insert_gpu_marker),", "(24, insert_gpu_marker),"),
    "disable_new_entries": ("while newer && i < extra.len()", "while !newer && i < extra.len()"),
    "use_old_layout": ("f[if newer { newer_slot(slot) }", "f[if !newer { newer_slot(slot) }"),
    "wrong_resume_result": ("fn resume(_: This) -> HRESULT { 0 }", "fn resume(_: This) -> HRESULT { -1 }"),
}


def replace(text, original, change):
    if text.count(original) != 1:
        raise ValueError(f"expected one occurrence of {original}")
    return text.replace(original, change)


def harness(source, candidate, with_tests):
    start = source.index("// Keep the method item" if candidate else "/// The queue methods by their slot")
    code = source[start:source.index("static FUNCTIONS:", start)]
    names = list(COMMON.values()) + list(ADDITIONS.values()) + ["duplicate_success"]
    # No dummy function is ever called through an erased address. Give each
    # symbol a distinct readable name in a non-linked IR-only build.
    pre = """#![allow(dead_code, unused_imports, clippy::upper_case_acronyms)]
type This = *const ();
type HRESULT = i32;
const S_OK: HRESULT = 0;
const QUEUE: usize = 0;
mod object {
    pub use super::parent_device;
    pub const fn d3d12_object(x: [*const (); 38]) -> [*const (); 38] { x }
    pub const fn missing_table<const Q: usize, const N: usize>() -> [*const (); N] {
        [std::ptr::null(); N]
    }
}
"""
    for name in names:
        if not with_tests:
            pre += f'#[unsafe(export_name = "queue_probe_{name}")]\n'
        pre += 'pub extern "system" fn ' + name + '(_: This) -> HRESULT { 0 }\n'
    pre += 'pub extern "C" fn wrong_abi(_: u64, _: u64) {}\n'
    if with_tests:
        a = source.index("    fn queue_method_ids(")
        b = source.index("    #[test]\n    fn two_same_kind_queues", a)
        return pre + code + "\n#[cfg(test)]\nmod tests {\n    use super::*;\n" + source[a:b] + "}\n"
    return pre + code + """
#[repr(transparent)]
pub struct Slots([*const (); 38]);
// SAFETY: the two immutable tables only contain static function addresses and nulls.
unsafe impl Sync for Slots {}
#[unsafe(no_mangle)]
pub static OLD: Slots = Slots(queue_table(false));
#[unsafe(no_mangle)]
pub static NEW: Slots = Slots(queue_table(true));
"""


def staged(repo, work):
    ref = subprocess.check_output(["git", "-C", repo, "show", f"{PIN}:{SOURCE}"], text=True)
    file = work / SOURCE
    file.parent.mkdir(parents=True)
    file.write_text(ref)
    subprocess.run(["git", "-C", work, "apply", "--whitespace=error-all",
                    HERE / "queue-method-identity.patch"], check=True)
    return ref, file.read_text()


def table(ir, key):
    line, = [row for row in ir.splitlines() if row.startswith("@" + key + " = ")]
    data = line.split("constant ",1)[-1]
    entries = []
    # rustc may group consecutive null pointer slots into an array of bytes.
    for match in re.finditer(r"ptr @queue_probe_(\w+)|\[(\d+) x i8\] (?:zeroinitializer|c\"[^\"]*\")|ptr null",data):
        if match[1]:
            entries.append(match[1])
        elif match[2]:
            assert int(match[2]) % 8 == 0
            entries.extend(["-"] * (int(match[2])//8))
        else:
            entries.append("-")
    assert len(entries) == 38, (len(entries), line[:220])
    return entries


def check_tables(ref, changed, root, target):
    expected = {
        "OLD": COMMON,
        "NEW": {(k if k < 14 else k+2):v for k,v in COMMON.items()} | ADDITIONS,
    }
    baseline = {}
    for kind, s in (("base",ref),("candidate",changed)):
        src = root / (kind + ".rs")
        ir = src.with_suffix(".ll")
        src.write_text(harness(s,kind=="candidate",False))
        subprocess.run(["rustc","--edition","2024","--target",target,"--emit=llvm-ir",
                        "--crate-type","lib","-Ccodegen-units=1","-Copt-level=0","-o",ir,src],check=True)
        for key, mapping in expected.items():
            registered = table(ir.read_text(), key)
            assert registered == [mapping.get(i, "-") for i in range(38)], key
            assert baseline.setdefault(key,registered)==registered
    return [(target, key, offset, before) for key, table_rows in baseline.items()
            for offset, before in enumerate(table_rows)]


def check_mutations(candidate, out):
    clean = harness(candidate,True,True)
    order = [("positive",clean)]
    for name, (old,new) in MUTATIONS.items():
        modified = replace(clean,old,new)
        if name == "swap":
            modified = replace(modified,"(22, resume),","(22, suspend),")
        order.append((name,modified))
    results = []
    for label, source in order:
        rs = out / f"{label}.rs"
        rs.write_text(source)
        executable = rs.with_suffix(".bin")
        subprocess.run(["rustc","--edition","2024","--test","-O","-Clto=thin",
                        "--crate-name","queue_table_probe",rs,"-o",executable],check=True)
        proc = subprocess.run([executable,"--test-threads=1"],capture_output=True,text=True)
        (out / f"{label}.log").write_text(proc.stdout+proc.stderr)
        counts = re.search(r"test result: .*?(\d+) passed; (\d+) failed;",proc.stdout)
        assert counts and sum(map(int, counts.groups()))==2
        ok, failed = map(int, counts.groups())
        errors = sorted(re.findall(r"^test tests::(\w+) \.\.\. FAILED",proc.stdout,re.M))
        if label == "positive":
            assert proc.returncode == 0 and ok == 2
        else:
            assert proc.returncode == 101 and failed == len(errors) >= 1
        results.append((label,ok,failed,",".join(errors) or "-"))
    return results


def emit(path, labels, rows):
    with path.open("w",newline="") as out:
        writer = csv.writer(out,delimiter="\t",lineterminator="\n")
        writer.writerow(labels.split())
        writer.writerows(rows)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("repo",type=Path)
    cli.add_argument("output",type=Path)
    cli.add_argument("--ir-only",action="store_true")
    cli.add_argument("--targets",nargs="+",default=["x86_64-unknown-linux-gnu","x86_64-pc-windows-gnu"])
    args = cli.parse_args()
    root=args.output.resolve()
    root.mkdir()
    old, new = staged(args.repo.resolve(), root)
    rows=[]
    for target in args.targets:
        trial=root/target
        trial.mkdir()
        rows.extend(check_tables(old,new,trial,target))
    emit(root/"layout.tsv","target table index method",rows)
    print(f"Checked {len(rows)} queue slots including unused markers.",flush=True)
    if not args.ir_only:
        data=check_mutations(new, root)
        emit(root/"mutations.tsv","input passed failed rejecting_tests",data)
        print(f"{len(data)-1} mutations rejected.")
