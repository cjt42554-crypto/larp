"""Compare the pinned public Rust sources used in the routing audit."""

from pathlib import Path
import sys
from subprocess import check_output

BASELINE = "e59310e272f0701ca7c26a5eef8dfa144844bf9e"
MAIN = "044035b93681abdf5b73c64a659f66aace24fdc3"
REPO = Path(sys.argv[1]).resolve()
GAMEINPUT = "crates/larp-hle/src/modules/gameinput"
HAPTICS = f"{GAMEINPUT}/haptics.rs"
RUN = "apps/larp/src/run.rs"


def sources(path):
    return tuple(
        check_output(
            ("git", "--no-replace-objects", "-C", REPO, "show", f"{commit}:{path}")
        )
        for commit in (BASELINE, MAIN)
    )


def split_at(source, marker):
    if source.count(marker) != 1:
        raise ValueError(f"Expected exactly one source marker {marker!r}")
    return source.split(marker, 1)


def region(source, start, end):
    return split_at(split_at(source, start)[1], end)[0]


def equal(label, baseline, main):
    if baseline != main:
        raise SystemExit(f"Source drift in {label}")
    print(f"equal\t{len(main)} bytes\t{label}")


def changed(label, baseline, main):
    if baseline == main:
        raise SystemExit(f"Expected a recorded difference in {label}")
    print(f"changed\t{len(baseline)} to {len(main)} bytes\t{label}")


def main():
    print(f"baseline\t{BASELINE}")
    print(f"main\t{MAIN}")
    for path in (
        f"{GAMEINPUT}.rs",
        f"{GAMEINPUT}/playstation.rs",
        f"{GAMEINPUT}/ps5_trigger.rs",
        f"{GAMEINPUT}/sdl.rs",
        "crates/larp-loader/src/ps5_rumble.rs",
        "crates/larp-loader/src/vehicle_notch.rs",
    ):
        equal(path, *sources(path))

    haptics = sources(HAPTICS)
    ring_start = b"impl Ring {\n"
    ring_end = b"    /// Drops the oldest frames beyond"
    tests_start = b"#[cfg(test)]\nmod tests {\n"
    equal("haptics before ring implementation", *(split_at(s, ring_start)[0] for s in haptics))
    equal(
        "haptics after ring push/pop through the test boundary",
        *(region(s, ring_end, tests_start) for s in haptics),
    )
    changed("ring push/pop slice", *(region(s, ring_start, ring_end) for s in haptics))
    changed("haptics test module", *(split_at(s, tests_start)[1] for s in haptics))

    for path, label, start, end in (
        (RUN, "controller hook call context",
         b"            if let Some(b) = build {", b"    if build.is_some_and"),
        (RUN, "menu trigger and haptics values",
         b'        ("ds_triggers",', b'        ("mfg_unlocker",'),
        (RUN, "menu environment precedence",
         b"    for (key, var, to) in vars", b"    let budget"),
        ("crates/larp-hle/src/settings/extra.rs", "nonblank environment guard",
         b"pub fn env_chooses(", b"/// The variables"),
    ):
        equal(label, *(region(s, start, end) for s in sources(path)))


if __name__ == "__main__":
    main()
