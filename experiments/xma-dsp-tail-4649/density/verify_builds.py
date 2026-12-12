"""Read-only source, build-artifact, and hot-symbol evidence for the density experiment."""

import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess

HEAD = "f21a0d60205695cc03ee99715e7e8bba13082cec"
PROFILE_SOURCE = "6bf24d1fb2da9621ddd9af4710727e5f2d2781ae"
ARMS = ("paired-split", "single-split", "single-wrapped")
MODULES = ("dsp.rs", "dsp/convolution.rs", "dsp/fft.rs")
CONVOLUTION = MODULES[1]
XMA = b"    #[test]\n    fn convolution_long_ir_avx2_matches_scalar_on_xma_fixture()"
GLUE = b"\nmod probe;\npub(crate) use probe::{bench, check, simd_present};\n"
HOT_SYMBOLS = (
    "XDspSubmitCommand", "fft1024_avx2_fma::<false, true>", "fft1024_avx2_fma::<true, false>",
    "c2r_pack_avx2_fma", "r2c_unpack_avx2_fma", "output_gain_ramp_avx2_fma",
    "convolve_partitions_avx2_fma",
)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def hash_bytes(data):
    return hashlib.sha256(data).hexdigest()


def file_hash(path):
    result = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            result.update(chunk)
    return result.hexdigest()


def git_file(repo, commit, name):
    env = {**os.environ, "GIT_NO_LAZY_FETCH": "1"}
    return subprocess.check_output(["git", "-C", str(repo), "show", f"{commit}:{name}"], env=env)


def exact_hunk(base, patch):
    start, count, new_count = map(
        int, re.match(rb"@@ -(\d+),(\d+) \+\d+,(\d+) @@", patch.splitlines()[2]).groups(),
    )
    old, new = [], []
    for line in patch.splitlines(keepends=True)[3:]:
        if line == b"\n":  # Normalized empty context line.
            old.append(line)
            new.append(line)
        else:
            tag, content = line[0:1], line[1:]
            require(tag in (b" ", b"+", b"-"), "expected exactly one diff hunk")
            if tag != b"+":
                old.append(content)
            if tag != b"-":
                new.append(content)
    source = base.splitlines(keepends=True)
    require(len(old) == count and len(new) == new_count, "patch hunk count differs")
    require(source[start - 1:start - 1 + count] == old, "patch context differs")
    return b"".join(source[:start - 1] + new + source[start - 1 + count:])


def source_evidence(root, tested, harness, repo):
    base = {name: git_file(repo, HEAD, f"crates/larp-hle/src/modules/{name}") for name in MODULES}
    cargo = git_file(repo, PROFILE_SOURCE, "Cargo.toml").decode()
    release = cargo.split("[profile.release]", 1)[1].split("[profile.", 1)[0]
    profile = "\n".join(line for line in release.splitlines() if line and not line.startswith("#"))
    require(profile == 'debug = "line-tables-only"\nlto = "thin"', "unexpected profile")
    input_files = {name: (harness / name).read_bytes() for name in ("main.rs", "prime.rs", "probe.rs", "run.py")}
    parity = (tested / "dense-parity.rs").read_bytes()
    prepared = root / "project"
    source_projects = {}
    require((prepared / "frozen-run.py").read_bytes() == input_files["run.py"], "collector differs")
    for arm in ARMS:
        project = prepared / arm
        actual = json.loads((project / "source.json").read_text())
        expected = base.copy()
        patch = None
        if arm != ARMS[0]:
            patch = (tested / f"{arm}.patch").read_bytes()
            expected[CONVOLUTION] = exact_hunk(base[CONVOLUTION], patch)
            # The tested patches replace the dense tail and preserve its enclosing function.
            marker = b"        // Dense path:"
            tail = b"\n    }\n}\n\n#[cfg(test)]\nfn convolve_partitions("
            require(base[CONVOLUTION].split(marker)[0] == expected[CONVOLUTION].split(marker)[0]
                    and base[CONVOLUTION].split(tail)[1] == expected[CONVOLUTION].split(tail)[1],
                    f"{arm} has a change outside the dense path")
        known = {
            "base": HEAD, "profile_source": PROFILE_SOURCE, "arm": arm,
            "patch_sha256": hash_bytes(patch) if patch else None,
            "source_sha256": {name: hash_bytes(data) for name, data in expected.items()},
            "harness_sha256": {name: hash_bytes(data) for name, data in input_files.items()},
            "parity_test_sha256": hash_bytes(parity),
        }
        require(actual == known, f"{arm} source receipt differs from the pinned reconstruction")
        expected["dsp.rs"] += GLUE
        conv = expected[CONVOLUTION]
        require(conv.count(XMA) == 1, "unexpected XMA fixture count")
        expected[CONVOLUTION] = (
            conv.replace(XMA, b"    #[cfg(any())]\n" + XMA) + input_files["prime.rs"] + parity
        )
        expected["dsp/probe.rs"] = input_files["probe.rs"]
        for name, data in expected.items():
            require((project / "src/modules" / name).read_bytes() == data, f"{arm} {name} differs")
        require((project / "src/main.rs").read_bytes() == input_files["main.rs"], f"{arm} main.rs differs")
        manifest = (project / "Cargo.toml").read_text()
        require(manifest.split("[profile.release]\n", 1)[1].strip() == profile, "release profile differs")
        source_projects[arm] = known
    return profile, source_projects


