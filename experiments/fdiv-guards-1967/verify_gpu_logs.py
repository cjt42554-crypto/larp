#!/usr/bin/env python3
"""Verify the six pass2 logs and write a sanitized TSV to standard output."""

import argparse
import csv
from pathlib import Path
import re
import sys


TEST = 'emit::buffer_tests::gpu::fdiv_gpu::fdiv_legacy_guard_readback_pass2'
WORD = r'[0-9a-f]{8}'
WORDS = rf'\[({WORD}(?:, {WORD}){{3}})\]'
CASE = re.compile(
    rf'FDIV_CASE name=([a-z0-9-]+) x=({WORD}) y=({WORD}) marker=({WORD}) '
    rf'base={WORDS} candidate={WORDS}'
)
VARIANTS = ('base', 'candidate')
FIELDS = ('quotient', 'legacy', 'plain')


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def fixture_cases():
    text = Path(__file__).with_name('fdiv_cases.rs').read_text(encoding='utf-8')
    fixtures = re.findall(r'Fixture\s*\{\s*name: "([a-z0-9-]+)".*?cases: &\[(.*?)\],\s*\}', text, re.S)
    case = re.compile(r'\((0x[\dA-Fa-f_]+|\d+|u32::MAX),\s*(0x[\dA-Fa-f_]+|\d+|u32::MAX),\s*(None|PlainNaN|PlainNegativeZero)\)')

    def word(token):
        return 0xffffffff if token == 'u32::MAX' else int(token, 0)

    cases = []
    require(len(fixtures) == 10, 'fixture source must describe 10 shaders')
    for name, body in fixtures:
        require(not re.sub(r'[\s,]', '', case.sub('', body)), f'unparsed inputs for {name}')
        cases.extend((name, word(x), word(y), control) for x, y, control in case.findall(body))
    require(len(cases) == 45, 'fixture source must contain 45 inputs')
    require(len({case[:3] for case in cases}) == 45, 'duplicate case identity')
    marker = re.search(r'const MARKER_XOR: u32 = (0x[\dA-Fa-f_]+);', text)
    require(marker, 'marker constant missing from fixture source')
    return cases, int(marker[1], 0)


def one(lines, prefix):
    matches = [line.removeprefix(prefix) for line in lines if line.startswith(prefix)]
    require(len(matches) == 1, f'expected exactly one {prefix.strip()} record')
    return matches[0]


def summary(lines, prefix):
    entries = [field.split('=', 1) for field in one(lines, prefix).split()]
    require(len({key for key, _ in entries}) == len(entries), f'duplicate fields in {prefix.strip()}')
    return dict(entries)


def tagged_lines(lines, prefix):
    return [line[line.index(prefix):] for line in lines if prefix in line]


def is_nan(word):
    return (word & 0x7f80_0000) == 0x7f80_0000 and bool(word & 0x007f_ffff)


def hex_word(value):
    return f'{value:08x}'


