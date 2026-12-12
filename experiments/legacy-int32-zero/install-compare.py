"""Add test-only translation and integer-pair fixtures to a disposable archive."""
from pathlib import Path
import sys

base=Path(sys.argv[1])
folder=base/"crates/larp-shader/src/emit/buffer_tests/gpu"
source=folder.parent.with_suffix(".rs")
text=source.read_text(encoding="utf-8")
marker="    fn device(warp: bool) -> Result<Host, String> {"
assert text.count(marker)==1 and "mod compare;" not in text
# Skip the helper's per-program optional DLL search in both timed arms.
start=text.index("        if let Ok(mut v) = validator::Validator::load", text.index("        let shader = HostShader {", text.index("    fn build_cs_full(")))
end=text.index("\n        shader\n    }",start)
assert text[start:end].count("v.validate(")==1 and "return" not in text[start:end]
text=text[:start]+text[end+1:]
folder.mkdir(parents=True,exist_ok=True)
with (folder/"compare.rs").open("xb") as f:
    f.write(Path(__file__).with_name("compare.rs").read_bytes())
source.write_text(text.replace(marker,"    mod compare;\n\n"+marker),encoding="utf-8")
