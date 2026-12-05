"""Rebuild the Russian-language 30 fps master from the editable picture and audio layers."""
import argparse
import math
import json
from bisect import bisect_right
import subprocess
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont
from portrait_stack import draw_cta_stack

HERE = Path(__file__).resolve().parent
ASSETS = HERE / "assets"
FPS = 30
EDIT = json.loads((HERE / "timeline.json").read_text())
FRAMES = EDIT["frame_count"]
OUTPUT_ANCHORS, SOURCE_ANCHORS = zip(*EDIT["anchors"])
SAFE_LEFT, SAFE_RIGHT = 52, 558
TEXT_CENTER = (SAFE_LEFT + SAFE_RIGHT)/2
SAFE_TOP, SAFE_BOTTOM = 180, 825
W, H = 1080, 1920
S = W / 720
PAPER = (222, 216, 211)
RED = (177, 59, 41)
BRIGHT = (197, 66, 44)
BLACK = (21, 17, 18)
RESAMPLE = Image.Resampling.LANCZOS
cv2.setNumThreads(3)


def px(n):
    return round(n * S)


def clamp(n, low=0., high=1.):
    return max(low, min(n, high))


def ease(x):
    return 1 - (1 - clamp(x)) ** 3


@lru_cache(maxsize=240)
def font(size, weight):
    f = ImageFont.truetype(str(ASSETS / "fonts/montserrat.ttf"), size)
    f.set_variation_by_axes([weight])
    return f


@lru_cache(maxsize=640)
def lettering(value, size, weight=850, color=PAPER, bg=None, tracking=0):
    """Render a tightly cropped line with optical tracking and optional solid backing."""
    f = font(px(size), weight)
    if tracking:
        pieces = list(value)
        advances = [f.getlength(ch) + px(tracking) for ch in pieces]
        advance = sum(advances) - px(tracking)
    else:
        pieces, advances = [value], [f.getlength(value)]
        advance = advances[0]
    _, y0, _, y1 = f.getbbox(value, anchor="ls")
    pad_x = px(10) if bg else 2
    pad_y = px(4) if bg else 2
    im = Image.new("RGBA", (max(1, math.ceil(advance)+pad_x*2), max(1, y1-y0+pad_y*2)), bg if bg else (0,0,0,0))
    d = ImageDraw.Draw(im)
    x = pad_x
    for part, dx in zip(pieces, advances):
        d.text((round(x), pad_y-y0), part, font=f, anchor="ls", fill=color)
        x += dx
    if size >= 36:
        pix=np.array(im)
        noise=np.random.default_rng(sum(value.encode("utf-8"))).normal(0,2.4,pix.shape[:2]).astype(np.int16)
        pix[:,:,:3]=np.clip(pix[:,:,:3].astype(np.int16)+noise[:,:,None],0,255)
        im=Image.fromarray(pix)
    return im


@lru_cache(maxsize=500)
def fit(value, size, weight, color=PAPER, bg=None, maximum=660, tracking=0):
    im = lettering(value, size, weight, color, bg, tracking)
    if im.width > px(maximum):
        ratio = px(maximum)/im.width
        im = im.resize((px(maximum), max(1,round(im.height*ratio))),RESAMPLE)
    return im


def paste(im, spr, x, y, opacity=1., anchor=.5, scale=1.):
    if opacity <= .005:
        return
    if scale != 1.:
        spr=spr.resize((max(1,round(spr.width*scale)),max(1,round(spr.height*scale))),Image.Resampling.BICUBIC)
    alpha=spr.getchannel("A")
    if opacity < .997:
        alpha=alpha.point(lambda p:round(p*clamp(opacity)))
    im.paste(spr,(px(x)-round(spr.width*anchor),px(y)),alpha)


def punch_warp(im,zoom,center=(360,555),dx=0.,dy=0.):
    a=np.asarray(im)
    mat=cv2.getRotationMatrix2D((px(center[0]),px(center[1])),0,zoom)
    mat[:,2] += [px(dx),px(dy)]
    return Image.fromarray(cv2.warpAffine(a,mat,(W,H),flags=cv2.INTER_LINEAR,borderMode=cv2.BORDER_REPLICATE))


@lru_cache(maxsize=1)
def midtone_lut():
    axis=np.arange(256,dtype=np.float32)/255
    return np.uint8(np.rint(255*axis**.915))


