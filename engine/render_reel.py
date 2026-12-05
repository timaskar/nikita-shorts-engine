"""Render a stand-alone short from a declarative, project-relative editing timeline."""
import argparse
import json
import math
import os
import subprocess
import sys
import tempfile
from bisect import bisect_right
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageOps

# Use the same Montserrat font, lettering, optical shading and motion as the reference edit.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "edit"))
import render as style

FPS, W, H = style.FPS, style.W, style.H
RATE = 48000
TYPES = {"clip", "intertitle", "dossier", "cta"}


def require(test, message):
    if not test:
        raise ValueError(message)


def number(value, where):
    require(type(value) in (float, int) and math.isfinite(value), f"{where} must be a finite number")
    return float(value)


def text_field(value, where):
    require(isinstance(value, str) and value.strip(), f"{where} must contain text")
    return value


def check_keys(obj, allowed, where):
    require(isinstance(obj, dict), f"{where} must be an object")
    extra = obj.keys() - set(allowed)
    require(not extra, f"Unrecognized fields in {where}: {', '.join(sorted(extra))}")


def read_json(path):
    with path.open(encoding="utf-8") as file:
        return json.load(file)


@lru_cache(maxsize=256)
def inspect_media(path):
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,duration:format=duration",
         "-of", "json", str(path)], capture_output=True, text=True,
    )
    require(result.returncode == 0, f"Cannot read media {path}: {result.stderr.strip()}")
    info = json.loads(result.stdout)
    return {s["codec_type"]: float(s.get("duration") or info["format"].get("duration") or 0)
            for s in info["streams"]}


def image_file(path):
    try:
        with Image.open(path) as im:
            im.verify()
    except OSError:
        return False
    return True


