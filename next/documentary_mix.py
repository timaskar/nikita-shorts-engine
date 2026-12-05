"""Mix chapter Foley or crossfade licensed music to a documentary sample clock."""

import argparse
import json
from pathlib import Path
import subprocess
import tempfile

RATE = 48000


def export(inputs, filters, destination, samples):
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as temp:
        result = Path(temp) / destination.name
        command = ['ffmpeg', '-v', 'error', '-nostdin']
        for path in inputs:
            command.extend(['-i', str(path)])
        command.extend(['-filter_complex_threads', '2', '-filter_complex', ';'.join(filters),
                        '-map', '[out]', '-map_metadata', '-1', '-c:a', 'flac', '-sample_fmt', 's16',
                        '-compression_level', '6', str(result)])
        subprocess.run(command, check=True)
        duration = subprocess.check_output(['ffprobe', '-v', 'error', '-select_streams', 'a:0',
            '-show_entries', 'stream=duration_ts', '-of', 'csv=p=0', str(result)], text=True)
        if int(duration.strip()) != samples:
            raise ValueError(f'{destination.name} has {duration.strip()} samples instead of {samples}')
        result.replace(destination)
    print(destination.name, samples)


def music(project, plan):
    sections, cross = plan['music'], plan['crossfade']
    actual = sum(t['duration'] for t in sections) - (len(sections)-1)*cross
    if not sections or abs(actual - plan['duration']) > .0001:
        raise ValueError(f"Music plan adds up to {actual}s; expected {plan['duration']}s")
    filters = []
    for i, t in enumerate(sections):
        filters.append(f"[{i}:a:0]aresample=48000,atrim=start={t['in']}:duration={t['duration']},"
                       f"asetpts=PTS-STARTPTS,aformat=sample_fmts=fltp:channel_layouts=stereo,volume={t['gain_db']}dB[s{i}]")
    previous = 's0'
    for i in range(1,len(sections)):
        name = f'x{i}'
        filters.append(f'[{previous}][s{i}]acrossfade=d={cross}:c1=qsin:c2=qsin[{name}]')
        previous = name
    samples = round(plan['duration']*RATE)
    filters.append(f"[{previous}]afade=t=in:d=0.16,afade=t=out:st={plan['duration']-2.4}:d=2.4,"
                   f'alimiter=limit=0.81:level=false:latency=true,atrim=end_sample={samples}[out]')
    export([project/t['file'] for t in sections], filters, project/'audio/instrumental.flac', samples)


def narrated(project, plan, speech, timeline):
    chapters = json.loads(timeline.read_text(encoding='utf-8'))['chapters']
    starts = {c['id']:c['start'] for c in chapters}
    filters = ['[0:a]aresample=48000,highpass=f=60,acompressor=threshold=0.23:ratio=1.5:attack=10:release=100,'
               'pan=stereo|c0=c0|c1=c0[voice]']
    labels = ['[voice]']
    for i,q in enumerate(plan['effects'],1):
        at = starts[q['chapter']] + q['offset']
        if at < 0 or at >= plan['duration']:
            raise ValueError(f'Effect falls outside the timeline: {at}')
        length = q['duration']
        filters.append(f"[{i}:a]aresample=48000,atrim=start={q['in']}:duration={length},asetpts=PTS-STARTPTS,"
                       f"aformat=channel_layouts=stereo,highpass=f=130,lowpass=f=6200,volume={q['gain_db']}dB,"
                       f'afade=t=in:d=0.008,afade=t=out:st={length-.045}:d=0.045,adelay={round(at*RATE)}S:all=1[f{i}]')
        labels.append(f'[f{i}]')
    samples = round(plan['duration'] * RATE)
    filters.append(''.join(labels)+f'amix=inputs={len(labels)}:duration=first:normalize=0,'
                   f'loudnorm=I=-16:LRA=8:TP=-1.7,aresample=48000,apad,atrim=end_sample={samples}[out]')
    export([speech, *(project/q['file'] for q in plan['effects'])], filters, project/'audio/narrated.flac', samples)


def main(project=None):
    parser = argparse.ArgumentParser(description=__doc__)
    if project is None:
        parser.add_argument('project', type=Path, help='episode folder with audio-plan.json')
    parser.add_argument('version', choices=['music','narrated'])
    parser.add_argument('--speech', type=Path)
    parser.add_argument('--timeline', type=Path)
    args = parser.parse_args()
    root = Path(project if project is not None else args.project).resolve()
    plan = json.loads((root/'audio-plan.json').read_text(encoding='utf-8'))
    if args.version == 'music':
        music(root,plan)
    else:
        narrated(root,plan,args.speech or root/'work/speech.flac',args.timeline or root/'timeline.json')


if __name__ == '__main__':
    main()
