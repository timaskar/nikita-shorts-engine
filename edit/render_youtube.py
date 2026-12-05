"""Render the native 16:9 cut of the Huang hearing. Run from any directory."""

import argparse
import json
import os
import subprocess
import tempfile
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageOps

from halftone import apply_halftone
from render import ASSETS, CARDS, HERE, PAPER, RESAMPLE, S as REEL_SCALE, ease
from render import lettering as make_lettering, paste as place_lettering

WIDTH, HEIGHT, FPS, FRAMES = 3840, 2160, 30, 1266
SCALE = WIDTH / 1280
TYPE_RATIO = SCALE / REEL_SCALE
RUST, VERMILION, WHITE = (177, 52, 40), (206, 73, 52), (242, 235, 219)
BLACK = (28, 20, 23)
WORDS = {}
for item in json.loads((HERE / "words.json").read_text(encoding="utf-8")):
    WORDS.setdefault(item["phrase"], []).append(item)
PEOPLE = {card.key: card for card in CARDS}
# Original RGB hearing photographs, framed across the right-hand page.
# Each value gives the left crop, width of the crop, and source eye level.
PHOTO_CROPS = {
    "levy": (0, 675, 435), "brown": (53, 646, 461),
    "fischman": (77, 555, 448), "reisner": (40, 636, 457),
    "haag": (25, 663, 429),
}
PHOTO_LEFT = 737
# The witness bank is an official native 1280x720 feed. The bank frame for
# each shot is independent of the rebuilt Russian narration clock.
WIDE_MARKS = ((545, 144, "03"), (730, 157, "02"), (880, 204, "01"),
              (1025, 209, "05"), (1225, 217, "04"))
SCENES = (("levy", 210, 4), ("brown", 368, 7), ("fischman", 486, 9),
          ("reisner", 669, 13), ("haag", 940, 16))
SURNAMES = {key: WORDS[phrase][-1]["frame"] for key, _, phrase in SCENES}


def px(number):
    return round(number*SCALE)


@lru_cache(maxsize=240)
def lettering(value, size, weight=850, color=PAPER, bg=None, tracking=0):
    # The shared Montserrat rasterizer receives the final 4K pixel size.
    sprite = make_lettering(value,size*TYPE_RATIO,weight,color,bg,tracking*TYPE_RATIO)
    if bg is not None:
        extra = (round(10*(SCALE-REEL_SCALE)),round(4*(SCALE-REEL_SCALE)))
        sprite = ImageOps.expand(sprite,extra,fill=bg)
    return sprite


@lru_cache(maxsize=240)
def fit(value, size, weight, color=PAPER, bg=None, maximum=1150, tracking=0):
    sprite = lettering(value,size,weight,color,bg,tracking)
    if sprite.width <= px(maximum):
        return sprite
    ratio = px(maximum)/sprite.width
    return sprite.resize((px(maximum),max(1,round(sprite.height*ratio))),RESAMPLE)


def paste(im, spr, x, y, opacity=1., anchor=.5):
    place_lettering(im,spr,x*TYPE_RATIO,y*TYPE_RATIO,opacity,anchor)


def rect(draw, box, color):
    draw.rectangle(tuple(px(x) for x in box), fill=color)


def text(im, s, x, y, size, weight=800, color=WHITE, max_width=1150, bg=None,
         opacity=1, anchor=0, tracking=0):
    spr = fit(s, size, weight, color, bg, max_width, tracking)
    paste(im, spr, x, y, opacity, anchor)


def onset(phrase, index):
    return WORDS[phrase][index]["frame"]