def lift_midtones(im):
    return Image.fromarray(cv2.LUT(np.asarray(im),midtone_lut()))


@lru_cache(maxsize=64)
def ink_glow(value,size,weight,maximum):
    ink=fit(value,size,weight,BRIGHT,None,maximum)
    padding=px(26)
    alpha=Image.new("L",(ink.width+2*padding,ink.height+2*padding))
    alpha.paste(ink.getchannel("A"),(padding,padding))
    glow=Image.new("RGBA",alpha.size,(206,47,24))
    glow.putalpha(alpha.filter(ImageFilter.GaussianBlur(px(12))).point(lambda v:v*.35))
    return glow


@lru_cache(maxsize=2)
def paper(key):
    return Image.open(ASSETS/f"cards/{key}.jpg").convert("RGB").resize((W,H),RESAMPLE)


@lru_cache(maxsize=1)
def print_grain():
    rng=np.random.default_rng(38)
    tile=rng.normal(0,2.1,(H+83,W+97)).round().astype(np.int8)
    return tile


def animated_grain(im,n):
    x=(n*31)%97
    y=(n*17)%83
    grain=print_grain()[y:y+H,x:x+W]
    return Image.fromarray(cv2.add(np.asarray(im),cv2.merge([grain,grain,grain]),dtype=cv2.CV_8U))


class Video:
    def __init__(self,path):
        self.cap=cv2.VideoCapture(str(path))
        if not self.cap.isOpened():
            raise FileNotFoundError(path)
        self.next=0

    def get(self,n):
        if self.next!=n:
            self.cap.set(cv2.CAP_PROP_POS_FRAMES,n)
        ok,fr=self.cap.read()
        if not ok:
            raise RuntimeError(f"Missing video frame {n}")
        self.next=n+1
        return Image.fromarray(cv2.resize(cv2.cvtColor(fr,cv2.COLOR_BGR2RGB),(W,H),interpolation=cv2.INTER_CUBIC))


@dataclass(frozen=True)
class Card:
    key:str
    first:str
    last:str
    role:str
    rank:int
    start:int
    end:int
    surname_start:int
    surname_y:int
    surname_size:int
    surname_width:int
    tag_y:int


CARDS=(
    Card("levy","ДЖОШУА","ЛЕВИ","ЭКС-СОВЕТНИК СЕНАТА",5,208,309,227,233,193,652,150),
    Card("brown","УОЛТЕР","БРАУН","ЗАЩИТА ПО ЭКОНОМИЧЕСКИМ ДЕЛАМ",4,407,486,420,241,140,614,150),
    Card("fischman","ХАРРИС","ФИШМАН","ЭКС-ФЕДЕРАЛЬНЫЙ ПРОКУРОР",3,529,623,542,245,143,668,158),
    Card("reisner","ЛОРИН","РАЙЗНЕР","ЭКС-ЗАМГЛАВЫ ПОДРАЗДЕЛЕНИЯ SEC",2,747,865,763,267,134,658,164),
    Card("haag","МЕЛИНДА","ХААГ","ЭКС-ФЕДЕРАЛЬНЫЙ ПРОКУРОР",1,972,1100,998,203,159,500,151),
)


@lru_cache(maxsize=5)
def card_art(key):
    plate=Image.open(ASSETS/f"cards/{key}-plate.jpg").convert("RGB").resize((W,H),RESAMPLE)
    head=Image.open(ASSETS/f"cards/{key}-mask.png").convert("L").resize((W,H),Image.Resampling.BICUBIC)
    return plate,head


@lru_cache(maxsize=1)
def picture_track():
    samples=json.loads((HERE/"camera.json").read_text())
    return {row["n"]:row for rows in samples.values() for row in rows}


# Short eased camera punches use the measured transients of the downloaded score.
MUSIC_HITS=(10.971,12.702,15.591,17.031,20.205,24.411,27.129,32.031,34.047,35.202,38.667,41.553,42.708)


def beat_size(t):
    for hit in MUSIC_HITS:
        age=t-hit
        if -.07<=age<.26:
            return .014*(ease((age+.07)/.07) if age<0 else (1-clamp(age/.26))**2)
    return 0.


