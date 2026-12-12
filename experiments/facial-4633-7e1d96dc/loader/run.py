#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise each loader configuration in a fresh process, without dispatching GPU work."""

import argparse
import csv
import os
from pathlib import Path
import subprocess


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('exe', type=Path)
    cli.add_argument('packages', type=Path)
    cli.add_argument('output', type=Path)
    cli.add_argument('--wine', type=Path)
    args = cli.parse_args()
    out, folders = args.output.resolve(), args.packages.resolve()
    out.mkdir()
    def host_path(path):
        return 'Z:' + str(path).replace('/', '\\') if args.wine else str(path)
    fields = ['package', 'wide', 'configured_nvidia', 'shader', 'applied', 'sidecar', 'samplers', 'selected_blake3']
    rows = []
    for package in ('full', 'no-sidecars', '349-sidecar', 'formula-on', 'formula-off', 'off'):
        directory = folders / ('full' if package == 'off' else package)
        if package.startswith('formula-'):
            directory = folders / 'ab' / package
        for wide in ('0', '1'):
            for nvidia in ('0', '1'):
                name = f'{package}-wide{wide}-nv{nvidia}'
                data = out / (name + '.tsv')
                env = dict(os.environ, LARP_SHADER_REPLACE='0' if package == 'off' else host_path(directory),
                           LOADER_PACKAGE=package, LOADER_DIRECTORY=host_path(directory), LOADER_WIDE=wide,
                           LOADER_NVIDIA=nvidia, LOADER_OUTPUT=host_path(data),
                           LOADER_ORIGINAL=host_path(folders / 'ordinary.dxil'))
                command = [str(args.exe.resolve()), '--exact', 'shader_replace::loader_probe::load_formula_and_surface_interfaces',
                           '--ignored', '--test-threads=1', '--nocapture']
                if args.wine:
                    command.insert(0, str(args.wine.resolve()))
                proc = subprocess.run(command, env=env, cwd=out, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
                log = proc.stdout.decode('utf-8', errors='replace')
                (out / (name + '.log')).write_text(log, encoding='utf-8')
                if proc.returncode or 'test result: ok. 1 passed;' not in log or not data.is_file():
                    raise SystemExit(f'{name}: {log}')
                with data.open() as handle:
                    part = list(csv.reader(handle, delimiter='\t'))
                assert len(part) == 3 and all(len(row) == len(fields) and row[0] == package for row in part)
                rows.extend(part)
    result = out / 'routing.tsv'
    with result.open('w', newline='') as handle:
        writer = csv.writer(handle, delimiter='\t', lineterminator='\n')
        writer.writerow(fields)
        writer.writerows(rows)
    print(f'{len(rows)} routing results from {len(rows) // 3} fresh processes.')


if __name__ == '__main__':
    main()