def load_project(path):
    spec = read_json(path)
    check_keys(spec, ("version", "scenes", "words", "audio", "watermark"), "project")
    require(type(spec.get("version")) is int and spec["version"] == 1, "Project version must be 1")
    inputs = {path.resolve()}

    def asset(value, where):
        raw = Path(text_field(value, where))
        require(not raw.is_absolute(), f"{where}: use a path relative to the project JSON")
        source = (path.parent / raw).resolve()
        require(source.is_file(), f"{where}: missing file {source}")
        inputs.add(source)
        return source

    watermark = None
    if "watermark" in spec:
        watermark = asset(spec["watermark"], "watermark")
        require(image_file(watermark), "watermark must be an image")

    scenes = spec.get("scenes")
    require(isinstance(scenes, list) and scenes, "The project needs at least one scene")
    length, last_frame = 0., 0
    specialized = {
        "clip": {"src", "in", "focus"},
        "cta": {"src", "in", "focus", "cards"},
        "dossier": {"src", "in", "focus", "mask", "first", "name", "role", "rank"},
        "intertitle": {"title", "subtitle"},
    }
    for i, scene in enumerate(scenes, 1):
        where = f"scene {i}"
        require(isinstance(scene, dict) and scene.get("type") in TYPES,
                f"{where}: type must be clip, dossier, intertitle or cta")
        kind = scene["type"]
        check_keys(scene, specialized[kind] | {"type", "duration", "captions", "accent_words"}, where)
        duration = number(scene.get("duration"), where + ".duration")
        require(duration > 0, f"{where}: duration must be positive")
        length += duration
        end_frame = round(length * FPS)
        require(end_frame > last_frame, f"{where}: duration produces zero output frames")
        scene["start_frame"], scene["end_frame"] = last_frame, end_frame
        scene["captions"] = scene.get("captions", "top" if kind == "cta" else "bottom")
        require(scene["captions"] in ("top", "bottom", "off"), f"{where}: invalid captions position")
        accent = scene.get("accent_words", [])
        require(isinstance(accent, list) and all(isinstance(s, str) for s in accent),
                f"{where}: accent_words must be a list of words")
        scene["accent_words"] = set(map(token_key, accent))
        if kind == "intertitle":
            text_field(scene.get("title"), where + ".title")
            if "subtitle" in scene:
                text_field(scene["subtitle"], where + ".subtitle")
        else:
            src = scene["src"] = asset(scene.get("src"), where + ".src")
            focus = scene.get("focus", [.5, .5])
            require(isinstance(focus, list) and len(focus) == 2 and
                    all(0 <= number(v, where + ".focus") <= 1 for v in focus),
                    f"{where}: focus must be [x, y] between 0 and 1")
            scene["focus"] = tuple(focus)
            scene["in"] = number(scene.get("in", 0), where + ".in")
            require(scene["in"] >= 0, f"{where}: negative source offset")
            scene["still"] = image_file(src)
            if scene["still"]:
                require(scene["in"] == 0, f"{where}: still images have no source offset")
            else:
                media = inspect_media(src)
                require("video" in media, f"{where}: {src.name} contains no video")
                require(scene["in"] + (end_frame - last_frame) / FPS <= media["video"] + .025,
                        f"{where}: selected interval exceeds {src.name} duration ({media['video']:.3f}s)")
        if kind == "dossier":
            for key in ["name", "first", "role"]:
                if key == "name" or key in scene:
                    text_field(scene.get(key), where + "." + key)
            if "rank" in scene:
                require(type(scene["rank"]) is int and scene["rank"] > 0, f"{where}: rank must be a positive integer")
            if "mask" in scene:
                scene["mask"] = asset(scene["mask"], where + ".mask")
                require(image_file(scene["mask"]), f"{where}: mask must be an image")
        if kind == "cta":
            cards = scene.get("cards", [])
            require(isinstance(cards, list), f"{where}: cards must be an array of image paths")
            scene["cards"] = [asset(card, where + ".cards") for card in cards]
            require(all(image_file(card) for card in scene["cards"]), f"{where}: cards must be images")
        last_frame = end_frame

    words = spec.get("words", [])
    if isinstance(words, str):
        words = read_json(asset(words, "words"))
    require(isinstance(words, list), "words must be a timed word list or a JSON filepath")
    previous, seen_phrases, phrase = -1., set(), None
    for i, word in enumerate(words):
        where = f"word {i+1}"
        check_keys(word, ("word", "phrase", "start", "end", "frame"), where)
        text_field(word.get("word"), where + ".word")
        p = word.get("phrase")
        require(type(p) in (str, int) and str(p).strip(), f"{where}: phrase must be a nonempty ID")
        if p != phrase:
            require(p not in seen_phrases, f"{where}: words from a phrase must be consecutive")
            seen_phrases.add(p)
            phrase = p
        start = number(word.get("start"), where + ".start")
        end = number(word.get("end"), where + ".end")
        require(0 <= start < end <= last_frame / FPS + .001 and start >= previous,
                f"{where}: unordered or out-of-range time ({start}–{end})")
        previous = start
        frame = word.get("frame", round(start * FPS))
        require(type(frame) is int and 0 <= frame < last_frame and abs(frame - start*FPS) <= .51,
                f"{where}: frame must be the nearest 30-fps frame to start")
        word["frame"] = frame

    audio = spec.get("audio", {})
    check_keys(audio, ("mix", "speech", "music", "fx", "in", "speech_db", "music_db", "fx_db"), "audio")
    require(bool("mix" in audio) != bool("speech" in audio), "audio needs either a mix or a speech track")
    if "mix" in audio:
        require(set(audio) <= {"mix", "in"}, "A premixed track accepts only mix and in")
    offset = audio["in"] = number(audio.get("in", 0), "audio.in")
    require(offset >= 0, "audio.in must be nonnegative")
    for key in ("mix", "speech", "music", "fx"):
        if key in audio:
            source = audio[key] = asset(audio[key], "audio." + key)
            media = inspect_media(source)
            require("audio" in media and offset < media["audio"], f"audio.{key}: no audio at the requested offset")
            if key in ("mix", "music"):
                require(offset+last_frame/FPS <= media["audio"]+.025,
                        f"audio.{key}: track ends before the picture")
        if key + "_db" in audio:
            number(audio[key + "_db"], "audio." + key + "_db")
            require(key in audio, f"audio.{key}_db has no corresponding track")
    return scenes, words, audio, watermark, inputs


def token_key(word):
    return "".join(ch for ch in word.casefold() if ch.isalnum())


@lru_cache(maxsize=32)
def load_image(path):
    with Image.open(path) as im:
        return ImageOps.exif_transpose(im).convert("RGBA")


def full_frame(image, focus):
    return ImageOps.fit(image, (W, H), method=style.RESAMPLE, centering=focus)


