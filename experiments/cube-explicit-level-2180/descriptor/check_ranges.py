#!/usr/bin/env python3
"""Audit pinned source and compare synthetic descriptor ranges without D3D12."""

import argparse
import csv
import os
import re
import subprocess
import sys
from itertools import product


MAIN = "6bf24d1fb2da9621ddd9af4710727e5f2d2781ae"
PR = "203963dfa70f12c572f8b3c379b07d60209b25fb"
ALL = (1 << 32) - 1
HOST = "crates/larp-gpu/src/descriptor/host.rs"
EVENTS = "crates/larp-gpu/src/texevents.rs"
LOWER = "crates/larp-shader/src/emit/lower.rs"


def need(condition, message):
    if not condition:
        raise AssertionError(message)


def read(repo, commit, path):
    return subprocess.check_output(
        ["git", "-C", repo, "show", f"{commit}:{path}"],
        env={**os.environ, "GIT_NO_LAZY_FETCH": "1"},
        text=True,
    )


def source_func(source, name):
    function = re.search(rf"(?ms)^(?:pub\([^\n]+\) )?fn {name}\(.*?^}}", source)
    need(function is not None, f"Missing function {name}")
    return function[0]


def confirm(source, *clauses):
    source = " ".join(source.split())
    for clause in clauses:
        need(" ".join(clause.split()) in source, "Source clause changed: " + clause)


def confirm_source(repo):
    main = read(repo, MAIN, HOST)
    proposal = read(repo, PR, HOST)
    events = read(repo, MAIN, EVENTS)
    lower = read(repo, MAIN, LOWER)
    confirm(source_func(main, "in_texture"),
            "first < of && (count == u32::MAX || (count > 0 && count <= of - first))",
            "2 | 4 => mip < mips,",
            "2 | 4 | 8 | 9 => within(words[at], words[at + 1], mips),")
    confirm(source_func(main, "make"),
            "!in_texture(texture, &view_words(d), 4, false) { return None; }",
            "!in_texture(texture, &view_words(d), 2, true) { return None; }")
    guard = "!fits(texture, Some(&mut desc.Format), false, &[]) || !in_texture(texture, &view_words(&desc), 4, false)"
    confirm(source_func(main, "make_event_found"), guard)
    confirm(source_func(main, "preview"), guard, "hosted.view_noted(words, ViewNote::NoView);")
    confirm(main, "if kept.is_none() && !self.sampler", "null_for(&view, self.cpu(index));")
    confirm(source_func(events, "find"),
            "if e.shape.held > 0 && !from_level(&mut words, e.shape.base, e.shape.held, e.shape.levels)")
    confirm(source_func(events, "from_level"),
            "let host_first = first.max(held).saturating_sub(base).min(levels - 1);",
            "first.saturating_add(count).saturating_sub(base).saturating_sub(host_first).clamp(1, levels - host_first)",
            "w[clamp_at] = (clamp - base as f32).max(0.0).to_bits();")
    confirm(events,
            "&& let Ok((found, words)) = find(r, view).texture && Arc::ptr_eq(&found, &hosted)",
            "hosted.first_view.set(words)",
            "&& let Ok((hosted, words)) = with_registry(|r| find(r, view)).texture",
            "crate::descriptor::host::preview(&hosted, &words, Maker::Slot);")
    confirm(lower, '62 => { let lod = if name == "image_sample_l" { let x = addr_packed(self, coord_base, coords)?;',
            'args.push(lod); Some(("sampleLevel.f32", 62))')
    confirm(source_func(proposal, "clamp_range"),
            "if *first >= of { *first = of - 1; *count = 1; return true; }",
            "(Count::All, u32::MAX) => false,",
            "(_, 0) => { *count = room; true }",
            "(_, n) if n > room => { *count = room; true }")
    confirm(source_func(proposal, "clamp_srv_desc"),
            "D3D12_SRV_DIMENSION_TEXTURECUBE => { let v = &mut desc.Anonymous.TextureCube;",
            "clamp_range(&mut v.MostDetailedMip, &mut v.MipLevels, mips, Count::All);")
    confirm(source_func(proposal, "clamp_mip"),
            "if *mip < mips { return false; } *mip = mips - 1; true")
    confirm(source_func(proposal, "clamp_uav_desc"),
            "D3D12_UAV_DIMENSION_TEXTURE2D => { changed |= clamp_mip(&mut desc.Anonymous.Texture2D.MipSlice, mips); }")


def main_srv(levels, view):
    first, count, _ = view
    if first < levels and (count == ALL or 0 < count <= levels - first):
        return view
    return None


