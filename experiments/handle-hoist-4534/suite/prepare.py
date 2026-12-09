"""Install opt-in emit observations in a disposable exact-head test build."""

from io import BytesIO
from pathlib import Path
import subprocess
import sys
import tarfile


SHA = "cc98dd3e20e52b4d59e089b989d2a3f217254a03"
here = Path(__file__).resolve().parent
dest = here / "src"
dest.mkdir()
archive = subprocess.check_output(["git", "-C", sys.argv[1], "archive", SHA])
with tarfile.open(fileobj=BytesIO(archive)) as snapshot:
    snapshot.extractall(dest, filter="data")
emit = dest / "crates/larp-shader/src/emit"


def swap_once(code, before, after):
    assert code.count(before) == 1, before
    return code.replace(before, after)


def patch(path, before, after):
    path.write_text(swap_once(path.read_text(), before, after))


p = emit / "mod.rs"
p.write_text(p.read_text() + "\n#[cfg(test)]\nmod suite_probe;\n")
(emit / "suite_probe.rs").write_bytes((here / "suite_probe.rs").read_bytes())
p = emit / "shader.rs"
patch(p, "    pub fn finish(mut self) -> Vec<u8> {",
      "    pub fn finish(mut self) -> Vec<u8> {\n        #[cfg(test)]\n        super::suite_probe::start();")
patch(p, "        container::build(&parts)\n    }",
      """        let bytes = container::build(&parts);
        #[cfg(test)]
        super::suite_probe::finished(&bytes);
        bytes
    }""")
p = emit / "bitcode/opt.rs"
patch(p, "                def_block[i as usize] = target;\n                moved = true;",
      """                def_block[i as usize] = target;
                #[cfg(test)]
                if uniform(self, i) {
                    crate::emit::suite_probe::moved();
                }
                moved = true;""")
p = emit / "buffer_tests.rs"
code = p.read_text()
begin = code.index("    fn build_cs_full(")
end = code.index("    fn tbuffer_load_of_v1(", begin)
section = code[begin:end]
section = swap_once(section, "            return shader;",
                    "            crate::emit::suite_probe::returned(&shader.dxil);\n            return shader;")
section = swap_once(section, "        shader\n    }",
                    "        crate::emit::suite_probe::returned(&shader.dxil);\n        shader\n    }")
code = code[:begin] + section + code[end:]
begin = code.index("    fn mesh_handles_of(")
end = code.index("fn a_descriptor_joined_after_a_per_lane_skip_in_a_mesh_program_is_non_uniform", begin)
section = code[begin:end]
section = swap_once(section,
                    "        let handles = super::super::shader::HEAP_HANDLES.with(|h| h.take());",
                    "        crate::emit::suite_probe::returned(&shader.dxil);\n"
                    "        let handles = super::super::shader::HEAP_HANDLES.with(|h| h.take());")
p.write_text(code[:begin] + section + code[end:])