def verify(path, cases, marker_xor):
    label = re.fullmatch(r'(radeon|nvidia)-fdiv-readback-pass2-([1-3])\.log', path.name)
    require(label, 'unexpected log filename')
    gpu, run = label.groups()
    lines = path.read_text(encoding='utf-8').splitlines()
    require(lines.count('running 1 test') == 1, 'expected one libtest invocation')
    one(lines, f'test {TEST} ...')
    device = one(lines, 'info:  Found device: ')
    require(('RADV' if gpu == 'radeon' else 'NVIDIA') in device, 'GPU label disagrees with selected device')
    status = one(lines, 'test result: ')
    ab_summary = summary(lines, 'FDIV_AB_SUMMARY ')
    seed = int(ab_summary['run_marker'], 16)
    require(re.fullmatch(WORD, ab_summary['run_marker']), 'invalid run marker')
    rows = tagged_lines(lines, 'FDIV_CASE ')
    require(len(rows) == len(cases), f'found {len(rows)} readback cases instead of {len(cases)}')
    guard_errors = [0, 0]
    plain_errors = [0, 0]
    guard_checks = 0
    guest_events, plain_events, payload_events, ab_events = [], [], [], []
    exported = []
    raw_ab_differences = 0
    nan_encodings = 0

    for sample, (line, (expected_name, expected_x, expected_y, control)) in enumerate(zip(rows, cases), 1):
        row = CASE.fullmatch(line)
        require(row, f'malformed readback at sample {sample}')
        name, x, y, expected, a, b = row.groups()
        require((name, int(x, 16), int(y, 16)) == (expected_name, expected_x, expected_y), f'wrong input at sample {sample}')
        marker = (seed & 0xffff_0000) | sample
        data = tuple(tuple(int(word, 16) for word in raw.split(', ')) for raw in (a, b))
        require(int(expected, 16) == marker and all(words[3] == marker for words in data), f'marker mismatch at sample {sample}')
        outcome = ['-', '-']
        if control != 'None':
            guard_checks += 1
            for i, variant in enumerate(VARIANTS):
                _, legacy, plain, _ = data[i]
                outcome[i] = 'ok' if legacy == 0 else 'FAIL'
                if legacy != 0:
                    guard_errors[i] += 1
                    guest_events.append(
                        f'FDIV_GUEST_GUARD_ERROR name={name} variant={variant} x={x} y={y} expected=00000000 actual={legacy:08x}'
                    )
                if (control == 'PlainNaN' and not is_nan(plain)) or (control == 'PlainNegativeZero' and plain != 0x8000_0000):
                    plain_errors[i] += 1
                    plain_expected = 'NaN' if control == 'PlainNaN' else '80000000'
                    plain_events.append(
                        f'FDIV_PLAIN_CONTROL_ERROR name={name} variant={variant} x={x} y={y} expected={plain_expected} actual={plain:08x}'
                    )

        for field, left, right in zip(FIELDS, data[0][:3], data[1][:3]):
            if left == right:
                continue
            raw_ab_differences += 1
            both_nan = is_nan(left) and is_nan(right)
            detail = f'name={name} x={x} y={y} field={field} base={left:08x} candidate={right:08x}'
            if both_nan and (left ^ right) & 0x8040_0000 == 0:
                payload_events.append(f'FDIV_NAN_PAYLOAD {detail}')
            else:
                nan_encodings += int(both_nan)
                ab_events.append(f'FDIV_AB_ERROR {detail} nan_encoding={str(both_nan).lower()}')
        exported.append([gpu, run, sample, name, x, y, hex_word(marker ^ marker_xor), expected,
                         *map(hex_word, data[0]), *map(hex_word, data[1]), control, *outcome])

    for prefix, expected in [
        ('FDIV_GUEST_GUARD_ERROR ', guest_events), ('FDIV_PLAIN_CONTROL_ERROR ', plain_events),
        ('FDIV_NAN_PAYLOAD ', payload_events), ('FDIV_AB_ERROR ', ab_events),
        ('FDIV_MARKER_ERROR ', []), ('FDIV_READ_ERROR ', []),
    ]:
        require(tagged_lines(lines, prefix) == expected, f'{prefix.strip()} records disagree with raw words')
    for i, variant in enumerate(VARIANTS):
        fields = dict(readbacks=45, guard_checks=guard_checks, guest_errors=guard_errors[i] + plain_errors[i],
                      guard_errors=guard_errors[i], plain_errors=plain_errors[i], marker_errors=0, failed_runs=0)
        require(summary(lines, f'FDIV_GUEST_SUMMARY variant={variant} ') == {k: str(v) for k, v in fields.items()},
                f'{variant} guest summary disagrees with raw words')
    expected_ab = dict(fixtures=10, expected_cases=45, compared_cases=45, differences=len(ab_events),
                       nan_payload_differences=len(payload_events), nan_encoding_differences=nan_encodings,
                       run_marker=hex_word(seed))
    require(ab_summary == {k: str(v) for k, v in expected_ab.items()}, 'A/B summary disagrees with raw words')
    failed = bool(sum(guard_errors) + sum(plain_errors) + len(ab_events))
    expected_status = 'FAILED. 0 passed; 1 failed;' if failed else 'ok. 1 passed; 0 failed;'
    require(status.startswith(expected_status), 'libtest status disagrees with computed errors')
    require(tagged_lines(lines, 'FDIV_READBACK_OK ') == ([] if failed else ['FDIV_READBACK_OK fixtures=10 dispatches=90 cases=45']),
            'completion marker disagrees with computed errors')

    return (seed, failed, exported,
            [gpu, run, device, hex_word(seed), 45, 90, guard_checks, *guard_errors, *plain_errors, 0,
             raw_ab_differences, len(ab_events), len(payload_events), nan_encodings, 'FAIL' if failed else 'PASS'])


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--table', choices=('runs', 'cases'), default='runs')
    cli.add_argument('logs', nargs=6, type=Path)
    args = cli.parse_args()
    try:
        cases, marker_xor = fixture_cases()
        expected_names = {f'{gpu}-fdiv-readback-pass2-{n}.log' for gpu in ('radeon', 'nvidia') for n in (1, 2, 3)}
        require({p.name for p in args.logs} == expected_names, 'expected three independently named logs for each of radeon and nvidia')
        evidence = []
        for path in sorted(args.logs, key=lambda p: (not p.name.startswith('radeon'), p.name)):
            try:
                evidence.append(verify(path, cases, marker_xor))
            except (ValueError, OSError, KeyError) as exc:
                raise ValueError(f'{path.name}: {exc}') from exc
        require(len({seed >> 16 for seed, *_ in evidence}) == 6, 'marker prefixes must be distinct for all six runs')
    except (ValueError, OSError, KeyError) as exc:
        print(f'invalid readback evidence: {exc}', file=sys.stderr)
        return 2

    tsv = csv.writer(sys.stdout, delimiter='\t', lineterminator='\n')
    if args.table == 'runs':
        tsv.writerow(['gpu', 'run', 'device', 'run_marker', 'compared_cases', 'verified_markers', 'guard_controls_per_variant',
                      'base_guard_errors', 'candidate_guard_errors', 'base_plain_errors', 'candidate_plain_errors',
                      'marker_errors', 'raw_ab_word_differences', 'ab_errors', 'nan_payload_differences', 'nan_encoding_differences', 'result'])
        tsv.writerows(run for _, _, _, run in evidence)
    else:
        tsv.writerow(['gpu', 'run', 'case', 'fixture', 'x', 'y', 'input_marker', 'expected_marker', 'base_quotient',
                      'base_legacy', 'base_plain', 'base_marker', 'candidate_quotient', 'candidate_legacy',
                      'candidate_plain', 'candidate_marker', 'control', 'base_guard', 'candidate_guard'])
        tsv.writerows(row for _, _, rows, _ in evidence for row in rows)
    failed = sum(failed for _, failed, _, _ in evidence)
    print(f'{len(evidence)} logs verified, {failed} failed guest or A/B checks', file=sys.stderr)
    return int(bool(failed))


if __name__ == '__main__':
    sys.exit(main())
