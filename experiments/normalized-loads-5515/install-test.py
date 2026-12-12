"""Add the authored ignored hardware fixture to a disposable source export."""
from pathlib import Path
import sys

root = Path(sys.argv[1])
path = root / "crates/larp-shader/src/emit/buffer_tests.rs"
source = path.read_text(encoding="utf-8")
marker = "    fn device(warp: bool) -> Result<Host, String> {"
assert source.count(marker) == 1 and "mod physical_quotients;" not in source
folder = path.with_suffix("") / "gpu"
folder.mkdir(parents=True, exist_ok=True)
module = folder / "physical_quotients.rs"
with module.open("xb") as f:
    f.write(Path(__file__).with_name(module.name).read_bytes())
path.write_text(source.replace(marker, "    mod physical_quotients;\n\n" + marker), encoding="utf-8")