def tracked_camera(im,n):
    point=picture_track()[n]
    z=point["scale"]
    shot=np.float32([[z,0,point["dx"]*S],[0,z,point["dy"]*S]])
    beat=beat_size(n/FPS)
    shot*=1+beat
    shot[0,2]-=W*.50*beat
    shot[1,2]-=H*.37*beat
    return Image.fromarray(cv2.warpAffine(np.asarray(im),shot,(W,H),flags=cv2.INTER_LINEAR,borderMode=cv2.BORDER_REFLECT_101))


def surname_hit(im,n,c):
    age=n-c.surname_start
    intro=n-c.start
    glow=(.23,.09)[intro] if 0<=intro<2 else 0
    if 0<=age<11:
        # A fine expanding lens ring, not an opaque disk, crosses the type and portrait.
        strength=clamp(1-age/11)
        radius=px((55+48*age)*(1-.018*age))
        cx,cy=px(360),px(min(c.surname_y+67,331))
        arr=np.array(im)
        ring=arr.copy()
        cv2.circle(ring,(cx,cy),radius,(227,214,177),max(1,px(1.7)),cv2.LINE_AA)
        arr=cv2.addWeighted(arr,1-.75*strength,ring,.75*strength,0)
        if age<8:
            deviation=px((4.2,3.8,3.35,2.7,2.2,1.4,.8,.35)[age])
            if deviation:
                for channel,offset in ((0,deviation),(2,-deviation)):
                    arr[:,:,channel]=cv2.warpAffine(arr[:,:,channel],np.float32([[1,0,offset],[0,1,0]]),(W,H),
                                                     flags=cv2.INTER_LINEAR,borderMode=cv2.BORDER_REFLECT_101)
        im=Image.fromarray(arr)
        glow=max(glow,(.32,.15,.035)[age] if age<3 else 0)
    if glow:
        im=Image.blend(im,Image.new("RGB",(W,H),(233,224,211)),glow)
    return im


def draw_card(c,n,frame):
    plate,head=card_art(c.key)
    im=plate.copy()
    # The source camera is retimed to the voice. The name layers appear on the
    # actual first/surname onsets, independently of the size of the source jump.
    pid={"levy":4,"brown":7,"fischman":9,"reisner":13,"haag":16}[c.key]
    first_index=1 if pid==16 else 0
    age=frame-speech()[pid][first_index+1]["frame"]
    p=ease((age+1)/3.4) if age>=0 else 0.
    if p:
        name=fit(c.last,c.surname_size,900,PAPER,None,min(c.surname_width,546))
        travel=(-19 if c.rank%2 else 19)*(1-p)
        paste(im,name,345+travel,c.surname_y+(1-p)*6,p,scale=1+(1-p)*.045)
        im.paste(plate,(0,0),head)
    im=lift_midtones(tracked_camera(im,n))
    name=fit(c.first,26,720,PAPER,RED,330,4.0)
    first_age=frame-speech()[pid][first_index]["frame"]
    if pid==16:
        word_row(im,16,R(0,2,207,25,STRIP,720,330,344),frame)
    elif first_age>=0:
        q=ease((first_age+1)/3.5)
        paste(im,name,344-(1-q)*25,207,q)
    # Exposure changes remain in the image. These two HUD labels stay above the face.
    q=ease((n-c.start+1)/5)
    paste(im,lettering("УРОВЕНЬ УГРОЗЫ",12,680,PAPER,None,1),53,185,q,0)
    draw=ImageDraw.Draw(im)
    for i in range(5):
        x=px(55+i*22)
        draw.rectangle((x,px(206),x+px(18),px(212)),fill=RED if i<6-c.rank else (65,57,57))
    paste(im,lettering("#"+str(c.rank),37,900),624,182,q,1)
    role=fit(c.role,23,840,BLACK,PAPER,495)
    q=ease((age-9)/4)
    if q:
        role_y={"levy":665,"brown":709,"fischman":647,"reisner":662,"haag":703}[c.key]
        paste(im,role,TEXT_CENTER,role_y+(1-q)*7,q)
    return surname_hit(im,n,c)


@lru_cache(maxsize=1)
def speech():
    data={}
    for w in json.loads((HERE/"words.json").read_text()):
        data.setdefault(w["phrase"],[]).append(w)
    return data