def symbol_layout(path, platform, arm):
    nm = subprocess.check_output(["nm", "-n", "-S", "-C", str(path)], text=True)
    headers = subprocess.check_output(["objdump", "-h", str(path)], text=True)
    section = re.search(r"^\s*\d+\s+\.text\s+([\da-f]+)\s+([\da-f]+)\s+[\da-f]+\s+([\da-f]+)",
                        headers, re.MULTILINE)
    text_size, text_address, file_offset = (int(value, 16) for value in section.groups())
    unwind_sizes = {}
    if platform == "wine":
        tables = subprocess.check_output(["objdump", "-p", str(path)], text=True)
        spans = re.findall(r"^\s+[\da-f]+:\s+([\da-f]+)\s+([\da-f]+)\s+[\da-f]+\s*$",
                           tables, re.MULTILINE)
        unwind_sizes = {int(begin, 16): int(end, 16) - int(begin, 16) for begin, end in spans}
    symbols = [
        (int(address, 16), int(size, 16) if size else None, name.strip())
        for address, size, name in re.findall(
            r"^([\da-f]+)(?:\s+([\da-f]+))?\s+[Tt]\s+(.+)$", nm, re.MULTILINE,
        )
    ]
    text_starts = sorted({addr for addr, _, _ in symbols if text_address <= addr < text_address + text_size})
    for label in HOT_SYMBOLS:
        address, size, _ = next(symbol for symbol in symbols if symbol[2].endswith("::" + label))
        basis = "ELF symbol size"
        if size is None:
            size = unwind_sizes.get(address)
            basis = "PE unwind range"
            if size is None:
                size = next(start for start in text_starts if start > address) - address
                basis = "PE distance to next text symbol"
        require(text_address <= address < address + size <= text_address + text_size,
                f"bad text span for {label}")
        with path.open("rb") as file:
            file.seek(file_offset + address - text_address)
            machine_code = file.read(size)
        require(len(machine_code) == size, f"short text span for {label}")
        yield platform, arm, label, f"0x{address:x}", address % 64, size, basis, hash_bytes(machine_code)


def artifact_evidence(root, log):
    recorded = {}
    for line in log.read_text().splitlines():
        digest, path = line.split(maxsplit=1)
        path = Path(path)
        require(path.parent.parent == root, "unexpected path in build SHA receipt")
        recorded[path.parent.name, path.name] = digest
    require(len(recorded) == 12, "expected twelve distinct original build receipts")
    identities = {}
    layout = []
    for platform, suffix in (("linux", ""), ("wine", ".exe")):
        identities[platform] = {}
        for arm in ARMS:
            identities[platform][arm] = {}
            for kind in ("bin", "tests"):
                artifact = root / platform / f"{arm}-{kind}{suffix}"
                actual = file_hash(artifact)
                require(actual == recorded[platform, artifact.name], f"{artifact.name} hash differs")
                events = (root / platform / f"{arm}-{kind}.jsonl").read_text().splitlines()
                events = [json.loads(row) for row in events]
                result, = (item for item in events if item["reason"] == "build-finished")
                require(result["success"], "failed build record")
                event, = (item for item in events if item["reason"] == "compiler-artifact"
                          and item["executable"] is not None)
                executable = Path(event["executable"])
                require(executable.is_relative_to(root / platform), "unexpected Cargo artifact path")
                require(Path(event["target"]["src_path"]) == root / "project" / arm / "src/main.rs",
                        "wrong crate source in Cargo record")
                require(event["profile"] == {
                    "opt_level": "3", "debuginfo": "line-tables-only", "debug_assertions": False,
                    "overflow_checks": False, "test": kind == "tests",
                }, "unexpected artifact profile")
                require(file_hash(executable) == actual, "Cargo and launched artifacts differ")
                require((executable.suffix == ".exe") == (platform == "wine"),
                        "wrong executable target in Cargo record")
                if platform == "wine":
                    require("x86_64-pc-windows-gnu" in executable.parts, "wrong Windows target triple")
                with artifact.open("rb") as file:
                    magic = file.read(4)
                require(magic[:2] == b"MZ" if platform == "wine" else magic == b"\x7fELF",
                        "wrong executable format")
                identities[platform][arm][kind] = actual
                if kind == "bin":
                    layout.extend(symbol_layout(artifact, platform, arm))
    return identities, layout


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runs", type=Path, help="experiment root with project, linux and wine directories")
    parser.add_argument("tested", type=Path, help="kit containing the normalized tested patches")
    parser.add_argument("harness", type=Path, help="the frozen original DSP harness")
    parser.add_argument("repo", type=Path)
    parser.add_argument("build_log", type=Path, help="original SHA-256 stdout from building both targets")
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    root = args.runs.resolve()
    profile, sources = source_evidence(root, args.tested, args.harness, args.repo)
    binaries, layout = artifact_evidence(root, args.build_log)
    args.out.mkdir(parents=True, exist_ok=True)
    receipt = {"source_projects": sources, "binary_sha256": binaries, "release_profile": profile}
    (args.out / "builds.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    with (args.out / "kernel-layout.tsv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
        writer.writerow(("platform", "arm", "symbol", "elf_or_pe_vma", "address_mod_64",
                         "span_bytes", "size_basis", "text_sha256"))
        writer.writerows(layout)
    print("Verified twelve release/test files against Cargo artifacts and the original SHA-256 receipt.")
    print("Reconstructed all three source arms and recorded 42 hot-symbol ranges.")


if __name__ == "__main__":
    main()
