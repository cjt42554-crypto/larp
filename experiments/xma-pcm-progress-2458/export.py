#!/usr/bin/env python3
"""Export parents and heads into new scratch directories. Keep Git refs and index untouched."""
from pathlib import Path
from hashlib import sha256
import subprocess as sp
import sys

KIT=Path(__file__).resolve().parent
AUDIO='crates/larp-hle/src/modules/audio.rs'
XMA='crates/larp-formats/src/xma.rs'
PINS={
    'main':'35746f06691f80007b0e9f7753aaadeacc196983',
    'before':'3aa17d6bb66ecc96f894f5aa471f37751760ae67',
    'worker':'5857cebf8d2724876c358f0f852a1095c274a86e',
    'simd':'3c34ea6766d01a0a26b62dc8885d373018df0b37',
    'oldsimd':'1252390bd11706b438cdfa082de5df5ddd66d4a0',
    'both':'f4fa1c2935aa227a7937ca6d2d63e1b0e887b33c',
}

def prepare(repo, dst, arm):
    def git(*args):
        return sp.check_output(['git','-C',repo,*args]).decode().strip()
    pin=PINS[{'test':'worker','progress':'worker','stack':'both','invalid':'before','stalled':'worker','detected':'worker'}.get(arm,arm)]
    if pin == PINS['both']:
        assert git('merge-tree','--write-tree',PINS['worker'],PINS['simd'])==pin
        assert set(git('diff','--name-only',PINS['main'],pin).splitlines())=={AUDIO,XMA}
    dst.mkdir()
    subset=[]
    if arm in ('invalid','stalled','detected'):
        subset=['Cargo.toml','Cargo.lock','tools/audio-tests','crates/larp-formats','crates/larp-hle']
    with sp.Popen(['git','-C',repo,'archive',pin,*subset],stdout=sp.PIPE) as proc:
        sp.run(['tar','-xf','-','-C',dst],stdin=proc.stdout,check=True)
        if proc.wait():
            raise RuntimeError('git archive failed')
    for patch,selected in [('pcm-progress',('progress','test','stack','detected')),('wake-boundary',('test','stack','invalid'))]:
        if arm in selected:
            sp.run(['git','apply','--whitespace=error-all',KIT/(patch+'.patch')],cwd=dst,check=True)
    if arm in ('stalled','detected'):
        src=dst/AUDIO
        original=src.read_text()
        anchor="fn step(context: Context, voice: &mut Voice, ring: &Mutex<Taken>) -> bool {\n"
        assert original.count(anchor)==1
        src.write_text(original.replace(anchor,anchor+'    if voice.trace.produced >= 8 * SAMPLES_PER_BLOCK {\n        return false;\n    }\n'))
    print(arm,pin,*[sha256((dst/name).read_bytes()).hexdigest() for name in (AUDIO,XMA)],sep='\t')

if __name__=='__main__':
    repo,dst,arm=sys.argv[1:]
    prepare(Path(repo).resolve(),Path(dst).resolve(),arm)
