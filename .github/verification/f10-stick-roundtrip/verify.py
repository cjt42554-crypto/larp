"""Seed the production test and verify its actual F10 files and diagnostic archive."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
from zipfile import ZipFile

TEST = "settings::share::tests::an_f10_backup_keeps_the_active_stick_keys"
START = "    #[test]\n    fn an_f10_backup_keeps_the_active_stick_keys()"
AFTER = "    #[test]\n    fn a_key_written_twice_counts_once_and_the_last_line_wins()"
KEYS = (
    "move_up", "move_down", "move_left", "move_right",
    "right_stick_up", "right_stick_down", "right_stick_left", "right_stick_right",
)
LEGACY = {key.replace("_", "") for key in KEYS}
BEFORE = ("Up, Mouse4", "none", "A, Left", "Right, D", "F8, Mouse5", "none", "J, U", "L, O")
STOCK = ("W", "S", "A, Left", "Right, D", "I", "K", "J, U", "L, O")
CONTENTS = (
    "controls.ini",
    "logs/f10-controls-before.txt",
    "logs/f10-export.txt",
    "logs/f10-movement.txt",
)


def seed(source, package, vk_source, role):
    hle = source / "crates/larp-hle/src"
    settings_path = hle / "settings/share.rs"
    settings = settings_path.read_text(encoding="utf-8")
    regression = Path(__file__).with_name("stick-test.rs").read_text(encoding="utf-8")
    if role == "candidate":
        assert settings[settings.index(START):settings.index(AFTER)] == regression + "\n"
    else:
        assert START not in settings and settings.count(AFTER) == 1
        settings_path.write_text(
            settings.replace(AFTER, regression + "\n" + AFTER), encoding="utf-8", newline="\n"
        )
    raw = re.search(r'const INPUT: &str = ("(?:[^"\\]|\\[\s\S])*");', regression)[1]
    data = json.loads(re.sub(r"\\\n[ \t]+", "", raw)).encode()
    (package / "controls.ini").write_bytes(data)
    (package / "logs/f10-controls-before.txt").write_bytes(data)
    print(f"F10_TEST_SHA256 {sha256(regression.encode()).hexdigest()}")

    mouse = (hle / "modules/gameinput/mouse.rs").read_text(encoding="utf-8")
    names = mouse[mouse.index("fn parse_vk("):mouse.index("fn normalize_rebind_vk(")]
    vk_source.write_text(names + """
fn main() {
    for value in u8::MIN..=u8::MAX {
        let text = vk_name(value);
        assert_eq!(parse_vk(&text), Some(value), "{value:02x} {text}");
    }
    println!("F10_VK_ROUNDTRIP 256/256");
}
""", encoding="utf-8")


def binding_entries(path):
    entries = {}
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        line = re.split(r"[;#]", raw, maxsplit=1)[0].strip()
        if "=" in line:
            key, value = line.split("=", 1)
            entries[key.strip()] = value.strip()
    assert not LEGACY.intersection(entries), entries
    assert entries["profile"] == "custom", entries
    return tuple(entries[key] for key in KEYS)


def case_result(package, test_log, role, status, revision, vk_log, reload_log=None):
    if role == "candidate":
        reload = reload_log.read_text(encoding="utf-8-sig")
        assert TEST in reload and "running 1 test" in reload
        assert "test result: ok. 1 passed;" in reload
        assert "import: controls saved" not in reload
        print("F10_RELOAD_MATCHED 8/8")
    else:
        assert reload_log is None
    log = test_log.read_text(encoding="utf-8-sig")
    assert "running 1 test" in log and TEST in log
    assert "51 applied, 0 skipped, 0 ignored" in log, log
    if role == "candidate":
        assert status == 0, status
        assert "test result: ok. 1 passed;" in log
        state = "passed"
    else:
        assert status == 101, status
        assert "test result: FAILED. 0 passed; 1 failed;" in log
        assert "restoring the backup changed the active stick bindings" in log
        assert "left: [[87], [83], [65, 37], [39, 68], [73], [75], [74, 85], [76, 79]]" in log
        assert "right: [[38, 5], [], [65, 37], [39, 68], [119, 6], [], [74, 85], [76, 79]]" in log
        state = "observed the expected incorrect restore"
    assert vk_log.read_text(encoding="utf-8-sig").strip() == "F10_VK_ROUNDTRIP 256/256"

    backup = package / "larp-settings-export.ini"
    intended = BEFORE if role == "candidate" else STOCK
    exported = binding_entries(backup)
    restored = binding_entries(package / "controls.ini")
    assert intended == exported == restored, (exported, restored)
    (package / "logs/f10-export.txt").write_bytes(backup.read_bytes())
    lines = [
        "Synthetic F10 settings round trip. No title was launched.",
        f"source={revision}",
        f"role={role}",
        "cache=fresh empty fixture",
        "input=LARP_CONTROLS=mnk with a synthetic Custom profile",
        f"test={TEST}",
        f"test_result={state}",
        "fresh_process_reload=8/8" if role == "candidate" else "fresh_process_reload=not run after the expected failure",
        "virtual_key_name_roundtrip=256/256",
        "setting\teffective_before\tactual_export\tactual_saved_controls",
    ]
    lines.extend("\t".join(fields) for fields in zip(KEYS, BEFORE, exported, restored, strict=True))
    note = "\n".join(lines) + "\n"
    (package / "logs/f10-movement.txt").write_bytes(note.encode())
    print(note, end="")


def check_archive(package):
    [archive] = package.glob("logs/larp-logs-*.zip")
    with ZipFile(archive) as zipped:
        assert sorted(zipped.namelist()) == sorted(CONTENTS), zipped.namelist()
        assert zipped.testzip() is None
        for name in CONTENTS:
            data = (package / name).read_bytes()
            assert zipped.read(name) == data, name
            print(f"F10_ZIP_MEMBER {name} {len(data)} {sha256(data).hexdigest()}")
    print(f"F10_ZIP_SHA256 {sha256(archive.read_bytes()).hexdigest()}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    operations = parser.add_subparsers(dest="operation", required=True)
    prepare = operations.add_parser("seed")
    prepare.add_argument("source", type=Path)
    prepare.add_argument("package", type=Path)
    prepare.add_argument("vk_source", type=Path)
    prepare.add_argument("role", choices=("baseline", "candidate"))
    cases = operations.add_parser("case")
    cases.add_argument("package", type=Path)
    cases.add_argument("test_log", type=Path)
    cases.add_argument("role", choices=("baseline", "candidate"))
    cases.add_argument("status", type=int)
    cases.add_argument("revision")
    cases.add_argument("vk_log", type=Path)
    cases.add_argument("--reload-log", type=Path)
    bundle = operations.add_parser("archive")
    bundle.add_argument("package", type=Path)
    args = vars(parser.parse_args())
    operation = args.pop("operation")
    {"seed": seed, "case": case_result, "archive": check_archive}[operation](**args)
