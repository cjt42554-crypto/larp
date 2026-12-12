#!/usr/bin/env python3
"""Build the same input and path probe with and without the alias exclusion."""
from pathlib import Path
from hashlib import sha256
from tempfile import TemporaryDirectory
import sys
import shutil
import subprocess as sp
import os
import json

ROOT=Path(__file__).resolve().parent
BASE="b0cef1a4ae7044af7ddee5930e637b1a1209e860"
ALIAS="4b92c07c467209639a1ffe6aa80d15fd2bcb66fe"
SCOPES="033221e4deef244b90663011620250c23b8f1e83"
PINS={"main":BASE,"alias":"354bebc7ff5c7e8ef8411f6f3021b5aea159f5ea","scopes":"ed2da6b6ab4dd18d50ab1b72d3c78a0e45338aeb"}


def replace(s,old,new):
    if s.count(old)!=1:
        raise ValueError(old)
    return s.replace(old,new)


def install(src):
    directory=src/"crates/larp-gpu/src/pipeline"
    manifest=directory/"manifest.rs"
    s=replace(manifest.read_text(),"#[cfg(test)]\nmod tests {","#[cfg(test)]\npub(super) mod tests {")
    hook=(ROOT/"manifest.rs").read_text()
    if "const SCOPE: usize" in s:
        hook=replace(hook,".and_then(|table| table.get(&title).map(to_hex));",
                     ".and_then(|table| expected_in(&table, &to_hex(&title), [9; SCOPE]));")
        hook=replace(hook,"vec![(title, hex16(pso).unwrap())]","vec![(title, [9; SCOPE], hex16(pso).unwrap())]")
    needle="    fn parts() -> Parts {"
    manifest.write_text(replace(s,needle,hook+"\n"+needle))
    make=directory/"make.rs"
    make.write_text(replace(make.read_text(),"\nfn warm_or_make<T>(","\npub(super) fn warm_or_make<T>("))
    tests=directory/"blobs/tests.rs"
    tests.write_text(tests.read_text()+"\n"+(ROOT/"names.rs").read_text())
    return [sha256(p.read_bytes()).hexdigest() for p in (manifest,make,tests)]


def build(repo,out,arm,installer=install):
    pin=PINS[arm]
    if arm in ("alias","scopes"):
        branch=ALIAS if arm=="alias" else SCOPES
        tree=sp.check_output(["git","-C",repo,"merge-tree","--write-tree",BASE,branch],text=True).strip()
        if tree!=pin:
            raise ValueError(tree)
    with TemporaryDirectory(dir=out,prefix="source-") as tmp:
        src=Path(tmp)
        with sp.Popen(["git","-C",repo,"archive",pin],stdout=sp.PIPE) as p:
            sp.run(["tar","-C",src,"-xf","-"],stdin=p.stdout,check=True)
            if p.wait():
                raise RuntimeError("git archive failed")
        hashes=installer(src)
        for file in (src/"crates").rglob("*.rs"):
            file.touch()
        cmd=["cargo","test","--lib","-p","larp-gpu","--offline","--locked","--no-run","-j","3",
             "--target","x86_64-pc-windows-gnu","--message-format=json"]
        env=os.environ.copy()
        env.update(CARGO_TARGET_DIR=str(out/"target"),CARGO_PROFILE_TEST_DEBUG="0",CARGO_INCREMENTAL="0")
        with (out/(arm+"-paths.build")).open("w") as log:
            process=sp.run(cmd,env=env,cwd=src,stdout=sp.PIPE,stderr=log,text=True)
        messages=[json.loads(line) for line in process.stdout.splitlines()]
        if process.returncode:
            for r in messages:
                if r["reason"]=="compiler-message" and r["message"]["level"]=="error":
                    print(r["message"]["rendered"],file=sys.stderr)
            process.check_returncode()
        binary,=[r["executable"] for r in messages if r["reason"]=="compiler-artifact" and r["target"]["name"]=="larp_gpu"
                 and r["profile"]["test"] and not r["fresh"]]
        dest=out/(arm+"-paths.exe")
        if dest.exists():
            raise FileExistsError(dest)
        shutil.copy2(binary,dest)
        print(arm,pin,*hashes,sha256(dest.read_bytes()).hexdigest(),sep="\t",flush=True)


if __name__=="__main__":
    repo,out=map(lambda s:Path(s).resolve(),sys.argv[1:3])
    out.mkdir(exist_ok=True)
    for arm in sys.argv[3:] or PINS:
        build(repo,out,arm)