# All positions are in the 720x1280 design space. The left-shifted caption
# column clears the Reels reaction controls even near the bottom of the safe area.
# Rows contain source word indices. No text is released by an independent timer.
PLAIN, STRIP, RED_INK = 0,1,2


@dataclass(frozen=True)
class Row:
    begin:int
    end:int
    y:int
    size:int
    style:int=PLAIN
    weight:int=865
    width:int=497
    center:int=305


def R(begin,end,y,size,style=PLAIN,weight=865,width=497,center=305):
    return Row(begin,end,y,size,style,weight,width,center)


# One accent strip, a large word, and short two-line captions follow the reference.
LAYOUT={
    1:[R(0,3,643,58),R(3,5,721,59,STRIP)],
    2:[R(0,2,601,52),R(2,4,671,62,STRIP),R(4,7,752,42)],
    3:[R(0,2,599,42),R(2,3,663,75,RED_INK,900),R(3,4,752,46)],
    5:[R(0,3,705,33,weight=695),R(3,4,751,37,STRIP,770)],
    6:[R(0,3,700,34,weight=695),R(3,5,748,36,weight=730)],
    8:[R(0,4,750,31,weight=710),R(4,7,789,33,weight=750)],
    10:[R(0,2,705,37,weight=720),R(2,3,752,39,STRIP,760)],
    12:[R(0,4,704,36,weight=700),R(4,5,752,38,STRIP,780)],

    18:[R(0,1,600,43),R(1,2,668,62),R(2,3,746,60,STRIP)],
    19:[R(0,2,654,52),R(2,3,728,68,STRIP)],
}
ACCENT_WORDS={6:{4},8:{3,6},14:{8},17:{3,4},20:{2,5,9}}


@lru_cache(maxsize=256)
def row_pieces(pid,row):
    words=speech()[pid][row.begin:row.end]
    if not words:
        return []
    size=row.size
    gap=lambda f:f.getlength(" ")
    while True:
        f=font(px(size),row.weight)
        lengths=[f.getlength(w["word"].upper()) for w in words]
        total=sum(lengths)+gap(f)*(len(words)-1)
        if total<=px(row.width-14) or size<=18:
            break
        size-=1
    x=row.center-(total/S)/2
    pieces=[]
    for index,(w,advance) in enumerate(zip(words,lengths)):
        value=w["word"].upper()
        red=row.style==STRIP or (row.begin+index in ACCENT_WORDS.get(pid,set()))
        pix=lettering(value,size,row.weight,BRIGHT if row.style==RED_INK else PAPER)
        pixels_to_top=f.getbbox(value,anchor="ls")[1]/S
        pieces.append((w["frame"],value,x,advance/S,pix,red,size,pixels_to_top))
        x+=(advance+gap(f))/S
    return pieces


def word_row(im,pid,row,frame,opacity=1.):
    for onset,value,x,advance,spr,red,size,pixels_to_top in row_pieces(pid,row):
        age=frame-onset
        if age<0:
            continue
        a=ease((age+1)/3.2)
        y=row.y+(1-a)*5
        x=x-(1-a)*(9 if row.style!=PLAIN else 5)
        if red:
            # Join adjoining words on the same block as they are spoken.
            is_bar=row.style==STRIP
            left=4 if not is_bar else 7
            right=4 if not is_bar else 7
            rect=Image.new("RGBA",(px(advance+left+right),px(size*.86+8)),RED)
            paste(im,rect,x-left,y-4,a*opacity,0)
        top=y+size*.74+pixels_to_top-1
        if row.style==RED_INK:
            glow=ink_glow(value,size,row.weight,row.width)
            paste(im,glow,x-27,top-26,a*opacity,0)
        if pid==3 and row.style==RED_INK and age<4:
            delta=(5,4,2,1)[age]
            for dx,col in ((-delta,(34,133,156)),(delta,(205,65,41))):
                ghost=lettering(value,size,row.weight,col)
                paste(im,ghost,x+dx-1,top,a*opacity*(4-age)/5,0)
        paste(im,spr,x-1,top,a*opacity,0)


@lru_cache(maxsize=12)
def optical_shade(y,strength):
    yy=np.linspace(0,1280,H)
    val=strength*np.exp(-((yy-y)/134)**2)
    return Image.fromarray(np.uint8(np.repeat((val*255)[:,None],W,axis=1)))