def caption(im, n, phrase, layout, x=67, y=518, size=47, line=61, width=1130, color=WHITE):
    """Fixed line breaks prevent earlier words moving when the next word lands."""
    entries = WORDS[phrase]
    draw = ImageDraw.Draw(im)
    for row, (first, last) in enumerate(layout):
        chunk = entries[first:last]
        lit = [word for word in chunk if word["frame"] <= n]
        if not lit:
            continue
        def content(words):
            return " ".join(w["word"].upper() for w in words).strip(" .,—")
        full = content(chunk)
        used = content(lit)
        if not used:
            continue
        # Choose the line size once, from its final words, before animating it.
        line_size = size
        while lettering(full, line_size, 820, WHITE).width > px(width) and line_size > 15:
            line_size -= 1
        age = n - lit[-1]["frame"]
        dy = 1.6 * (1 - ease((age+1)/4))
        text(im, used, x, y+line*row+dy, line_size, 820, color, width)
        if row == 0:
            rect(draw, (x-15, y+2, x-10, y+min(line_size*.71, 34)), VERMILION)


@lru_cache(maxsize=1)
def field():
    src = Image.open(ASSETS / "cards/intertitle-texture.jpg").convert("L")
    gray = np.asarray(src.transpose(Image.Transpose.ROTATE_90).resize((WIDTH, HEIGHT), RESAMPLE),
                      dtype=np.float32)/65
    y = np.arange(HEIGHT,dtype=np.float32)[:,None]
    x = np.arange(WIDTH,dtype=np.float32)[None,:]
    light = np.exp(-((x/WIDTH-.63)**2/.27 + (y/HEIGHT-.39)**2/.63))
    rng = np.random.default_rng(99)
    grain = rng.normal(0, 1.7, gray.shape).astype(np.float32)
    ink = np.stack((16+gray*47+light*31, 12+gray*15+light*6,
                    16+gray*20+light*9), axis=-1)
    return Image.fromarray(np.uint8(np.clip(ink+grain[:,:,None], 0, 255)))


@lru_cache(maxsize=10)
def photograph(key, close=False):
    plate = Image.open(ASSETS / f"cards/4k/{key}-plate.jpg").convert("RGB")
    occluder = Image.open(ASSETS / f"cards/{key}-mask.png").convert("L")
    left, crop_width, eye_y = PHOTO_CROPS[key]
    if close:
        left += crop_width*.085
        crop_width *= .83
    panel_width = WIDTH - px(PHOTO_LEFT)
    scale = panel_width / crop_width
    # Extra room allows a slow drift inside a fixed rectangular print.
    margin = px(10)
    top = eye_y - px(211 if close else 219)/scale
    box = (left-margin/scale, top-margin/scale,
           left+crop_width+margin/scale, top+(HEIGHT+margin)/scale)
    dims = (panel_width+2*margin, HEIGHT+2*margin)
    # Constrain the overscan window to actual pixels at the plate boundary.
    box = (max(0,box[0]),max(0,box[1]),min(occluder.width,box[2]),min(occluder.height,box[3]))
    detail_scale = plate.width / occluder.width
    if plate.height != round(occluder.height*detail_scale):
        raise ValueError(f"{key}: the photograph and letter mask have different aspect ratios")
    picture = plate.resize(dims,RESAMPLE,tuple(v*detail_scale for v in box))
    matte = occluder.resize(dims,Image.Resampling.BICUBIC,box)
    return picture, matte


def mount_photograph(im, key, age, close):
    picture, occluder = photograph(key, close)
    panel_width = WIDTH - px(PHOTO_LEFT)
    progress = min(1.,age/130)
    x = px(3 + 12*progress)
    y = px(3 + 9*progress)
    box = (x,y,x+panel_width,y+HEIGHT)
    im.paste(picture.crop(box),(px(PHOTO_LEFT),0))
    rect(ImageDraw.Draw(im),(PHOTO_LEFT-2,0,PHOTO_LEFT,720),RUST)
    return occluder.crop(box)


