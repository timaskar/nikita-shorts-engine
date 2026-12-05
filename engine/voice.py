"""Synthesize a Russian script into portable, per-phrase WAVs with Mat-TTS v2."""
import argparse
import importlib.util
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile

import numpy as np
import soundfile as sf

from voice_io import model_root, read_phrases, relative_path, write_json

REPO = "matreek/mat-tts-v2"
REVISION = "0a5d8bd3cd4585dffb8acfc9102999bfaebe7355"
FILES = ["onnx/infer_onnx.py", "ncm_tts/__init__.py", "ncm_tts/phonemizer.py",
         "weights/voice_prior_gmm.npz", "onnx/stage2_prefix.onnx", "onnx/stage2_blocks.onnx",
         "onnx/stage2_aux.npz", "onnx/cfm_cond.onnx", "onnx/cfm_step.onnx", "onnx/vocos.onnx"]


def load_engine(root, threads):
    # This is the upstream inference program at the pinned revision.
    # Hub snapshots use symlinks into a blob store. Import siblings from the snapshot root.
    sys.path.insert(0, str(root))
    spec = importlib.util.spec_from_file_location("mat_tts_infer", root / "onnx/infer_onnx.py")
    engine = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(engine)
    original_frontend = engine.RussianPhonemizer

    class MarkedScript(original_frontend):
        def __init__(self, *args, **kwargs):
            pass  # Fully marked transcripts need only the upstream Avanesov phonemizer.

        def phonemize(self, text, strip_existing_stress=False):
            return self.phonemize_stressed(text)

    # Defer RUAccent and its separate models until an unmarked phrase actually needs them.
    engine.RussianPhonemizer = MarkedScript
    try:
        synth = engine.NCMv31OnnxSynthesizer(root / "onnx", voice_prior=root / "weights/voice_prior_gmm.npz",
                                            num_threads=threads)
    finally:
        engine.RussianPhonemizer = original_frontend
    return synth, original_frontend, engine.SAMPLE_RATE


def trim_edges(samples, sample_rate):
    samples = np.asarray(samples, dtype=np.float32).reshape(-1)
    if not len(samples) or not np.isfinite(samples).all():
        raise ValueError("model returned empty or invalid audio")
    n = max(1, round(0.005 * sample_rate))
    frames = np.pad(samples, (0, (-len(samples)) % n)).reshape(-1, n)
    energy = np.sqrt(np.mean(frames**2, axis=1))
    active = np.flatnonzero(energy > max(.0009, float(energy.max()) * .015))
    if not len(active):
        raise ValueError("model returned silence")
    left = max(0, active[0] * n - round(.045 * sample_rate))
    right = min(len(samples), (active[-1] + 1) * n + round(.065 * sample_rate))
    audio = samples[left:right].copy()
    fade = min(round(.01 * sample_rate), len(audio) // 2)
    if fade:
        audio[:fade] *= np.linspace(0, 1, fade)
        audio[-fade:] *= np.linspace(1, 0, fade)
    return audio * (.85 / np.abs(audio).max())


def auto_text(phrase):
    text = phrase["text"]
    cursor = 0
    pieces = []
    for word in phrase.get("words", []):
        display = word["text"] if isinstance(word, dict) else word
        term = re.search(r"[\w]+(?:[-‑][\w]+)*(?:[+%])?", display)
        if not term:
            raise ValueError(f"invalid display word in phrase {phrase['id']}: {display!r}")
        match = re.search(r"(?<!\w)" + re.escape(term[0]) + r"(?!\w)", text[cursor:], re.I)
        if match is None:
            raise ValueError(f"{display!r} is missing or out of order in phrase {phrase['id']}")
        start, end = cursor + match.start(), cursor + match.end()
        pieces.append(text[cursor:start])
        pieces.append(word.get("spoken", text[start:end]) if isinstance(word, dict) else text[start:end])
        cursor = end
    return "".join(pieces) + text[cursor:]


def render(args):
    phrases = read_phrases(args.script)
    root = model_root(args.model_dir, REPO, REVISION, FILES)
    synth, frontend_type, sr = load_engine(root, args.threads)
    marked, automatic = synth.phonemizer, None
    target = args.output.resolve()
    target.mkdir(parents=True, exist_ok=True)
    takes = Path(tempfile.mkdtemp(prefix="takes-", dir=target))
    manifest = []
    try:
        for index, phrase in enumerate(phrases, 1):
            text = phrase.get("pronunciation")
            if text is not None:
                if not isinstance(text, str) or not text.strip():
                    raise ValueError(f"empty pronunciation for phrase {phrase['id']}")
                synth.phonemizer = marked
            else:
                text = auto_text(phrase)
                if automatic is None:
                    automatic = frontend_type(omograph_model_size="turbo3.1", device="cpu",
                                              workdir=str(args.accent_dir) if args.accent_dir else None)
                synth.phonemizer = automatic
            if re.search(r"[A-Za-z]", text):
                raise ValueError(f"use Cyrillic spoken or pronunciation for Latin text in phrase {phrase['id']}")
            seed = phrase.get("seed", args.seed + index)
            candidates = phrase.get("candidates", args.candidates)
            if type(seed) is not int or seed < 0 or type(candidates) is not int or candidates < 1:
                raise ValueError(f"invalid seed or candidate count in phrase {phrase['id']}")
            samples, _, _ = synth.synthesize_with_timing(
                text, voice_seed=args.voice_seed, gender=args.gender, novelty=.12,
                style="neutral", n_candidates=candidates, speed=args.speed,
                cfm_steps=16, seed=seed,
            )
            wav = takes / f"{index:02}.wav"
            audio = trim_edges(samples, sr)
            sf.write(wav, audio, sr, subtype="PCM_24")
            manifest.append({**phrase, "wav": relative_path(wav, target)})
            print(f"{phrase['id']}: {len(audio)/sr:.3f}s", flush=True)
        write_json(target / "manifest.json", manifest)
    except BaseException:
        shutil.rmtree(takes)
        raise
    print(target / "manifest.json")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("script", type=Path)
    parser.add_argument("output", type=Path, help="directory for WAVs and manifest.json")
    parser.add_argument("--model-dir", type=Path, help="local Mat-TTS checkout containing onnx/")
    parser.add_argument("--accent-dir", type=Path, help="RUAccent data directory for automatic stress")
    parser.add_argument("--voice-seed", type=int, default=7007)
    parser.add_argument("--gender", choices=("male", "female", "any"), default="male")
    parser.add_argument("--seed", type=int, default=128)
    parser.add_argument("--speed", type=float, default=1.05)
    parser.add_argument("--threads", type=int, default=min(6, os.cpu_count() or 1))
    parser.add_argument("--candidates", type=int, default=5)
    args = parser.parse_args()
    if not (args.speed > 0 and np.isfinite(args.speed) and args.candidates > 0 and args.threads > 0):
        parser.error("speed, candidates and threads must be positive")
    try:
        render(args)
    except (ValueError, OSError) as exc:
        parser.exit(1, f"voice: {exc}\n")


if __name__ == "__main__":
    main()
