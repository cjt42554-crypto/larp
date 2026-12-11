#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Summarize FP16 wave captures from a Larp text log. Each recording is a separate window."""

import argparse
import json
import re
from collections import defaultdict
from pathlib import Path

PROGRAMS = ('f8425d3c03df62a0', 'e4576c6eca0f8ce3', '0709e8356abd9082', 'b22a16a178976e1b')
HEADER = 'byte_offset,op,wave_width,active_lanes,predicate_hits,waves'
EVENT = re.compile(r'\bFP16 wave capture (complete|missing)\b')
ROW = re.compile(r'(0x[0-9a-fA-F]+),(fma|fmac|packed-low|packed-high),(\d+),(\d+),(\d+),(\d+)')
ANSI = re.compile(r'\x1b\[[0-9;]*m')


def fields(line):
    result = {}
    program = re.search(r'\bprogram=([0-9a-fA-F]{16})\b', line)
    if program:
        result['program'] = program[1].lower()
    for key in ('list', 'queue', 'submission', 'visits', 'hit_waves', 'active_lanes', 'hit_lanes'):
        value = re.search(r'\b' + key + r'=(\d+)\b', line)
        if value:
            result[key] = int(value[1])
    site_count = re.search(r'\bsites=(\d+)\b', line)
    if site_count:
        result['compiled_sites'] = int(site_count[1])
    groups = re.search(r'\bgroups=\[(\d+),\s*(\d+),\s*(\d+)\]', line)
    if groups:
        result['groups'] = [int(x) for x in groups.groups()]
    for key in ('status', 'reason', 'storage'):
        match = re.search(r'\b' + key + r'=(?:"([^"\r\n]*)"|([^\s]+))', line)
        if match:
            result[key] = match[1] if match[1] is not None else match[2]
    return result


def counts(values):
    visits, hit_waves, active, hits = values
    return {'wave_visits': visits, 'waves_with_hits': hit_waves, 'active_lane_visits': active,
            'lane_hits': hits, 'percent_waves_with_hits': 100 * hit_waves / visits if visits else None,
            'percent_active_lanes_with_hits': 100 * hits / active if active else None}


def finish(window, buckets, problem):
    if not {'program', 'list', 'queue', 'submission', 'groups', 'visits'}.issubset(window):
        problem = 'incomplete event header'
    if not problem and not buckets and window['visits'] != 0:
        problem = 'missing histogram rows'
    if not problem and sum(buckets.values()) != window['visits']:
        problem = 'row totals differ from the reported wave visits'
    if not problem and 'compiled_sites' in window:
        if len({key[:2] for key in buckets}) > window['compiled_sites']:
            problem = 'more distinct instruction sites than the shader declared'
    if problem:
        return dict(window, report='incomplete', reason=problem)
    by_site = defaultdict(lambda: [0, 0, 0, 0])
    for (offset, op, width, active, hits), waves in buckets.items():
        total = by_site[offset, op, width]
        total[0] += waves
        total[1] += waves if hits else 0
        total[2] += active * waves
        total[3] += hits * waves
    totals = [sum(values[i] for values in by_site.values()) for i in range(4)]
    for key, idx in [('hit_waves', 1), ('active_lanes', 2), ('hit_lanes', 3)]:
        if key in window and window[key] != totals[idx]:
            return dict(window, report='incomplete', reason=f'histogram differs from reported {key}')
    sites = [dict(byte_offset=hex(offset), op=op, host_wave_width=width, **counts(values))
             for (offset, op, width), values in sorted(by_site.items())]
    return dict(window, report='complete', **counts(totals), sites=sites)


def summarize(lines):
    windows = []
    current = None
    buckets = {}
    problem = None
    for line in lines:
        line = ANSI.sub('', line).strip()
        if current is not None:
            row = ROW.fullmatch(line)
            if row:
                offset, op, width, active, hits, waves = row.groups()
                width, active, hits, waves = map(int, (width, active, hits, waves))
                key = (int(offset, 16), op, width, active, hits)
                if width not in (4, 8, 16, 32, 64, 128) or not (0 <= hits <= active <= width and active > 0 and waves > 0):
                    problem = 'invalid histogram counts'
                elif key in buckets:
                    problem = 'duplicate histogram bucket'
                buckets[key] = waves
                continue
            if line.startswith('0x'):
                problem = 'malformed histogram row'
            windows.append(finish(current, buckets, problem))
            current = None
        event = EVENT.search(line)
        if not event:
            continue
        metadata = fields(line[event.end():])
        if event[1] == 'missing':
            windows.append(dict(metadata, report='missing'))
        else:
            current, buckets = metadata, {}
            problem = None if 'wave_histogram=' + HEADER in line else 'unknown histogram header'
    if current is not None:
        windows.append(finish(current, buckets, problem))
    if not windows:
        raise ValueError('no FP16 wave capture events in the supplied log')
    seen = {w.get('program') for w in windows}
    return {'windows': windows, 'production_programs_without_an_event': [p for p in PROGRAMS if p not in seen]}


def read_log(path):
    with path.open('rb') as src:
        bom = src.read(2)
    encoding = 'utf-16' if bom in (b'\xff\xfe', b'\xfe\xff') else 'utf-8-sig'
    with path.open(encoding=encoding, errors='replace') as src:
        return summarize(src)


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('log', type=Path)
    try:
        result = read_log(cli.parse_args().log)
    except (OSError, ValueError) as exc:
        cli.exit(2, f'FP16 report: {exc}\n')
    print(json.dumps(result, indent=2))
