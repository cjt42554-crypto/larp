"""Extract an exact author snapshot, a test-fixture snapshot, or a local mutation."""

import argparse
from hashlib import sha256
from pathlib import Path
import subprocess


fixture = Path(__file__).resolve().parent
head = "a905289e0e5417976881691443a802f11e806162"
parent = "332aebddf4f6d227c8d7b4ec5cf0192dbba592ac"
emit = Path("crates/larp-shader/src/emit")
test = emit / "buffer_tests.rs"
lower = emit / "lower.rs"
lower_digest = "18779e232ff96c33808914c20012a512e39919c92f3f5a992aeb16dc47f5323f"
test_digest = "e093d0bbd55fee9bcf4b56e16fb4b0ba22e32a7e800db4746e8868b3d8644587"

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--repo", type=Path, required=True)
parser.add_argument("--build", type=Path, required=True)
parser.add_argument("--variant", choices=("author", "revised", "mutant"))
parser.add_argument("--trace-adapter", action="store_true", help="log actual DXGI identity in the test harness")
options = parser.parse_args()


def git(*args):
    return subprocess.check_output(["git", "-C", str(options.repo), *args])


def substitute(text, old, new):
    assert text.count(old) == 1, old
    return text.replace(old, new)


def tagged_fixture(output, test_source):
    test_source = substitute(test_source, "mod gpu {\n", "mod gpu {\n    mod mip_samples;\n")
    old = "        Texture { width: u32, levels: u16 },"
    test_source = substitute(test_source, old, old + "\n        TaggedTexture { width: u32, levels: u16 },")
    tagged = (fixture / "texture.rs").read_text().rstrip()
    tagged = substitute(tagged, "                    _ if t.texture.is_some() => {\n"
                        "                        let (width, levels) = t.texture.unwrap();",
                        "                    TestView::TaggedTexture { width, levels } => {")
    before = "                    TestView::Store => {"
    test_source = substitute(test_source, before, tagged + "\n" + before)
    (output / test).write_text(test_source, newline="\n", encoding="utf-8")
    module_dir = output / emit / "buffer_tests/gpu"
    module_dir.mkdir(parents=True, exist_ok=True)
    main_test = (fixture / "mip_samples.rs").read_text() + "\nmod mip_blend;\n"
    blend_test = (fixture / "mip_blend.rs").read_text()
    (module_dir / "mip_samples").mkdir(exist_ok=True)
    for path, source in [(module_dir / "mip_samples.rs", main_test),
                         (module_dir / "mip_samples/mip_blend.rs", blend_test)]:
        old_texture = "slot: 1, format: DXGI_FORMAT_R32_FLOAT, stride: 0, read: None,"
        source = substitute(source, old_texture, "slot: 1, format: DXGI_FORMAT_R32_FLOAT, stride: 0,")
        source = substitute(source, "texture: Some((WIDTH, LEVELS))",
                            "view: TestView::TaggedTexture { width: WIDTH, levels: LEVELS }")
        path.write_text(source, newline="\n", encoding="utf-8")


assert f"parent {parent}" in git("cat-file", "-p", head).decode().splitlines()
variants = (options.variant,) if options.variant else ("author", "revised", "mutant")
for variant in variants:
    output = options.build / variant
    output.mkdir(parents=True, exist_ok=True)
    archive = git("archive", "--format", "tar", head)
    subprocess.run(["tar", "-xf", "-", "-C", str(output)], input=archive, check=True)
    text = (output / lower).read_bytes()
    fixture_before = (output / test).read_bytes()
    assert sha256(text).hexdigest() == lower_digest
    assert sha256(fixture_before).hexdigest() == test_digest
    if variant == "revised":
        tagged_fixture(output, fixture_before.decode())
    if variant == "mutant":
        query = '                let d = self.s.op(c, "getDimensions", Attr::ReadOnly, dims, 72, &[h, mip]);'
        pinned = '                let _ = mip;\n' + query.replace("&[h, mip]", "&[h, zero]")
        (output / lower).write_text(substitute(text.decode(), query, pinned), newline="\n", encoding="utf-8")
    if options.trace_adapter and variant in ("author", "mutant"):
        identity = '''            let adapter: IDXGIAdapter1 = factory.EnumAdapterByLuid(device.GetAdapterLuid()).map_err(err)?;
            let desc = adapter.GetDesc1().map_err(err)?;
            println!("AUTHOR_ADAPTER warp={warp} {:04x}:{:04x} flags={:#x}", desc.VendorId, desc.DeviceId, desc.Flags);
'''
        line = '            let device = device.ok_or("no device")?;\n'
        source = (output / test).read_text()
        (output / test).write_text(substitute(source, line, line + identity), newline="\n", encoding="utf-8")
    print(variant, head, sha256((output / lower).read_bytes()).hexdigest(),
          sha256((output / test).read_bytes()).hexdigest(), sep="\t")
