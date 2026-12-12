"""Use the public stereo test encoder to pick a reproducible rounding example."""
from pathlib import Path
import subprocess as sp,sys,os
here=Path(__file__).resolve().parent
repo=Path(sys.argv[1]).resolve()
pin='145c11692b41ed418526c09f40c88cd2551d57ca'
out=Path(sys.argv[2]).resolve();out.mkdir()
with sp.Popen(['git','-C',repo,'archive',pin,'crates/larp-formats'],stdout=sp.PIPE) as sub:
    sp.run(['tar','-C',out,'-xf','-'],stdin=sub.stdout,check=True)
    assert sub.wait()==0
src=out/'crates/larp-formats/src'
p=src/'xma.rs'
text=p.read_text()
a='    #[test]\n    fn stereo_fixture_declares_the_coded_payload_and_two_trailer_bits()'
assert text.count(a)==1
p.write_text(text.replace(a,(here/'find-tie.rs').read_text()+'\n'+a))
sp.run(['rustc','--edition','2024','--test','-O',src/'lib.rs','-o',out/'pick'],check=True)
sp.run([out/'pick','--nocapture','find_pcm_tie_in_stereo_steps'],check=True,env=dict(os.environ,XMA_STEPS=str(out)))
