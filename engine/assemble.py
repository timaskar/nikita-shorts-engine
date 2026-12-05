"""Join aligned takes on one 48 kHz clock and export timed words and SubRip."""

import argparse
import itertools
import json
from pathlib import Path
import subprocess
import wave

import numpy as np

RATE = 48000
FPS = 30


def decode(path):
    command = ['ffmpeg', '-v', 'error', '-i', str(path), '-vn', '-ac', '1',
               '-ar', str(RATE), '-f', 'f32le', '-']
    return np.frombuffer(subprocess.check_output(command), dtype='<f4').copy()


def trim_take(samples, words):
    if len(samples) == 0:
        raise ValueError('Empty audio take')
    previous = 0
    for word in words:
        start, end = float(word['start']), float(word['end'])
        if not (previous <= start < end <= len(samples) / RATE + .001):
            raise ValueError(f'Invalid word timestamps: {word}')
        previous = end
    # Keep quiet consonants just outside each aligned boundary. Only cut low-energy windows.
    block = RATE // 100
    rms = np.sqrt(np.mean(samples[:len(samples)//block*block].reshape(-1, block) ** 2, axis=1))
    active = np.flatnonzero(rms > max(.0007, np.max(rms, initial=0) * .006))
    if not len(active):
        raise ValueError('Silent audio take')
    left = max(0, min((int(active[0])-2)*block, round((words[0]['start']-.055)*RATE)))
    right = min(len(samples), max((int(active[-1])+4)*block, round((words[-1]['end']+.080)*RATE)))
    cuts = []
    for first, following in zip(words, words[1:]):
        end, start = first['end'], following['start']
        if start - end < .255:
            continue
        start_block = int(np.ceil((end + .047) * 100))
        end_block = int(np.floor((start - .055) * 100))
        quiet = np.flatnonzero(rms[start_block:end_block] < .003) + start_block
        runs = [list(group) for _, group in itertools.groupby(enumerate(quiet), lambda item: item[1]-item[0])]
        if runs:
            run = max(runs, key=len)
            count = min(len(run)*block, round((start-end-.135)*RATE))
            if count > .07*RATE:
                at = run[0][1]*block
                cuts.append((at, at+count))
    chunks = []
    cursor = left
    for begin, end in [*cuts, (right, right)]:
        chunk = samples[cursor:begin].copy()
        fade = min(144, len(chunk)//2)
        if fade:
            ramp = np.linspace(0, 1, fade, dtype=np.float32)
            chunk[:fade] *= ramp
            chunk[-fade:] *= ramp[::-1]
        chunks.append(chunk)
        cursor = end

    def remap(seconds):
        sample = round(seconds*RATE)
        removed = sum(max(0, min(sample, b)-a) for a,b in cuts)
        return (sample-left-removed)/RATE

    return np.concatenate(chunks), remap


def srt_time(seconds):
    value = round(seconds*1000)
    minutes, ms = divmod(value, 60000)
    hours, minutes = divmod(minutes, 60)
    sec, ms = divmod(ms, 1000)
    return f'{hours:02}:{minutes:02}:{sec:02},{ms:03}'


def write_subtitles(path, rows):
    blocks = []
    for _, phrase in itertools.groupby(rows, key=lambda row: row['phrase']):
        group = []
        for word in phrase:
            if group and (sum(len(w['word'])+1 for w in group)+len(word['word']) > 38
                          or word['end']-group[0]['start'] > 3.2):
                blocks.append(group)
                group = []
            group.append(word)
        blocks.append(group)
    content = []
    for index, group in enumerate(blocks, 1):
        text = ' '.join(word['word'] for word in group)
        content.append(f"{index}\n{srt_time(group[0]['start'])} --> {srt_time(group[-1]['end'])}\n{text}")
    path.write_text('\n\n'.join(content)+'\n', encoding='utf-8')


def assemble(aligned, output, gap):
    takes = json.loads(aligned.read_text(encoding='utf-8'))
    if not takes or not 0 <= gap <= 3:
        raise ValueError('Provide aligned takes and a phrase gap between 0 and 3 seconds')
    output.mkdir(parents=True, exist_ok=True)
    pieces, rows, ids = [], [], set()
    position = 0
    for take in takes:
        if take['id'] in ids or not take['words']:
            raise ValueError(f"Duplicate phrase id or empty words: {take['id']}")
        ids.add(take['id'])
        voice, remap = trim_take(decode(aligned.parent/take['wav']), take['words'])
        if rows:
            first = remap(take['words'][0]['start'])
            gap_samples = max(0, round((rows[-1]['end']+gap-first)*RATE)-position)
            pieces.append(np.zeros(gap_samples, dtype='f4'))
            position += gap_samples
        for word in take['words']:
            start = round(position/RATE+remap(word['start']), 5)
            end = round(position/RATE+remap(word['end']), 5)
            rows.append(dict(phrase=take['id'], word=word['text'], start=start, end=end, frame=round(start*FPS)))
        pieces.append(voice)
        position += len(voice)
    frames = int(np.ceil(max(position/RATE, rows[-1]['end']+.20)*FPS))
    pieces.append(np.zeros(frames*(RATE//FPS)-position, dtype='f4'))
    audio = np.int16(np.rint(np.clip(np.concatenate(pieces), -1, 1)*32767))
    with wave.open(str(output/'speech.wav'), 'wb') as dest:
        dest.setparams((1, 2, RATE, 0, 'NONE', 'not compressed'))
        dest.writeframes(audio.astype('<i2').tobytes())
    (output/'words.json').write_text(json.dumps(rows, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    write_subtitles(output/'captions.srt', rows)
    print(f'{len(rows)} words, {frames} frames at {FPS} fps, {frames/FPS:.3f} s')


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('aligned', type=Path)
    p.add_argument('output', type=Path)
    p.add_argument('--gap', type=float, default=.14, help='minimum time between spoken phrases in seconds')
    args = p.parse_args()
    assemble(args.aligned, args.output, args.gap)