def draw_surname(im, key, x, mask):
    # The photograph stays entirely opaque. The matte affects only the alpha
    # of the name glyphs that run into the subject on the photographic page.
    spr = panorama_name(key)
    alpha = spr.getchannel("A")
    left, top = px(x), px(265)
    mat_left = px(PHOTO_LEFT)
    offset = max(0,mat_left-left)
    if offset < spr.width:
        part = (offset,0,spr.width,spr.height)
        window = (left+offset-mat_left,top,left+spr.width-mat_left,top+spr.height)
        ink = ImageChops.multiply(alpha.crop(part),ImageChops.invert(mask.crop(window)))
        alpha.paste(ink,(offset,0))
    im.paste(spr,(left,top),alpha)


@lru_cache(maxsize=5)
def panorama_name(key):
    # The long second line is set directly on the back plane behind the portrait.
    spr = lettering(PEOPLE[key].last, 180, 850, PAPER)
    width = {"levy": 868, "brown": 868, "fischman": 853, "reisner": 862, "haag": 867}[key]
    return spr.resize((px(width), px(126 if len(PEOPLE[key].last) <= 5 else 110)), RESAMPLE)


def dossier(n, key, start, bio=None, recap=False, close=False):
    c = PEOPLE[key]
    im = field().copy()
    delay = n-start
    mask = mount_photograph(im,key,delay,close)
    draw = ImageDraw.Draw(im)
    text(im, "УРОВЕНЬ УГРОЗЫ", 68, 61, 15, 750, PAPER, tracking=1)
    for step in range(5):
        rect(draw, (69+step*30, 90, 92+step*30, 93),
             VERMILION if step < 6-c.rank else (101, 69, 69))
    text(im, f"{c.rank:02d}", 252, 58, 24, 800, VERMILION)
    if n >= SURNAMES[key] or recap:
        age = n-SURNAMES[key] if not recap else delay
        draw_surname(im,key,57-16*(1-ease((age+1)/5)),mask)
    first_on = next(w["frame"] for w in WORDS[next(p for k, _, p in SCENES if k == key)]
                    if w["word"].upper().strip(".,") == c.first)
    if n >= first_on or recap:
        text(im, c.first, 66, 192, 49, 850, WHITE, 560, RUST)
    if not recap and n >= SURNAMES[key]+5:
        text(im, c.role, 69, 437, 15, 750, PAPER, 610, tracking=.55)
    if bio:
        phrase, bounds, size = bio
        caption(im, n, phrase, bounds, y=514, size=size, line=54, width=PHOTO_LEFT-67-18)
    return im


class Bank:
    def __init__(self, path):
        self.cap = cv2.VideoCapture(str(path))
        if not self.cap.isOpened():
            raise ValueError(f"Cannot read {path}")
        self.next = 0

    def read(self, index):
        if self.next != index:
            self.cap.set(cv2.CAP_PROP_POS_FRAMES, index)
        ok, frame = self.cap.read()
        if not ok:
            raise ValueError(f"Missing video frame {index}")
        self.next = index+1
        return cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)


@lru_cache(maxsize=3)
def bank(name):
    return Bank(ASSETS / "video" / (name+".mp4"))


@lru_cache(maxsize=1)
def lower_scrim():
    small = np.zeros((720, 1280), np.uint8)
    y = np.arange(720)[:,None]
    x = np.arange(1280)[None,:]
    alpha = np.clip((y-318)/356, 0, 1)**1.17
    side = .6+.40*np.clip((1280-x)/600, 0, 1)
    small[:] = np.uint8(222*alpha*side)
    return Image.fromarray(small).resize((WIDTH, HEIGHT), Image.Resampling.BILINEAR)


def full_camera(im):
    if im.shape[:2] != (HEIGHT,WIDTH):
        raise ValueError(f"Expected a reconstructed {WIDTH}×{HEIGHT} camera plate, got {im.shape[:2]}")
    full = Image.fromarray(im)
    full.paste(BLACK, (0, 0, WIDTH, HEIGHT), lower_scrim())
    return full


@lru_cache(maxsize=1)
def hearing_indices():
    return json.loads((ASSETS/"video/hearing-detail-4k.json").read_text(encoding="utf-8"))


