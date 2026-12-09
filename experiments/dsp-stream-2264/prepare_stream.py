"""Install the synthetic, finite streaming test in a disposable Larp checkout."""
import argparse
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('tree', type=Path)
parser.add_argument('--portable', action='store_true', help='use the Linux tools/audio-tests harness')
args = parser.parse_args()
root = args.tree.resolve()
dsp = root / 'crates/larp-hle/src/modules/dsp.rs'
source = dsp.read_text(encoding='utf-8')
assert 'mod stream_reference;' not in source, 'use a new disposable checkout'
if args.portable:
    lib = root / 'tools/audio-tests/src/lib.rs'
    marker = 'pub mod modules {\n    pub use crate::xasync;\n}'
    wrapper = lib.read_text(encoding='utf-8')
    assert wrapper.count(marker) == 1
    wrapper = wrapper.replace(marker, '#[path = "../../../crates/larp-hle/src/modules/dsp.rs"]\npub(crate) mod dsp;\n\npub mod modules {\n    pub use crate::xasync;\n    pub(crate) use crate::dsp;\n}')
    lib.write_text(wrapper, encoding='utf-8', newline='\n')
    for name in ('convolution', 'fft'):
        marker = 'mod ' + name + ';'
        assert source.count(marker) == 1
        source = source.replace(marker, '#[path = "dsp/' + name + '.rs"]\n' + marker)
source += '\n#[cfg(test)]\n#[path = "dsp/stream_reference.rs"]\nmod stream_reference;\n'
dsp.write_text(source, encoding='utf-8', newline='\n')
fixture = Path(__file__).resolve().with_name('stream_reference.rs').read_bytes()
(dsp.parent / 'dsp/stream_reference.rs').write_bytes(fixture)