class Source:
    """Sequential FFmpeg decoding respects variable frame rate, rotation and the source time base."""

    def __init__(self, scene):
        self.still = self.process = None
        if scene["type"] == "intertitle":
            self.still = style.paper("intertitle-texture")
        elif scene["still"]:
            self.still = full_frame(load_image(scene["src"]).convert("RGB"), scene["focus"])
        else:
            x, y = scene["focus"]
            filters = (f"fps={FPS},scale={W}:{H}:force_original_aspect_ratio=increase,"
                       f"crop={W}:{H}:(iw-ow)*{x}:(ih-oh)*{y},setsar=1,format=rgb24")
            count = scene["end_frame"] - scene["start_frame"]
            self.process = subprocess.Popen(
                ["ffmpeg", "-v", "error", "-nostdin", "-ss", str(scene["in"]), "-i", str(scene["src"]),
                 "-map", "0:v:0", "-an", "-vf", filters, "-frames:v", str(count),
                 "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"], stdout=subprocess.PIPE,
            )

    def frame(self):
        if self.still is not None:
            return self.still.copy()
        data = self.process.stdout.read(W * H * 3)
        if len(data) != W * H * 3:
            raise ValueError("A source video ended before the selected scene interval")
        return Image.frombytes("RGB", (W, H), data)

    def close(self):
        if self.process is not None:
            self.process.stdout.close()
            if self.process.poll() is None:
                self.process.terminate()
            self.process.wait()


def scaled_png(path, width, max_height):
    original = load_image(path)
    factor = min(style.px(width)/original.width, style.px(max_height)/original.height)
    return original.resize((max(1, round(original.width*factor)), max(1, round(original.height*factor))), style.RESAMPLE)


scaled_png = lru_cache(maxsize=64)(scaled_png)


def caption_pages(words):
    pages, rows, row, line_width, phrase = [], [], [], 0., None
    f = style.font(style.px(42), 830)
    gap = f.getlength(" ")/style.S
    for word in words:
        if word["phrase"] != phrase:
            if row:
                rows.append(row)
            if rows:
                pages.append(rows)
            rows, row, line_width, phrase = [], [], 0., word["phrase"]
        value = word["word"].upper()
        width = min(493., f.getlength(value)/style.S)
        if row and line_width + gap + width > 493:
            rows.append(row)
            row, line_width = [], 0.
            if len(rows) == 2:
                pages.append(rows)
                rows = []
        row.append((word, width))
        line_width += width + (gap if len(row) > 1 else 0)
    if row:
        rows.append(row)
    if rows:
        pages.append(rows)
    return pages


def draw_captions(im, scene, frame, pages, starts):
    if not pages or scene["captions"] == "off":
        return
    index = bisect_right(starts, frame)-1
    if index < 0:
        return
    rows = pages[index]
    last = rows[-1][-1][0]
    if frame/FPS >= last["end"]+.20:
        return
    top = 202 if scene["captions"] == "top" else 701
    style.shade(im, top+35, .37)
    gap = style.font(style.px(42), 830).getlength(" ")/style.S
    for row_i, row in enumerate(rows):
        width = sum(w for _, w in row) + gap * (len(row)-1)
        x = style.TEXT_CENTER-width/2
        for word, advance in row:
            age = frame-word["frame"]
            if age < 0:
                break
            progress = style.ease((age+1)/3.)
            y = top + row_i*58 + (1-progress)*5
            value = word["word"].upper()
            block = style.RED if token_key(value) in scene["accent_words"] else None
            sprite = style.fit(value, 42, 830, style.PAPER, block, advance+6)
            style.paste(im, sprite, x-2, y, progress, anchor=0)
            x += advance+gap


def art(im, scene, local, mask):
    kind = scene["type"]
    if kind == "intertitle":
        p = style.ease((local+1)/5)
        title = style.fit(scene["title"].upper(), 115, 900, style.BRIGHT, None, 504)
        style.paste(im, title, 305, 409+(1-p)*11, p, scale=1+(1-p)*.08)
        if scene.get("subtitle"):
            sub = style.fit(scene["subtitle"].upper(), 43, 765, style.PAPER, None, 495)
            style.paste(im, sub, 305, 546, p)
    elif kind == "dossier":
        plate = im.copy() if mask is not None else None
        progress = style.ease((local+1)/6)
        name = style.fit(scene["name"].upper(), 130, 900, style.PAPER, None, 505)
        style.paste(im, name, 305+(1-progress)*17, 290, progress)
        if mask is not None:
            im.paste(plate, (0,0), mask)
        if scene.get("first"):
            style.paste(im, style.fit(scene["first"].upper(), 25, 765, style.PAPER, style.RED, 315), 305, 203, progress)
        if scene.get("rank"):
            style.paste(im, style.lettering("#"+str(scene["rank"]), 30, 860), 555, 182, progress, anchor=1.)
        if scene.get("role"):
            role = style.fit(scene["role"].upper(), 23, 830, style.BLACK, style.PAPER, 495)
            style.paste(im, role, 305, 637, style.ease((local+1)/7))


