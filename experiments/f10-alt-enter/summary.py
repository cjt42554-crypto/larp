#!/usr/bin/env python3
"""Print fixed outcome labels from a completed private F10 fixture."""
import argparse
from pathlib import Path
import subprocess
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('result', type=Path)
    args = parser.parse_args()
    path = args.result
    checker = Path(__file__).resolve().with_name('check-run.py')
    subprocess.run([sys.executable, checker, path, '--expect', 'record'], check=True, stdout=subprocess.DEVNULL)
    saved = {}
    edges = {}
    for line in path.read_text(encoding='utf-8').splitlines():
        if line.startswith('GAMMA '):
            _, window, stage, kept = line.split()
            saved[window, stage] = 'kept' if kept == 'true' else 'reset'
        if line.startswith('EDGE '):
            _, window, stage, _, _, before, after, _, _ = line.split()
            outcome = 'pending' if after == 'true' else 'confirmed'
            edges[window, stage] = outcome if before == 'true' else 'already-confirmed'
    print('window\tinitial_option\talt_up_option\tplain_enter_option\tpad_a_option\tlate_poll_prompt\trefocus_prompt\tsimultaneous_a_prompt')
    for w in ['title', 'presenter']:
        print(w, saved[w, 'initial'], saved[w, 'alt_released'], saved[w, 'plain_enter'], saved[w, 'pad_a'],
              edges[w, 'release_before_first_poll'], edges[w, 'focus_return_enter_held'], edges[w, 'simultaneous_pad_a'], sep='\t')


if __name__ == '__main__':
    main()
