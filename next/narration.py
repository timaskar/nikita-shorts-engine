"""Fit short documentary takes to a fixed runtime, then place their final CTC words."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile

import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'engine'))
from assemble import srt_time
from voice_io import read_phrases, relative_path, write_json

RATE = 48000
FPS = 30


def synth(script, dest, model_dir, threads):
    phrases = read_phrases(script)
    groups = {}
    for i, phrase in enumerate(phrases, 1):
        speed = float(phrase.get('synthesis_speed', 1))
        if not .6 <= speed <= 1.6:
            raise ValueError(f'Invalid synthesis speed for phrase {phrase["id"]}')
        groups.setdefault(speed, []).append({**phrase,'seed':phrase.get('seed',128+i)})
    dest.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix='render-', dir=dest))
    generated = {}
    for i, (speed, group) in enumerate(groups.items(), 1):
        subset = run / f'group-{i}.json'
        folder = run / f'group-{i}'
        write_json(subset, group)
        command = [sys.executable, str(ROOT/'engine/voice.py'), str(subset), str(folder),
                   '--speed', str(speed), '--candidates', '4', '--threads', str(threads)]
        if model_dir:
            command.extend(['--model-dir', str(model_dir)])
        subprocess.run(command, check=True)
        for entry in read_phrases(folder/'manifest.json'):
            generated[entry['id']] = {**entry,'wav':relative_path(folder/entry['wav'],dest)}
    write_json(dest/'manifest.json', [generated[p['id']] for p in phrases])


def fit(manifest, dest, seconds, chapter_ends):
    phrases = read_phrases(manifest)
    if len(phrases) < 2 or not (np.isfinite(seconds) and seconds > 0):
        raise ValueError('Provide two or more takes and a positive target duration')
    ids = {str(phrase['id']) for phrase in phrases[:-1]}
    if not set(chapter_ends) <= ids:
        raise ValueError('Chapter cuts must refer to existing phrase IDs before the final phrase')
    frames = round(seconds * FPS)
    total = frames * RATE // FPS
    gap_weights = np.array([1.5 if str(p['id']) in chapter_ends else .55 for p in phrases[:-1]])
    intro, tail = round(.22 * RATE), round(.7 * RATE)
    target_voice = total - intro - tail - round(RATE * gap_weights.sum())
    if target_voice <= 0:
        raise ValueError('Planned pauses exceed the requested runtime')
    sources = [manifest.parent / phrase['wav'] for phrase in phrases]
    natural = [sf.info(str(wav)).duration for wav in sources]
    # Slightly longer takes may contain two natural breaths. Give them a local cap
    # and keep the rest of the documentary at one consistent pace.
    max_take = 11.88
    lower, upper = .94, 1.06
    def spoken_seconds(tempo):
        return sum(min(length / tempo, max_take) for length in natural)
    goal = target_voice / RATE
    if not spoken_seconds(upper) <= goal <= spoken_seconds(lower):
        raise ValueError(f'Natural takes total {sum(natural):.2f}s, planned voice {goal:.2f}s; '
                         'adjust the script or synthesis pace to fit the run time')
    for _ in range(25):
        mid = (lower + upper) / 2
        if spoken_seconds(mid) > goal:
            lower = mid
        else:
            upper = mid
    speed = (lower + upper) / 2
    tempos = [max(speed, length / max_take) for length in natural]
    overlong = [(p['id'], round(t, 2)) for p, t, tempo in zip(phrases, natural, tempos) if tempo > 1.10]
    if overlong:
        raise ValueError(f'Split or shorten these long takes before fitting: {overlong}')
    dest.mkdir(parents=True, exist_ok=True)
    takes = Path(tempfile.mkdtemp(prefix='timed-', dir=dest))
    rendered = []
    for i, (phrase, source, tempo) in enumerate(zip(phrases, sources, tempos), 1):
        out = takes / f'{i:02}.wav'
        filters = f'aresample={RATE},atempo={tempo:.8f}' if abs(tempo - 1) > .001 else f'aresample={RATE}'
        subprocess.run(['ffmpeg', '-v', 'error', '-nostdin', '-i', str(source), '-vn', '-ac', '1',
                        '-af', filters, '-c:a', 'pcm_s24le', str(out)], check=True)
        size = sf.info(str(out)).frames
        if not 0 < size <= 12 * RATE:
            raise ValueError(f"Phrase {phrase['id']} lasts {size/RATE:.2f}s after tempo adjustment; split it")
        rendered.append((phrase, out, size))
    remaining = total - sum(item[2] for item in rendered) - intro - tail
    ratio = remaining / (RATE * gap_weights.sum())
    if not .65 <= ratio <= 1.4:
        raise ValueError(f'Rendered takes leave unrealistic pauses (pause scale {ratio:.2f})')
    # Cumulative integer rounding gives exactly the target length, including the last pause.
    pauses = np.diff(np.r_[0, np.rint(np.cumsum(gap_weights) / gap_weights.sum() * remaining)]).astype(int)
    position, timing, entries = intro, [], []
    for i, (phrase, out, size) in enumerate(rendered):
        entries.append({**phrase, 'wav': relative_path(out, dest)})
        timing.append({'id': phrase['id'], 'wav': relative_path(out, dest),
                       'chapter': phrase.get('chapter'), 'start_sample': position, 'end_sample': position + size, 'tempo': round(tempos[i], 6)})
        position += size + (int(pauses[i]) if i < len(pauses) else tail)
    assert position == total
    write_json(dest / 'manifest.json', entries)
    write_json(dest / 'clock.json', {'rate': RATE, 'fps': FPS, 'frames': frames, 'samples': total,
                                    'tempo': round(speed, 6), 'phrases': timing})
    print(f'{len(phrases)} takes, {frames} frames, {position} samples, tempo {speed:.4f}, final tail {tail/RATE:.2f}s')


def caption_blocks(words):
    # Prefer punctuation and keep short prepositions with the nouns they introduce.
    weak = {'в','во','на','к','у','по','из','и','а','с','со','от','за','до','или','не','но','для','о'}
    count = len(words)
    best = {count:(0, [])}
    for i in range(count-1, -1, -1):
        options = []
        for j in range(i+1, min(i+16,count)+1):
            if j not in best:
                continue
            part = words[i:j]
            strings = [w['word'] for w in part]
            duration = part[-1]['end'] - part[0]['start']
            raw = ' '.join(strings)
            if len(raw) > 85 or duration > 6.8:
                break
            if len(raw) <= 42:
                lines = [raw]
            else:
                cuts = [(' '.join(strings[:k]), ' '.join(strings[k:]), k) for k in range(1,len(strings))]
                cuts = [(abs(len(a)-len(b)) + (18 if strings[k-1].lower() in weak else 0), a, b)
                        for a,b,k in cuts if len(a)<=42 and len(b)<=42]
                if not cuts:
                    continue
                _, a, b = min(cuts); lines = [a,b]
            cost = (duration-3.8)**2 + (5 if len(strings)<3 else 0) + (4 if strings[-1].lower() in weak else 0)
            if raw.endswith(('.', '?', '!', ',', ':')):
                cost -= 3
            options.append((cost + best[j][0], [(part[0]['start'],part[-1]['end'],lines)] + best[j][1]))
        if options:
            best[i] = min(options, key=lambda x:x[0])
    if 0 not in best:
        raise ValueError('Could not wrap a subtitle phrase')
    return best[0][1]


def join(clock_path, aligned, dest, script):
    clock = json.loads(clock_path.read_text(encoding='utf-8'))
    records = read_phrases(aligned)
    schedule = clock['phrases']
    if ([t['id'] for t in records] != [p['id'] for p in schedule] or clock['rate'] != RATE
            or clock['fps'] != FPS or clock['frames'] * RATE // FPS != clock['samples']):
        raise ValueError('The alignment and sample clock belong to different runs')
    dest.mkdir(parents=True, exist_ok=True)
    rows, cues, lines = [], [], []
    with tempfile.TemporaryDirectory(dir=dest) as tmp:
        tmp = Path(tmp)
        written = 0
        with sf.SoundFile(str(tmp / 'speech.flac'), mode='w', samplerate=RATE, channels=1, subtype='PCM_24') as output:
            for phrase, take in zip(schedule, records):
                wav = (clock_path.parent / phrase['wav']).resolve()
                if wav != (aligned.parent / take['wav']).resolve():
                    raise ValueError(f"Alignment WAV differs for phrase {take['id']}")
                audio, sr = sf.read(str(wav), dtype='int32'); start = phrase['start_sample']
                if (sr != RATE or audio.ndim != 1 or len(audio) != phrase['end_sample'] - start
                        or start < written or not take['words']):
                    raise ValueError(f"WAV and clock disagree for phrase {take['id']}")
                output.write(np.zeros(start - written, dtype='int32')); output.write(audio)
                written = start + len(audio)
                phrase_rows = []
                for word in take['words']:
                    left = start + round(word['start'] * RATE); right = start + round(word['end'] * RATE)
                    if not start <= left < right <= phrase['end_sample']:
                        raise ValueError(f"Out-of-range aligned word {word['text']}")
                    phrase_rows.append({'phrase': take['id'], 'word': word['text'], 'start': round(left/RATE, 6),
                                 'end': round(right/RATE, 6), 'frame': round(left * FPS/RATE),
                                 'confidence': word['confidence']})
                rows.extend(phrase_rows)
                cues.extend(caption_blocks(phrase_rows))
                lines.append({'id':take['id'], 'chapter':phrase.get('chapter'), 'text':take['text'],
                              'start':round(start/RATE,6), 'end':round(phrase['end_sample']/RATE,6)})
            output.write(np.zeros(clock['samples'] - written, dtype='int32'))
        title_data = json.loads(script.read_text(encoding='utf-8')) if script else {}
        chapters = []
        for title in title_data.get('chapters', []):
            indexes = [i for i,line in enumerate(lines) if line['chapter']==title['id']]
            if not indexes:
                raise ValueError(f"Chapter {title['id']} was never spoken")
            first = indexes[0]
            cut = (lines[first-1]['end'] + lines[first]['start'])/2 if first else 0
            chapters.append({**title, 'start':round(round(cut*FPS)/FPS,6)})
        for a,b in zip(chapters, chapters[1:]+[{'start':clock['samples']/RATE}]):
            a['end'] = b['start']
        write_json(tmp/'timeline.json', {'duration':clock['samples']/RATE,'fps':FPS,'chapters':chapters,'lines':lines})
        write_json(tmp/'words.json', rows)
        blocks = [f'{i}\n{srt_time(left)} --> {srt_time(right)}\n'+ '\n'.join(text)
                  for i,(left,right,text) in enumerate(cues,1)]
        (tmp/'russian.srt').write_text('\n\n'.join(blocks)+'\n',encoding='utf-8')
        for name in ('speech.flac', 'words.json', 'russian.srt', 'timeline.json'):
            (tmp / name).replace(dest / name)
    print(f"{len(rows)} aligned words, {clock['samples']/RATE:.3f}s")


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    p = sub.add_parser('synth'); p.add_argument('script', type=Path); p.add_argument('dest', type=Path)
    p.add_argument('--model-dir', type=Path); p.add_argument('--threads', type=int, default=4)
    p = sub.add_parser('fit'); p.add_argument('manifest', type=Path); p.add_argument('dest', type=Path)
    p.add_argument('--seconds', default=480., type=float); p.add_argument('--chapter-ends', nargs='*', default=[])
    p = sub.add_parser('join'); p.add_argument('clock', type=Path); p.add_argument('aligned', type=Path); p.add_argument('dest', type=Path)
    p.add_argument('--script', type=Path, help='script with chapter titles and IDs')
    args = parser.parse_args()
    try:
        if args.command == 'synth': synth(args.script, args.dest, args.model_dir, args.threads)
        elif args.command == 'fit': fit(args.manifest, args.dest, args.seconds, set(args.chapter_ends))
        else: join(args.clock, args.aligned, args.dest, args.script)
    except (ValueError, KeyError, OSError) as exc:
        parser.exit(1, f'narration: {exc}\n')