def shade(im,y,strength=.34):
    im.paste((12,8,9),(0,0,W,H),optical_shade(y,strength))


@lru_cache(maxsize=8)
def reframe_alpha(scale,left,top):
    yy,xx=np.mgrid[0:H,0:W].astype(np.float32)
    xx=xx/S
    yy=yy/S
    distance=np.minimum.reduce([xx-left,left+720*scale-xx,yy-top,top+1280*scale-yy])
    edge=np.clip(distance/35,0,1)
    exposure=.50+.37*np.exp(-np.maximum(-distance,0)/58)
    return (edge*edge*(3-2*edge))[:,:,None],exposure[:,:,None]


def reframe(im,scale,left,top):
    # A defocused, low-exposure edge extension preserves the archival palette
    # around the inset. The top section contains no repeated or mirrored faces.
    frame=np.asarray(im)
    matrix=np.float32([[scale,0,px(left)],[0,scale,px(top)]])
    fit_frame=cv2.warpAffine(frame,matrix,(W,H),flags=cv2.INTER_LINEAR,borderMode=cv2.BORDER_REPLICATE)
    small=cv2.resize(fit_frame,(54,96),interpolation=cv2.INTER_AREA)
    diffuse=cv2.GaussianBlur(small,(0,0),3.7)
    alpha,exposure=reframe_alpha(scale,left,top)
    plate=cv2.resize(diffuse,(W,H),interpolation=cv2.INTER_LINEAR)*exposure
    plate+=np.float32([3,1,1])
    return Image.fromarray(np.uint8(np.clip(fit_frame*alpha+plate*(1-alpha),0,255)))


def intertitle(pid,frame,source):
    im=paper("intertitle-texture").copy()
    words=speech()[pid]
    if pid==11:
        # The number lands with "двадцати". The unit lands with "процессов".
        if frame<words[1]["frame"]:
            word_row(im,pid,R(0,1,482,71),frame)
        else:
            age=frame-words[1]["frame"]
            anim=ease((age+1)/3)
            scale=1.095-.095*anim
            paste(im,ink_glow("20+",276,900,508),305,401,anim,scale=scale)
            paste(im,fit("20+",276,900,BRIGHT,None,508),305,427,anim,scale=scale)
            word_row(im,pid,R(2,3,673,61),frame)
    else:
        word_row(im,pid,R(0,3,349,45),frame)
        word_row(im,pid,R(3,4,449,70,RED_INK,900),frame)
        word_row(im,pid,R(4,5,553,99,RED_INK,900),frame)
        word_row(im,pid,R(5,7,694,37,STRIP),frame)
    age=source-(623 if pid==11 else 865)
    im=punch_warp(im,1+.044*age/FPS,center=(305,573))
    if age in (0,1):
        im=Image.blend(im,Image.new("RGB",(W,H),(229,218,206)),(.39,.29)[age])
    return animated_grain(im,frame)


def draw_fast_sequence(im,frame,n):
    if n<1274:
        shade(im,253,.47)
        for row in (R(0,3,205,36),R(3,6,267,37)):
            word_row(im,20,row,frame)
        for start,end,who in [(1201,1215,"ХАРРИС ФИШМАН"),(1215,1227,"ЛОРИН РАЙЗНЕР"),(1227,1239,"МЕЛИНДА ХААГ"),(1239,1251,"ДЖОШУА ЛЕВИ"),(1251,1274,"УОЛТЕР БРАУН")]:
            if start<=n<end:
                paste(im,fit(who,18,680,PAPER,None,460,2),TEXT_CENTER,792)
                break
    else:
        shade(im,739,.38)
        word_row(im,20,R(6,8,641,49),frame)
        word_row(im,20,R(8,10,721,66,STRIP),frame)


@lru_cache(maxsize=1)
def finishing_maps():
    yy,xx=np.mgrid[0:480,0:270].astype(np.float32)
    xx*=720/270
    yy*=1280/480
    edge=((xx-350)/455)**2+((yy-580)/790)**2
    light=np.clip(1.13-.61*edge,.33,1)
    rgb=np.array([[12,6,6],[37,19,17],[83,51,43],[150,109,91],[221,180,158]],np.float32)
    axis=[0,50,112,182,255]
    tone=np.uint8(np.stack([np.interp(np.arange(256),axis,c) for c in rgb.T],axis=1))
    return xx,yy,light,tone


