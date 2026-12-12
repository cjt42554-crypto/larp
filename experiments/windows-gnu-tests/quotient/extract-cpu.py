"""Extract the CPU prelude from the pinned source before and after its patch."""

from pathlib import Path
import sys
from textwrap import dedent


source = Path(sys.argv[1]).read_text()
nearest = source[source.index("fn nearest(a:"):source.index("/// Runs a GPU test")]
start = "    #[test]\n    fn a6_norm_quotient_nvidia_fma_and_w10_shift_exact()"
end = "        // 3. Live RTX 5080 hardware verification"
test = source[source.index(start):source.index(end)]
print(nearest + dedent(test).replace("super::nearest(", "nearest(") + "}")
