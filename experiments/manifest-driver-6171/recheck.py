#!/usr/bin/env python3
"""Exercise the unmodified trial merges and verify their manifest source identities."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import os,subprocess as sp,sys,json,re

ROOT=Path(__file__).resolve().parent
RECT="378297776ab1c16b19f8191a14bbcf78785336b5"
ALIAS="4b92c07c467209639a1ffe6aa80d15fd2bcb66fe"
V2="033221e4deef244b90663011620250c23b8f1e83"
EXPECTED={"scope":(V2,"2a0f6c2aa4d79cb68a94cffa77b006af5461fb05"),
          "alias":(ALIAS,"fd0511017ccb3127bd36abaa8dbac1c997ece8a5")}
FILE="crates/larp-gpu/src/pipeline/manifest.rs"
REGRESSIONS=["a_lease_resolves_the_page_a_give_back_names","a_give_back_of_a_leased_block_rests_it",
             "settling_a_resting_block_still_leased_keeps_it_resting","identity_follows_the_piece_not_the_address"]


def trial(repo,out,label):
    git=lambda *args:sp.check_output(["git","-C",repo,*args],text=True).strip()
    left,expected=EXPECTED[label]
    tree=git("merge-tree","--write-tree",left,RECT)
    assert tree==expected
    blob=git("rev-parse",tree+":"+FILE)
    assert blob==git("rev-parse",left+":"+FILE)
    print(label,tree,blob,flush=True)
    with TemporaryDirectory(dir=out,prefix="extract-") as tmp:
        source=Path(tmp)
        with sp.Popen(["git","-C",repo,"archive",tree],stdout=sp.PIPE) as process:
            sp.run(["tar","-C",source,"-xf","-"],stdin=process.stdout,check=True)
            if process.wait():raise RuntimeError("archive failed")
        assert "LARP_ARENA_KEEP" not in (source/FILE).read_text()
        for file in (source/"crates").rglob("*.rs"):
            file.touch()
        cmd=["cargo","test","--locked","--offline","--lib","-p","larp-gpu","-j","3",
             "--target","x86_64-pc-windows-gnu","--no-run","--message-format=json"]
        with (out/(label+".build")).open("w") as log:
            status=sp.run(cmd,cwd=source,text=True,stdout=sp.PIPE,stderr=log)
        rows=[json.loads(row) for row in status.stdout.splitlines()]
        if status.returncode:
            for r in rows:
                if r["reason"]=="compiler-message" and r["message"]["level"]=="error":
                    print(r["message"]["rendered"],file=sys.stderr)
            status.check_returncode()
        binary,=[Path(r["executable"]) for r in rows if r["reason"]=="compiler-artifact" and r["target"]["name"]=="larp_gpu"
                 and r["profile"]["test"] and not r["fresh"]]
        print("executable",sha256(binary.read_bytes()).hexdigest(),flush=True)
        cmd=["xvfb-run","-a",os.environ["MANIFEST_WINE"],binary,"--test-threads=1","--nocapture",
             "pipeline::manifest::tests::",*REGRESSIONS]
        with (out/(label+".log")).open("w") as f:
            sp.run(cmd,stdout=f,stderr=sp.STDOUT,cwd=out,check=True,timeout=180)
        s=(out/(label+".log")).read_text()
        tests=re.findall(r"^test ([\w:]+) \.\.\.",s,re.M)
        manifest=sum(t.startswith("pipeline::manifest::tests::") for t in tests)
        assert manifest>=10 and len(tests)==manifest+4
        assert all(sum(t.endswith("::"+n) for t in tests)==1 for n in REGRESSIONS)
        assert f"test result: ok. {len(tests)} passed; 0 failed; 0 ignored;" in s
        print("passed",manifest,"manifest tests and",len(tests)-manifest,"rectangle regressions",flush=True)
        (out/(label+"-names.txt")).write_text("\n".join(tests)+"\n")


if __name__=="__main__":
    if not __debug__:
        raise RuntimeError("Use without -O")
    repo,out=map(lambda s:Path(s).resolve(),sys.argv[1:3])
    out.mkdir(exist_ok=True)
    for name in ("tmp","cache"):
        (out/name).mkdir(exist_ok=True)
    os.environ.update(CARGO_INCREMENTAL="0",CARGO_PROFILE_TEST_DEBUG="0",CARGO_TARGET_DIR=str(out/"target"),
                      TMPDIR=str(out/"tmp"),XDG_CACHE_HOME=str(out/"cache"),WINEDEBUG="-all",
                      WINEPREFIX=os.environ["MANIFEST_WINEPREFIX"],WINEDLLOVERRIDES="mscoree=d;mshtml=d",
                      VK_DRIVER_FILES=str(out/"no-physical-device.json"))
    for var in ("DISPLAY","WAYLAND_DISPLAY","VK_ADD_DRIVER_FILES","VK_ICD_FILENAMES"):
        os.environ.pop(var,None)
    for arm in sys.argv[3:] or EXPECTED:
        trial(repo,out,arm)