def draw_brand(im, scene, watermark, local):
    is_cta = scene["type"] == "cta"
    if is_cta and scene["cards"]:
        cards = scene["cards"]
        slot = min(87., 490./len(cards))
        for i, path in enumerate(cards):
            age = local-2*i
            if age < 0:
                break
            p = style.ease((age+1)/7)
            spr = scaled_png(path, slot-4, 87)
            x = 305+(i-(len(cards)-1)/2)*slot
            style.paste(im, spr, x, 621+(1-p)*26, p)
    if watermark:
        spr = scaled_png(watermark, 232 if is_cta else 90, 82 if is_cta else 36)
        if is_cta:
            style.paste(im, spr, 305, 730, style.ease((local+1)/8))
        elif scene["captions"] != "top":
            style.paste(im, spr, 53, 185, .78, anchor=0)
        else:
            style.paste(im, spr, 53, 784, .78, anchor=0)


def audio_args(audio, frames):
    keys = [k for k in ("mix", "speech", "music", "fx") if k in audio]
    args, filters = [], []
    samples = frames * RATE // FPS
    for i, key in enumerate(keys, 1):
        args += ["-ss", str(audio["in"]), "-i", str(audio[key])]
        db = audio.get(key+"_db", {"mix":0, "speech":0, "music":-16, "fx":-8}[key])
        filters.append(f"[{i}:a:0]aresample={RATE},aformat=channel_layouts=stereo,asetpts=PTS-STARTPTS,"
                       f"volume={db}dB,apad,atrim=end_sample={samples}[{key}]")
    if keys == ["mix"]:
        return args, ";".join(filters), "[mix]"
    voice = "speech"
    if "music" in keys:
        filters += ["[speech]asplit=2[voice][detector]",
                    "[music][detector]sidechaincompress=threshold=0.055:ratio=2:attack=18:release=230[bed]"]
        voice = "voice"
    buses = [voice] + (["bed"] if "music" in keys else []) + (["fx"] if "fx" in keys else [])
    joined = "".join(f"[{k}]" for k in buses)
    filters.append(f"{joined}amix=inputs={len(buses)}:normalize=0,"
                   f"alimiter=limit=0.86:level=0:latency=1,apad,atrim=end_sample={samples}[out]")
    return args, ";".join(filters), "[out]"


def render(path, output):
    scenes, words, audio, watermark, inputs = load_project(path)
    require(output.resolve() not in inputs, "Output would overwrite a project input")
    require(output.suffix.lower() == ".mp4", "Output filename must end with .mp4")
    frames = scenes[-1]["end_frame"]
    track_args, filters, bus = audio_args(audio, frames)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        stage = Path(temp)/"render.mp4"
        command = ["ffmpeg","-v","error","-nostdin","-y","-f","rawvideo","-pix_fmt","rgb24",
                   "-s",f"{W}x{H}","-r",str(FPS),"-i","pipe:0",*track_args,"-filter_complex",filters,
                   "-map","0:v:0","-map",bus,"-vf","scale=out_color_matrix=bt709:out_range=tv,format=yuv420p",
                   "-c:v","libx264","-preset","veryfast","-crf","17","-colorspace","bt709",
                   "-color_primaries","bt709","-color_trc","bt709","-c:a","aac","-b:a","224k",
                   "-ar",str(RATE),"-movflags","+faststart",str(stage)]
        with subprocess.Popen(command, stdin=subprocess.PIPE) as encoder:
            try:
                for scene in scenes:
                    start, end = scene["start_frame"], scene["end_frame"]
                    active = [w for w in words if w["frame"] < end and w["end"] > start/FPS]
                    pages = caption_pages(active)
                    starts = [page[0][0][0]["frame"] for page in pages]
                    mask = None
                    if scene.get("mask"):
                        with Image.open(scene["mask"]) as raw:
                            layer = raw.convert("L")
                            if "A" in raw.getbands() and raw.getchannel("A").getextrema() != (255, 255):
                                layer = raw.getchannel("A")
                            mask = full_frame(layer, scene["focus"])
                    source = Source(scene)
                    try:
                        for frame in range(start, end):
                            im = source.frame()
                            art(im, scene, frame-start, mask)
                            draw_captions(im, scene, frame, pages, starts)
                            draw_brand(im, scene, watermark, frame-start)
                            encoder.stdin.write(style.apply_halftone(im, frame).tobytes())
                    finally:
                        source.close()
            except BaseException:
                encoder.kill()
                raise
            finally:
                encoder.stdin.close()
            if encoder.wait() != 0:
                raise RuntimeError("FFmpeg could not finish the MP4")
        os.replace(stage, output)
    return frames


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        frames = render(args.project.resolve(), args.output.resolve())
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        parser.exit(2, f"Render failed: {error}\n")
    print(f"{args.output}: {frames} frames, {frames/FPS:.3f} s, {W}×{H}, {FPS} fps")


if __name__ == "__main__":
    main()