def grade_nikita(im,src):
    xx,yy,light,tone=finishing_maps()
    # Protect the moving face from the low-key burgundy treatment on the surroundings.
    points=((0,354,553),(25,354,542),(59,359,493),
            (60,255,477),(71,186,486),(80,163,487),(91,180,486),
            (100,204,486),(111,300,490),(121,269,485),(131,225,487),
            (141,208,486),(151,192,482),(161,159,499),(170,164,488))
    times,cx,cy=zip(*points)
    x=np.interp(src,times,cx)
    y=np.interp(src,times,cy)
    face=np.exp(-(((xx-x)/147)**2+((yy-y)/216)**2)*1.75).astype(np.float32)
    exposure=cv2.resize(.20+.65*light,(W,H))[:,:,None]
    protection=cv2.resize(.07+.87*face,(W,H))[:,:,None]
    arr=np.asarray(im)
    y8=cv2.cvtColor(arr,cv2.COLOR_RGB2GRAY)
    sepia=tone[y8]
    toned=cv2.addWeighted(arr,.42,sepia,.58,0)*exposure
    neutral=cv2.LUT(arr,midtone_lut())
    return Image.fromarray(np.uint8(toned*(1-protection)+neutral*protection))


def red_wipe(im,age):
    if age==0:
        return paper("wipe-paper").copy()
    middle=(34.5,258.5,395,469.5,506.5,521.5,521)
    if age<1 or age>len(middle):
        return im
    center=middle[age-1]
    top=center+.209*640
    bottom=center-.209*640
    edge=Image.new("L",(W,H),0)
    draw=ImageDraw.Draw(edge)
    draw.polygon([(px(top-20),0),(W,0),(W,H),(px(bottom-20),H)],fill=255)
    sheet=paper("wipe-paper").copy()
    cream=(190,186,181) if age==1 else (232,227,222)
    ImageDraw.Draw(sheet).polygon([(px(top-20),0),(px(top+20),0),(px(bottom+20),H),(px(bottom-20),H)],fill=cream)
    return Image.composite(sheet,im,edge)


@lru_cache(maxsize=1)
def brand_type():
    return (lettering("NIKITA.SHORTS",41,760,(215,201,196),tracking=4.0),
            lettering("@nikita.shorts",25,510,(173,155,148),tracking=1.1))


def draw_brand(im,age,x=305,y=732,scale=.77):
    if age<0:
        return
    name,handle=brand_type()
    p=ease((age+1)/10)
    paste(im,name,x,y+5*(1-p),p,scale=scale)
    widths=(35,102,156,196,221,240,248,252,254)
    half=widths[min(age,8)]*scale/2
    color=(164,60,49)
    stroke=Image.new("RGBA",(max(1,px(half*2)),max(1,px(3.5*scale))),color)
    paste(im,stroke,x,y+49*scale,p)
    if age>=6:
        q=ease((age-5)/10)
        paste(im,handle,x,y+71*scale+3*(1-q),q,scale=scale)


def cta(vid,n):
    words=speech()[21]
    first=EDIT["cta_frame"]
    local=n-first
    # Both live shots are sampled at natural speed around the first call to action.
    # After the source cut, choose a continuous second excerpt of the requisite length.
    event=words[5]["frame"]-first
    if local < event:
        src=max(0,min(59,round(local*59/max(1,event-1))))
    else:
        src=60+round((local-event)*min(1.0,193/max(1,FRAMES-first-event-1)))
    im=grade_nikita(vid.get(src),src)
    im=red_wipe(im,local)
    if n<words[5]["frame"]:
        shade(im,737,.51)
        for row in (R(0,2,704,51),R(2,5,774,49,STRIP)):
            word_row(im,21,row,n)
    else:
        shade(im,255,.62)
        if n<words[9]["frame"]:
            word_row(im,21,R(5,7,194,59,STRIP),n)
            word_row(im,21,R(7,9,270,41),n)
        else:
            # Compact the already-spoken first action above the second one.
            # Keeping both above the sunglasses leaves the author's eyes and mouth clear.
            word_row(im,21,R(5,9,182,27),n)
            word_row(im,21,R(9,12,224,43),n)
            word_row(im,21,R(12,15,279,45,STRIP),n)
        age=local-event
        draw_cta_stack(im,age-5,ASSETS/"cards",center_x=305,center_y=670,scale=.51)
        draw_brand(im,age-24)
    return im


