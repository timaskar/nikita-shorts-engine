"""Create the musical edition of each master without decoding or recompressing its video."""

import argparse
import json
from pathlib import Path
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
EDITS = {
    'reels': ('nikita-shorts-huang-ru-v2', 'reel-instrumental.flac'),
    'youtube': ('nikita-shorts-huang-ru-youtube', 'youtube-instrumental.flac'),
}


def export(folder, selection):
    name, track = EDITS[selection]
    source = folder / f'{name}.mp4'
    destination = folder / f'{name}-music.mp4'
    mix = HERE / 'assets' / 'audio' / track
    with tempfile.TemporaryDirectory(dir=folder) as temp:
        stage = Path(temp)/'music.mp4'
        subprocess.run(['ffmpeg','-v','error','-y','-i',str(source),'-i',str(mix),
                        '-map','0:v:0','-map','1:a:0','-c:v','copy','-c:a','aac','-b:a','256k',
                        '-ar','48000','-movflags','+faststart',str(stage)], check=True)
        probe = json.loads(subprocess.check_output(['ffprobe','-v','error','-show_entries',
                           'stream=codec_type,duration','-of','json',str(stage)]))['streams']
        clocks = {s['codec_type']: float(s['duration']) for s in probe}
        if abs(clocks['video']-clocks['audio']) > .002:
            raise ValueError(f'Picture and music have different lengths: {clocks}')
        stage.replace(destination)
    print(destination)


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder',type=Path,nargs='?',default=HERE.parent)
    parser.add_argument('--format',choices=EDITS,help='only build this format')
    args=parser.parse_args()
    for key in ([args.format] if args.format else EDITS):
        export(args.folder.resolve(),key)