def native(n, index, phrase, lines, opening=False, markers=False, final=False):
    enhanced_index = hearing_indices()[str(index)]
    im = full_camera(bank("hearing-detail-4k").read(enhanced_index))
    draw = ImageDraw.Draw(im)
    if opening:
        # Four short corners pick out Huang without obscuring his expression.
        x, y, r = 697, 210, 87-10*ease(n/12)
        for sign_x in (-1, 1):
            for sign_y in (-1, 1):
                a, b = x+sign_x*r, y+sign_y*r
                p = [(a-sign_x*19,b),(a,b),(a,b-sign_y*19)]
                draw.line([(px(i),px(j)) for i,j in p], fill=VERMILION, width=px(2.7))
    if markers:
        for i, (x, y, s) in enumerate(WIDE_MARKS):
            age = n-76-3*i
            if age < 0:
                continue
            t = 1-ease((age+1)/6)
            a,b,c,d=x-33-4*t,y-41-4*t,x+33+4*t,y+49+4*t
            draw.rectangle((px(a),px(b),px(c),px(d)), outline=(202,56,41), width=px(3))
            rect(draw, (x-16,d,x+16,d+17), (160,44,36))
            text(im, s, x, d+1, 15, 790, WHITE, anchor=.5)
    y = 520 if len(lines)>1 else 579
    caption(im, n, phrase, lines, y=y, size=56 if final else 51, line=65)
    return im


def intertitle(n, phrase):
    im = field().copy()
    if phrase == 11:
        text(im, "БОЛЬШЕ", 72, 81, 46, 800, WHITE)
        if n >= onset(11,1):
            age = n-onset(11,1)
            spr = numerals()
            paste(im, spr, 60-10*(1-ease((age+1)/6)), 175, 1, 0)
        if n >= onset(11,2):
            text(im, "ПРОЦЕССОВ", 73, 563, 70, 820, WHITE)
    else:
        caption(im,n,15,[(0,3)],x=72,y=79,size=45,width=1128)
        if n >= onset(15,3):
            paste(im, headline("УГОЛОВНЫЙ",1145,136),61,180,1,0)
        if n >= onset(15,4):
            paste(im, headline("ОТДЕЛ",810,141),61,343,1,0)
        if n >= onset(15,5):
            caption(im,n,15,[(5,7)],x=73,y=576,size=45,width=1128)
    return im


@lru_cache(maxsize=2)
def headline(value, width, height):
    src = lettering(value,205,860,VERMILION)
    return src.resize((px(width),px(height)),RESAMPLE)


@lru_cache(maxsize=1)
def numerals():
    s = lettering("20+",390,870,VERMILION)
    return s.resize((px(1125),px(294)),RESAMPLE)


def valley(n):
    if n < 1102:
        # Keep the location sign whole and give this dispatch its own wide spread.
        im = field().copy()
        shot = bank("valley-sign-4k").read(n-1058)
        photo = Image.fromarray(cv2.resize(shot,(px(673),HEIGHT),interpolation=cv2.INTER_LANCZOS4))
        im.paste(photo,(px(607),0))
        rect(ImageDraw.Draw(im),(602,0,607,720),RUST)
        text(im,"ТАМ",67,161,45,800,WHITE)
        if n>=onset(18,1):
            text(im,"КРЕМНИЕВАЯ",63,262,74,850,WHITE,502)
        if n>=onset(18,2):
            text(im,"ДОЛИНА",61,354,104,880,VERMILION,505)
        return im
    shot = bank("valley-pan-4k").read(n-1102)
    im = full_camera(shot)
    caption(im,n,19,[(0,3)],y=90,size=53,color=BLACK)
    return im


