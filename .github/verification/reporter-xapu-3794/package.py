"""Smoke-test the native release binary and assemble the signed-in user artifact."""
import argparse
from hashlib import sha256
import os
from pathlib import Path
import platform
import re
import shutil
import struct
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZIP_DEFLATED

PARENT = "af5df77ee9574fa08919dda228674cb39be9b319"
PATCHED_APU = "f2de3797b8b0e3daafb9d92338c54d2697177b81148d502b42997b83c5bdea49"


def inspect_pe(data, expected_source):
    assert data[:2] == b"MZ" and len(data) >= 0x10000
    [pe] = struct.unpack_from("<I", data, 0x3c)
    assert data[pe:pe+4] == b"PE\0\0"
    [machine] = struct.unpack_from("<H", data, pe + 4)
    [optional_magic] = struct.unpack_from("<H", data, pe + 24)
    assert (machine, optional_magic) == (0x8664, 0x20b), "expected Windows AMD64 PE32+"
    assert expected_source.encode("ascii") in data, "missing exact compiled-in source revision"
    assert b"LARP_XAPU_PITCH_PROBE" in data, "missing compiled-in diagnostic switch"


def readme(revision, exe_hash, size, run_url, version):
    source_link = f"https://github.com/cjt42554-crypto/larp/commit/{revision}"
    return f"""Larp XApu diagnostic build for issue #3794

This Windows x64 executable uses the exact Altroo diagnostic from v1.3.0 and adds
only the temporary XApu pitch and queue counters. Use it in a copy of your
working Windows v1.3.0 install. The usual endpoint, profile and settings can be
kept for this run. The ZIP contains the replacement executable and text files.

Source: {source_link}
Altroo parent: https://github.com/Altroo/larp/commit/{PARENT}
Native MSVC build and tests: {run_url}
CLI version: {version}
Executable size: {size} bytes
larp.exe SHA-256: {exe_hash}
XApu source SHA-256: {PATCHED_APU}

1. Extract this GitHub Actions artifact. In PowerShell, run Get-FileHash on the
   extracted larp.exe and compare the SHA-256 above or in SHA256SUMS.

       Get-FileHash -LiteralPath .\\larp.exe -Algorithm SHA256

2. Make a separate copy of your working v1.3.0 install. Copy the extracted
   larp.exe into the copy's bin folder in place of that copy's bin\\larp.exe.
   Keep the original installation and executable as your backup.

3. In a new PowerShell window, open the copied install folder and launch the
   same launcher from that window with the temporary probe enabled. If your
   usual Series S launcher is series-s.cmd, the commands are:

       Set-Location 'C:\\path\\to\\the-copy-of-your-LarpCity-install'
       $env:LARP_XAPU_PITCH_PROBE = '1'
       & .\\series-s.cmd

   If you use another launcher, invoke that same launcher here. Remove the
   session setting afterwards with Remove-Item Env:LARP_XAPU_PITCH_PROBE.

4. The copied install's logs\\play.log may contain XApu converter connected
   and XApu converter pitch probe. Each of process 2 and process 3 emits at
   most one connection and eight commands. Queued frames and returned frame
   counts are included because a new result_pitch can precede its audible PCM.
   The trace contains scalar counts and ratios. It has no recorded audio.

This build is an issue-specific fork artifact. The corresponding source and
build procedure are linked above. See LICENSE.txt for the project license.
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--source-commit", required=True)
    args = parser.parse_args()
    assert os.name == "nt" and platform.machine().upper() == "AMD64", "expected native Windows x64 runner"
    assert re.fullmatch(r"[a-f0-9]{40}", args.source_commit)
    binary = args.binary.resolve()
    data = binary.read_bytes()
    inspect_pe(data, args.source_commit)
    output = args.output.resolve()
    output.mkdir()
    with TemporaryDirectory(dir=output.parent) as temp:
        env = {k: v for k, v in os.environ.items() if k.upper() not in {"LARP_GAME_DIR", "LARP_XAPU_PITCH_PROBE"}}
        help_result = subprocess.run([binary, "--help"], cwd=temp, env=env, text=True, capture_output=True, timeout=30, check=True)
        version_result = subprocess.run([binary, "--version"], cwd=temp, env=env, text=True, capture_output=True, timeout=30, check=True)
    assert "Usage: larp" in help_result.stdout and "Commands:" in help_result.stdout
    version = version_result.stdout.strip()
    assert re.fullmatch(r"larp \d+\.\d+\.\d+(?:[-+][\w.\-]+)?", version), version
    digest = sha256(data).hexdigest()
    run_url = f"https://github.com/{os.environ['GITHUB_REPOSITORY']}/actions/runs/{os.environ['GITHUB_RUN_ID']}"
    shutil.copyfile(binary, output / "larp.exe")
    lic = subprocess.check_output(["git", "-C", args.source, "show", "HEAD:LICENSE"])
    assert b"GNU GENERAL PUBLIC LICENSE" in lic
    (output / "LICENSE.txt").write_bytes(lic)
    (output / "README.txt").write_text(readme(args.source_commit, digest, len(data), run_url, version), encoding="utf-8", newline="\n")
    files = ("larp.exe", "LICENSE.txt", "README.txt")
    expected = {name: (output / name).read_bytes() for name in files}
    manifest = "".join(f"{sha256(expected[name]).hexdigest()}  {name}\n" for name in files)
    (output / "SHA256SUMS").write_text(manifest, encoding="ascii", newline="\n")
    expected["SHA256SUMS"] = manifest.encode("ascii")
    with TemporaryDirectory(dir=output.parent) as temp:
        archive = Path(temp) / "validation.zip"
        with ZipFile(archive, "w", ZIP_DEFLATED) as testing:
            for name in expected:
                testing.write(output / name, arcname=name)
        with ZipFile(archive) as checked:
            assert checked.testzip() is None
            assert checked.namelist() == list(expected)
            assert all(checked.read(name) == payload for name, payload in expected.items())
    print(f"XAPU_REPORTER_CLI {version}; help and version exited successfully", flush=True)
    print(f"XAPU_REPORTER_RELEASE {args.source_commit} PE32+ AMD64 bytes={len(data)} SHA256={digest}", flush=True)


if __name__ == "__main__":
    main()
