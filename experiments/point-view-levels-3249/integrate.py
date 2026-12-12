"""Combine two public source snapshots in an isolated index for regression testing."""

from pathlib import Path
import os
import re
import sys
import subprocess as sp
import tempfile

repo = Path(sys.argv[1]).resolve()
pin = "55d0a172cf4cbce055bab60d29add08e7500755a"
head = "feee14507401eaed1a9aec36aacb9fc57df4a24f"
dest = Path(sys.argv[2]).resolve()


def git(*args, env=None):
    return sp.check_output(["git", "-C", repo, *args], env=env).decode()


res = sp.run(
    [
        "git",
        "-C",
        repo,
        "-c",
        "merge.conflictStyle=zdiff3",
        "merge-tree",
        "--write-tree",
        "--name-only",
        pin,
        head,
    ],
    text=True,
    capture_output=True,
)
assert res.returncode == 1
merge, *paths = res.stdout.split("\n\n")[0].splitlines()
assert len(paths) == 5
with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
    env = dict(os.environ, GIT_INDEX_FILE=str(Path(tmp) / "index"))
    git("read-tree", merge, env=env)
    for name in paths:
        text = git("show", merge + ":" + name)

        def resolve(m):
            main, pr = m.groups()
            if name.endswith("descriptor/host.rs"):
                assert (
                    main.endswith("assert!(dynamic_refusal_due(2048));\n")
                    and "a_2d_view_with_a_lower_level_clamp_is_found" in pr
                )
                return main + "    }\n\n" + pr
            if name.endswith("emit/mod.rs"):
                names = sorted({v.strip() for arm in (main, pr) for v in arm.split(",") if v.strip()})
                return (
                    "\n".join(
                        "    " + ", ".join(names[i : i + 4]) + "," for i in range(0, len(names), 4)
                    )
                    + "\n"
                )
            assert name.endswith(("lower.rs", "manifest.rs", "shader_cache.rs"))
            return main + pr

        text, count = re.subn(
            r"^<<<<<<< .*?\n(.*?)^\|{7} [^\n]*\n.*?^=======\n(.*?)^>>>>>>> [^\n]+\n",
            resolve,
            text,
            flags=re.S | re.M,
        )
        assert count == 1 and "<<<<<<<" not in text
        f = Path(tmp) / "resolved"
        f.write_text(text)
        sha = git("hash-object", "-w", f).strip()
        git("update-index", "--add", "--cacheinfo", f"100644,{sha},{name}", env=env)
    tree = git("write-tree", env=env).strip()
    git("diff", "--check", pin, tree)
    print("tree", tree)
    dest.mkdir()
    with sp.Popen(["git", "-C", repo, "archive", tree], stdout=sp.PIPE) as p:
        sp.run(["tar", "-C", dest, "-xf", "-"], stdin=p.stdout, check=True)
        assert p.wait() == 0
