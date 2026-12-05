"""Align Russian captions to their recordings with a local wav2vec2 CTC model."""
import argparse
import itertools
from math import gcd
from pathlib import Path
import re
import unicodedata

import numpy as np
import onnxruntime as ort
from scipy.signal import resample_poly
import soundfile as sf
from num2words import num2words

from voice_io import model_root, read_phrases, relative_path, write_json

REPO = "onnx-community/wav2vec2-large-xlsr-53-russian-ONNX"
REVISION = "df5ba1d9e0f9a34c44eec437b441f4ae43c842eb"
MODEL = "onnx/model_quantized.onnx"
SR = 16000
# This checkpoint emits every 320 samples, with 400-sample convolution windows.
STRIDE, CENTER, PAD = 320, 200, 4000
ALIASES = {"nvidia": "энвидия", "sec": "эс и си", "сша": "сэ шэ а",
           "youtube": "ютуб", "20+": "двадцать плюс"}


def normalize(spoken):
    lowered = unicodedata.normalize("NFD", spoken.lower()).replace("\u0301", "")
    lowered = unicodedata.normalize("NFC", lowered).replace("+", "")
    if re.search(r"[A-Za-z0-9]", lowered):
        raise ValueError(f"provide a Cyrillic spoken form for {spoken!r}")
    letters = " ".join(re.findall(r"[а-яё]+", lowered))
    if not letters:
        raise ValueError(f"empty pronunciation for {spoken!r}")
    return letters


def display_words(phrase):
    tokens = phrase.get("words")
    if tokens is None:
        tokens = []
        prefix = ""
        for part in phrase["text"].split():
            if re.search(r"\w", part):
                tokens.append((prefix + part).strip())
                prefix = ""
            elif tokens:
                tokens[-1] += " " + part
            else:
                prefix += part + " "
    words = []
    for token in tokens:
        word = {"text": token} if isinstance(token, str) else dict(token)
        display = word["text"].replace("*", "")
        match = re.search(r"[\w]+(?:[-‑][\w]+)*(?:[+%])?", display)
        if match is None:
            raise ValueError(f"expected a display word in phrase {phrase['id']}: {display!r}")
        key = match[0].lower()
        spoken = word.get("spoken")
        if spoken is None:
            if key.isdecimal():
                spoken = num2words(int(key), lang="ru")
            else:
                spoken = ALIASES.get(key, display)
        words.append({"text": display, "spoken": normalize(spoken),
                      "highlight": bool(word.get("highlight", "*" in word["text"]))})
    if not words:
        raise ValueError(f"phrase {phrase['id']} has no spoken words")
    return words


def viterbi(log_probs, labels, blank):
    """Return one CTC state per encoder frame on the most likely transcript path."""
    repeat_count = sum(a == b for a, b in zip(labels, labels[1:]))
    if len(log_probs) < len(labels) + repeat_count:
        raise ValueError("the recording is too short for the supplied transcript")
    states = np.full(len(labels) * 2 + 1, blank, dtype=np.int32)
    states[1::2] = labels
    score = np.full(len(states), -np.inf)
    score[0] = 0
    skip = states != blank
    skip[2:] &= states[2:] != states[:-2]
    skip[:2] = False
    back = np.empty((len(log_probs), len(states)), dtype=np.uint8)
    for frame, values in enumerate(log_probs):
        step = np.r_[-np.inf, score[:-1]]
        jump = np.where(skip, np.r_[-np.inf, -np.inf, score[:-2]], -np.inf)
        choices = np.stack((score, step, jump))
        back[frame] = choices.argmax(axis=0)
        score = choices.max(axis=0) + values[states]
    state = len(states) - (1 if score[-1] > score[-2] else 2)
    if not np.isfinite(score[state]):
        raise ValueError("no valid CTC path for transcript")
    path = np.empty(len(back), dtype=np.int32)
    for frame in reversed(range(len(back))):
        path[frame] = state
        state -= int(back[frame, state])
    return path