class Timeline:
    def __init__(self):
        self.inserts=Video(ASSETS/"video/inserts.mp4")
        self.recap=Video(ASSETS/"video/recap.mp4")
        self.nikita=Video(ASSETS/"video/nikita-cta-v2.mp4")
        self.starts=[ws[0]["frame"] for ws in speech().values()]

    def frame(self,frame):
        if frame>=EDIT["cta_frame"]:
            return cta(self.nikita,frame)
        pid=max(1,bisect_right(self.starts,frame))
        n=int(np.interp(frame,OUTPUT_ANCHORS,SOURCE_ANCHORS)+.0001)
        if n in (208,209):
            im=Image.open(ASSETS/f"cards/whip-{n}.jpg").convert("RGB").resize((W,H),RESAMPLE)
        elif 623<=n<672 or 865<=n<972:
            return intertitle(11 if n<672 else 15,frame,n)
        else:
            card=next((c for c in CARDS if c.start<=n<c.end),None)
            if card:
                im=draw_card(card,n,frame)
            else:
                im=self.recap.get(n-1203) if 1203<=n<1274 else self.inserts.get(min(n,1332))
                beat=beat_size(n/FPS)
                if beat>0:
                    im=punch_warp(im,1+beat,center=(360,440))
                if 54<=n<208:
                    im=reframe(im,.801,43.,181.)
                elif n<54:
                    im=lift_midtones(reframe(im,.94,14.,66.))
            if n<54 and n>=8:
                paste(im,fit("ЦЕЛЬ: ГЛАВА NVIDIA" if n<31 else "НЕ ТА ЦЕЛЬ",15,720,PAPER,RED if n>=31 else None,230,1.1),352,596)
            if 58<=n<200:
                count=min(5,1+(n-54)//8)
                paste(im,fit(f"В КАДРЕ  {count}/5",15,670,PAPER,None,280,1.8),TEXT_CENTER,551)
        if pid==20:
            draw_fast_sequence(im,frame,n)
        elif pid==14:
            shade(im,739,.39)
            if frame < speech()[14][4]["frame"]:
                rows=(R(0,2,704,35,weight=710),R(2,4,753,35,weight=745))
            else:
                rows=(R(4,7,704,32,weight=720),R(7,9,753,36,weight=750))
            for row in rows:
                word_row(im,14,row,frame)
        elif pid==17:
            shade(im,738,.39)
            for row in (R(0,3,746,31,weight=710),R(3,5,790,33,weight=740)):
                word_row(im,17,row,frame)
        elif pid in LAYOUT:
            shade(im,713,.38)
            for row in LAYOUT[pid]:
                word_row(im,pid,row,frame)
        return im


def render(outfile):
    timeline=Timeline()
    cmd=["ffmpeg","-v","error","-y","-f","rawvideo","-pix_fmt","rgb24","-s",f"{W}x{H}","-r",str(FPS),"-i","-",
         "-i",str(ASSETS/"audio/reel-mix.flac"),"-map","0:v","-map","1:a","-c:v","libx264","-preset","fast","-crf","17",
         "-pix_fmt","yuv420p","-vf","scale=in_range=full:out_range=tv:out_color_matrix=bt709,setsar=1","-colorspace","bt709",
         "-color_primaries","bt709","-color_trc","bt709","-c:a","aac","-b:a","256k","-movflags","+faststart",
         "-metadata","title=Пять юристов за спиной Дженсена Хуанга — nikita.shorts",str(outfile)]
    with subprocess.Popen(cmd,stdin=subprocess.PIPE) as encoder:
        for i in range(FRAMES):
            encoder.stdin.write(timeline.frame(i).tobytes())
        encoder.stdin.close()
        if encoder.wait():
            raise RuntimeError("The encoder did not finish.")


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("output",nargs="?",type=Path,default=HERE.parent/"nikita-shorts-huang-ru-v2.mp4")
    parser.add_argument("--frame",type=int)
    args=parser.parse_args()
    if args.frame is None:
        render(args.output)
    else:
        Timeline().frame(args.frame).save(args.output)
