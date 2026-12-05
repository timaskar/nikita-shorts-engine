"""Mix speech, an optional music bed and recorded effects onto the speech clock."""

import argparse
import json
import math
from pathlib import Path
import subprocess


def duration(path):
    value = subprocess.check_output(['ffprobe','-v','error','-show_entries','format=duration',
                                     '-of','default=noprint_wrappers=1:nokey=1',str(path)])
    return float(value)


def mix(speech, dest, music=None, effects=None, music_gain=-16):
    length = duration(speech)
    if length <= 0 or not math.isfinite(music_gain):
        raise ValueError('Provide nonempty speech and a finite music gain')
    if dest.suffix.lower() != '.wav':
        raise ValueError('The output master must use the .wav extension')
    dest.parent.mkdir(parents=True, exist_ok=True)
    inputs = [speech]
    command = ['ffmpeg', '-v', 'error', '-y', '-i', str(speech)]
    stereo = 'aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo'
    filters = [f'[0:a]{stereo},highpass=f=60,acompressor=threshold=0.22:ratio=1.4:attack=10:release=100[voice]']
    layers = ['voice']
    if music:
        inputs.append(music)
        command.extend(['-stream_loop', '-1', '-i', str(music)])
        filters.extend(['[voice]asplit[keep][key]',
                        f'[1:a]{stereo},atrim=duration={length},asetpts=PTS-STARTPTS,volume={music_gain}dB,'
                        f'afade=t=out:st={max(0,length-.55)}:d=0.55[bed]',
                        '[bed][key]sidechaincompress=threshold=0.025:ratio=4:attack=22:release=230[ducked]'])
        layers = ['keep', 'ducked']
    if effects:
        cues = json.loads(effects.read_text(encoding='utf-8'))
        for cue in cues:
            index = len(inputs)
            path = effects.parent / cue['file']
            at, start = float(cue['at']), float(cue.get('start', 0))
            gain = float(cue.get('gain_db', -12))
            excerpt = float(cue['duration']) if 'duration' in cue else duration(path)-start
            if not all(map(math.isfinite, (at,start,excerpt,gain))) or min(at,start)<0 or not 0<excerpt or at>=length:
                raise ValueError(f'Invalid effect placement: {cue}')
            inputs.append(path)
            command.extend(['-i', str(path)])
            name = f'sfx{index}'
            filters.append(f'[{index}:a]{stereo},atrim=start={start}:duration={excerpt},asetpts=PTS-STARTPTS,'
                           f'volume={gain}dB,adelay={round(at*48000)}S:all=1[{name}]')
            layers.append(name)
    if dest.resolve() in [path.resolve() for path in inputs]:
        raise ValueError('The output must differ from each input file')
    stems = ''.join(f'[{name}]' for name in layers)
    filters.append(f'{stems}amix=inputs={len(layers)}:duration=first:normalize=0,'
                   f'loudnorm=I=-16:LRA=7:TP=-1.5,aresample=48000,asetpts=N/SR/TB,apad,atrim=end_sample={round(length*48000)}[master]')
    command.extend(['-filter_complex',';'.join(filters),'-map','[master]','-c:a','pcm_s24le',str(dest)])
    subprocess.run(command, check=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('speech', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--music', type=Path)
    parser.add_argument('--music-gain', type=float, default=-16, help='music gain in dB before speech ducking')
    parser.add_argument('--effects', type=Path, help='JSON list of {file, at, start?, duration?, gain_db?}')
    args = parser.parse_args()
    mix(args.speech, args.output, args.music, args.effects, args.music_gain)