def analyze(phrase, wav_path, model, vocab, alphabet):
    audio, rate = sf.read(wav_path, dtype="float32", always_2d=True)
    if not audio.size or not np.isfinite(audio).all() or np.max(np.abs(audio)) < 1e-6:
        raise ValueError(f"empty, invalid or silent recording for phrase {phrase['id']}")
    duration = len(audio) / rate
    audio = audio.mean(axis=1)
    if rate != SR:
        factor = gcd(rate, SR)
        audio = resample_poly(audio, SR // factor, rate // factor)
    padded = np.pad(audio, (PAD, PAD))
    padded = (padded - padded.mean()) / np.sqrt(padded.var() + 1e-7)
    logits = model.run(None, {"input_values": padded[None].astype(np.float32)})[0][0]
    blank = vocab["<pad>"]
    greedy = "".join(alphabet[k] for k, _ in itertools.groupby(logits.argmax(axis=1))
                     if k != blank).replace("|", " ").strip()
    logits -= logits.max(axis=1, keepdims=True)
    log_probs = logits - np.log(np.exp(logits).sum(axis=1, keepdims=True))
    words = display_words(phrase)
    transcription = "|".join(word["spoken"].replace(" ", "|") for word in words)
    labels = [vocab[letter] for letter in transcription]
    path = viterbi(log_probs, labels, blank)
    cursor = 0
    for word in words:
        frames = []
        confidences = []
        for offset, char in enumerate(word["spoken"]):
            if char == " ":
                continue
            index = cursor + offset
            hits = np.flatnonzero(path == index * 2 + 1)
            frames.extend((int(hits[0]), int(hits[-1])))
            confidences.append(np.exp(log_probs[hits, labels[index]].max()))
        word["first_emission"] = np.clip((min(frames) * STRIDE + CENTER - PAD) / SR, 0, duration).item()
        word["last_emission"] = np.clip((max(frames) * STRIDE + CENTER - PAD) / SR, 0, duration).item()
        word["confidence"] = round(float(np.mean(confidences)), 3)
        cursor += len(word["spoken"]) + 1
    for i, word in enumerate(words):
        start, end = word["first_emission"], word["last_emission"]
        previous = words[i - 1]["last_emission"] if i else -1
        following = words[i + 1]["first_emission"] if i + 1 < len(words) else duration + 1
        word["start"] = round(max(0, start - .045, (previous + start) / 2), 4)
        word["end"] = round(min(duration, end + .055, (end + following) / 2), 4)
    return {"id": phrase["id"], "text": phrase["text"], "duration": round(duration, 5),
            "greedy": greedy, "words": words}


def main():
    import json
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("output", type=Path, help="aligned JSON, with times local to each WAV")
    parser.add_argument("--model-dir", type=Path, help="local wav2vec2 ONNX model directory")
    parser.add_argument("--threads", type=int, default=4)
    args = parser.parse_args()
    try:
        if args.threads <= 0:
            raise ValueError("threads must be positive")
        phrases = read_phrases(args.manifest)
        model_name = MODEL
        if args.model_dir and (args.model_dir / Path(MODEL).name).is_file():
            model_name = Path(MODEL).name
        root = model_root(args.model_dir, REPO, REVISION, [model_name, "vocab.json"])
        settings = ort.SessionOptions()
        settings.intra_op_num_threads = args.threads
        settings.inter_op_num_threads = 1
        model = ort.InferenceSession(str(root / model_name), sess_options=settings,
                                     providers=["CPUExecutionProvider"])
        vocab = json.loads((root / "vocab.json").read_text(encoding="utf-8"))
        alphabet = {v: k for k, v in vocab.items()}
        result = []
        for phrase in phrases:
            if not isinstance(phrase.get("wav"), str) or not phrase["wav"]:
                raise ValueError(f"missing wav for phrase {phrase['id']}")
            wav = args.manifest.parent / phrase["wav"]
            aligned = analyze(phrase, wav, model, vocab, alphabet)
            aligned["wav"] = relative_path(wav, args.output.parent)
            result.append(aligned)
            print(f"{phrase['id']}: {aligned['greedy']}", flush=True)
        write_json(args.output, result)
    except (ValueError, OSError, sf.LibsndfileError) as exc:
        parser.exit(1, f"align: {exc}\n")


if __name__ == "__main__":
    main()