def proposed_srv(levels, view):
    first, count, clamp = view
    if first >= levels:
        return levels - 1, 1, clamp
    if count == ALL:
        return view
    room = levels - first
    return first, min(count, room) if count else room, clamp


def resident_view(base, held, levels, view):
    if held == 0:
        return view
    first, count, clamp = view
    host_first = min(max(max(first, held) - base, 0), levels - 1)
    if count == ALL:
        host_count = ALL
    else:
        host_end = max(min(first + count, ALL) - base, 0)
        host_count = min(max(host_end - host_first, 1), levels - host_first)
    return host_first, host_count, max(clamp - base, 0)


def show(value):
    if value is None:
        return "null"
    if isinstance(value, tuple):
        return ",".join("all" if part == ALL else str(part) for part in value)
    return str(value)


def audit():
    rows = []
    srv_cases = (
        ("valid-two-mip-view", 4, (1, 2, 0), (1, 2, 0), (1, 2, 0)),
        ("valid-min-lod", 4, (0, 4, 1.5), (0, 4, 1.5), (0, 4, 1.5)),
        ("valid-all-sentinel", 4, (2, ALL, 0), (2, ALL, 0), (2, ALL, 0)),
        ("partial-overlap", 4, (2, 4, 0), None, (2, 2, 0)),
        ("one-mip-four-requested", 1, (0, 4, 0), None, (0, 1, 0)),
        ("first-past-end", 4, (4, 1, 0), None, (3, 1, 0)),
        ("empty-count", 4, (1, 0, 0), None, (1, 3, 0)),
    )
    for name, levels, request, expected_main, expected_proposal in srv_cases:
        before = main_srv(levels, request)
        after = proposed_srv(levels, request)
        need((before, after) == (expected_main, expected_proposal), name)
        main_decision = "accept" if before is not None else "reject"
        port_decision = "accept" if after is not None else "reject"
        rows.append(("cube-srv", name, levels, show(request), show(before), show(after),
                     main_decision, port_decision, "-"))

    for levels, mip, expected_main, expected_proposal in ((4, 2, 2, 2), (4, 3, 3, 3), (4, 4, None, 3), (1, 7, None, 0)):
        before = mip if mip < levels else None
        after = min(mip, levels - 1)
        need((before, after) == (expected_main, expected_proposal), (levels, mip))
        rows.append(("2d-uav", f"mip-{mip}", levels, mip, show(before), show(after), "-", "-", "-"))

    placed_cases = (
        ("one-mip-no-remap", 0, 0, 1, (0, 4, 0), (0, 4, 0), None),
        ("valid-shifted", 1, 1, 3, (1, 2, 0), (0, 2, 0), (0, 2, 0)),
        ("partial-resident", 2, 2, 2, (2, 4, 0), (0, 2, 0), (0, 2, 0)),
        ("past-resident", 2, 2, 2, (5, 1, 0), (1, 1, 0), (1, 1, 0)),
        ("shifted-min-lod", 1, 1, 3, (0, ALL, 2), (0, ALL, 1), (0, ALL, 1)),
    )
    for name, base, held, levels, request, effective, expected_main in placed_cases:
        words = resident_view(base, held, levels, request)
        before = main_srv(levels, words)
        need(words == effective and before == expected_main, name)
        after = proposed_srv(levels, words)
        main_decision = "accept" if before is not None else "reject"
        port_decision = "accept" if after is not None else "reject"
        rows.append(("placed-cube-srv", name, levels, show(words), show(before), show(after),
                     main_decision, port_decision, main_decision))

    need(main_srv(4, (1, 2, 0))[0] + 1 == 2, "View-relative point LOD 1 selects resource mip 2")
    need(main_srv(4, (1, 2, 0))[0] + 0 == 1, "Forced LOD 0 selects resource mip 1")
    valid_controls = 0
    for levels, first, count, clamp in product(range(1, 17), range(18), (*range(18), ALL), (0, 1.5)):
        request = (first, count, clamp)
        if main_srv(levels, request) is not None:
            need(proposed_srv(levels, request) == request, ("valid view", levels, request))
            valid_controls += 1
    return rows, valid_controls


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repository", help="Local Git checkout containing both pinned commits")
    args = parser.parse_args()
    confirm_source(args.repository)
    rows, valid = audit()
    writer = csv.writer(sys.stdout, delimiter="\t", lineterminator="\n")
    writer.writerow((
        "kind", "case", "levels", "effective_request", "main", "pr_rules",
        "main_range_check", "port_range_check", "unchanged_preview_range_check",
    ))
    writer.writerows(rows)
    print(f"Verified source anchors, {len(rows)} named examples and {valid} accepted-range controls.", file=sys.stderr)


if __name__ == "__main__":
    main()