def compose(n):
    if n<56:
        im=native(n,n,1,[(0,2),(2,5)],opening=True)
    elif n<210:
        phrase, lines = (2,[(0,4),(4,7)]) if n<135 else (3,[(0,2),(2,4)])
        im=native(n,176+n-56,phrase,lines,markers=True)
    elif n<296:
        im=dossier(n,"levy",210,(5,[(0,3),(3,4)],42))
    elif n<368:
        idx = 512+n-296 if n<329 else (801+n-329 if n<345 else 1041+n-345)
        im=native(n,idx,6,[(0,3),(3,5)])
    elif n<454:
        im=dossier(n,"brown",368,(8,[(0,4),(4,7)],42))
    elif n<486:
        im=native(n,1371+n-454,8,[(0,4),(4,7)])
    elif n<564:
        im=dossier(n,"fischman",486,(10,[(0,2),(2,3)],42))
    elif n<611:
        im=intertitle(n,11)
    elif n<669:
        im=dossier(n,"fischman",611,(12,[(0,3),(3,5)],42),close=True)
    elif n<833:
        im=dossier(n,"reisner",669,(14,[(0,4),(4,7),(7,9)],38))
    elif n<940:
        im=intertitle(n,15)
    elif n<1058:
        im=dossier(n,"haag",940,(17,[(0,3),(3,5)],40))
    elif n<1147:
        im=valley(n)
    elif n<1208:
        names=("fischman","reisner","haag","levy","brown")
        section = min(4,(n-1147)//12)
        im=dossier(n,names[section],1147+section*12,(20,[(0,3),(3,6)],40),recap=True)
    else:
        im=native(n,2065+n-1208,20,[(6,8),(8,10)],final=True)
    return print_screen(im,n)


def print_screen(im, n):
    # Preserve the physical dot pitch at 4K. The 1080px source print screen
    # repeats every 153 px; seven periods line up exactly between the bands.
    stride = 7*153
    for top in range(0,HEIGHT,stride):
        strip = im.crop((0,top,WIDTH,top+1080))
        shaded = apply_halftone(strip,n,.98)
        used = min(stride,HEIGHT-top)
        im.paste(shaded.crop((0,0,WIDTH,used)),(0,top))
    return im


def render(out):
    out.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as temp:
        dest=Path(temp)/"youtube.mp4"
        # Finish the last syllable first. The next utterance starts at 42.228 s.
        filt=("[1:a]atrim=end=42.18,afade=t=out:st=42.158:d=0.022[voice];"
              "[2:a]atrim=end=42.14,afade=t=out:st=42.11:d=0.03[effects];"
              "[voice][effects]amix=inputs=2:normalize=0:duration=longest,"
              "apad=whole_len=2025600,atrim=end_sample=2025600[a]")
        cmd=["ffmpeg","-hide_banner","-loglevel","error","-y","-f","rawvideo","-pix_fmt","rgb24",
             "-s",f"{WIDTH}x{HEIGHT}","-r",str(FPS),"-i","pipe:0","-i",str(ASSETS/"audio/speech.flac"),
             "-i",str(ASSETS/"audio/fx.flac"),"-filter_complex",filt,"-map","0:v","-map","[a]",
             "-vf","scale=out_color_matrix=bt709:out_range=tv,format=yuv420p",
             "-c:v","libx264","-preset","veryfast","-crf","16","-threads","6",
             "-color_primaries","bt709","-colorspace","bt709","-color_trc","bt709",
             "-bsf:v","h264_metadata=colour_primaries=1:transfer_characteristics=1:matrix_coefficients=1:sample_aspect_ratio=1/1",
             "-c:a","aac","-b:a","256k","-ar","48000","-ac","2","-movflags","+faststart",str(dest)]
        proc=subprocess.Popen(cmd,stdin=subprocess.PIPE)
        try:
            for n in range(FRAMES):
                proc.stdin.write(compose(n).tobytes())
                if n%240==0:
                    print(f"{n}/{FRAMES}",flush=True)
            proc.stdin.close()
            if proc.wait():
                raise RuntimeError("ffmpeg failed")
            os.replace(dest,out)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output",type=Path,nargs="?",default=HERE.parent/"nikita-shorts-huang-ru-youtube.mp4")
    render(parser.parse_args().output.resolve())
