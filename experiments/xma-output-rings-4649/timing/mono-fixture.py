"""Generate a periodic non-silent mono frame with the pinned test encoder."""
from pathlib import Path
from tempfile import TemporaryDirectory
import os, subprocess as sp,sys
here=Path(__file__).resolve().parent
repo=Path(sys.argv[1]).resolve()
with TemporaryDirectory() as work:
    tmp=Path(work)
    with sp.Popen(['git','-C',repo,'archive','145c11692b41ed418526c09f40c88cd2551d57ca','crates/larp-formats'],stdout=sp.PIPE) as p:
        sp.run(['tar','-C',tmp,'-xf','-'],stdin=p.stdout,check=True)
        assert p.wait()==0
    src=tmp/'crates/larp-formats/src'
    file=src/'xma.rs'
    text=file.read_text()
    marker='    #[test]\n    fn a_loud_stream_goes_on_in_another_decoder_unchanged()'
    assert text.count(marker)==1
    file.write_text(text.replace(marker,(here/'mono-signal.rs').read_text()+marker))
    sp.run(['rustc','--edition','2024','--test','-O',src/'lib.rs','-o',tmp/'tests'],check=True)
    sp.run([tmp/'tests','--nocapture','emit_active_mono_fixture'],check=True,env=dict(os.environ,PCM_MONO_OUT=str(Path(sys.argv[2]).resolve())))
