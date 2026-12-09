"""Time the recoverable translation retry using known-valid pixel shaders."""
from measure import main
import measure

measure.CASES = [(profile, 0, case) for profile in ('nvidia32', 'amd64') for case in (
    'defined-merge-finite-constant-med3-ps',
    'whole-wave-finite-constant-med3-ps',
    'whole-wave-control-ps',
    'uniform-merge-med3-ps',
)]

if __name__ == '__main__':
    main()
