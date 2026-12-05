"""Frame-accurate archive montage for the opening oath and photographic dossiers."""
import importlib.util
import json
import math
import subprocess
import sys
from functools import lru_cache
from pathlib import Path

import cv2 as cv
import numpy as np
from PIL import Image, ImageDraw

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"edit"))
import render_youtube as wide

W,H,S=3840,2160,3
PAPER=(232,222,210)
RUST=(180,64,46)
BRIGHT=(224,78,50)
SOURCES=ROOT/"edit/assets/video"
MARKS=((545,144),(730,157),(880,204),(1025,209),(1225,217))


@lru_cache(maxsize=1)
def bank_index():
    return json.loads((SOURCES/"hearing-detail-4k.json").read_text())


@lru_cache(maxsize=2)
def source(cap):
    return wide.Bank(SOURCES/(cap+".mp4"))


def rgb_at(index):
    val=bank_index().get(str(index))
    if val is not None:
        return source("hearing-detail-4k").read(val)
    return cv.resize(source("hearing-wide").read(index),(W,H),interpolation=cv.INTER_LANCZOS4)


@lru_cache(maxsize=1)
def hero():
    # Keyed on the actual held oath frame. This contour only occludes title glyphs.
    rgb=rgb_at(190)
    small=cv.resize(rgb,(1280,720),interpolation=cv.INTER_AREA)
    outline=np.int32([(434,185),(438,175),(439,118),(442,103),(448,105),(449,98),(455,96),(460,101),
        (465,97),(474,100),(478,132),(484,131),(490,137),(475,161),(465,185),(470,195),
        (488,206),(513,188),(557,183),(572,174),(570,161),(566,148),(568,129),(567,110),
        (571,92),(579,75),(595,65),(611,61),(631,64),(649,78),(654,96),(653,129),
        (645,151),(646,167),(656,178),(691,192),(715,203),(725,221),(735,333),(728,395),
        (718,466),(707,486),(697,521),(682,535),(657,539),(651,523),(651,537),(521,521),
        (501,497),(494,452),(491,396),(482,367),(467,355),(458,336),(446,314),(439,289),
        (432,254),(428,224),(429,198)])
    shape=np.zeros((720,1280),np.uint8)
    cv.fillPoly(shape,[outline],255)
    kernel=np.ones((7,7),np.uint8)
    sure=cv.erode(shape,kernel)
    allow=cv.dilate(shape,kernel)
    seed=np.where(allow>0,cv.GC_PR_BGD,cv.GC_BGD).astype(np.uint8)
    seed[shape>0]=cv.GC_PR_FGD
    seed[sure>0]=cv.GC_FGD
    cv.grabCut(cv.cvtColor(small,cv.COLOR_RGB2BGR),seed,None,np.zeros((1,65)),np.zeros((1,65)),3,cv.GC_INIT_WITH_MASK)
    matte=np.uint8(np.isin(seed,(cv.GC_FGD,cv.GC_PR_FGD)))*255
    return rgb,cv.resize(matte,(W,H),interpolation=cv.INTER_CUBIC)


def crop(rgb,z,cx,cy):
    if z<=1.00001:
        return rgb
    h,w=rgb.shape[:2]
    dx=(1-1/z)*w;dy=(1-1/z)*h
    x=int(np.clip(cx*w-(w-dx)/2,0,dx)); y=int(np.clip(cy*h-(h-dy)/2,0,dy))
    return cv.resize(rgb[y:y+round(h/z),x:x+round(w/z)],(w,h),interpolation=cv.INTER_CUBIC)


@lru_cache(maxsize=1)
def warmth():
    lut=np.empty((1,256,3),np.uint8)
    n=np.arange(256)
    for k,(g,b) in enumerate(((1.04,-3),(1.01,-3),(.985,-4))):
        lut[0,:,k]=np.uint8(np.clip(n*g+b,0,255))
    return lut


def frame_text(im,s,x,y,size,weight=850,col=PAPER,bg=None,width=1128):
    wide.text(im,s,x,y,size,weight,col,width,bg)


def crop_word(value):
    return value.upper().strip(' ,.—:;!?«»')


def render_hook_frame(n,words,stop):
    t=n/30
    f={crop_word(w.get("word",w.get("text"))):w["frame"] for w in words}
    key=lambda w,default: f.get(w,round(default*30))
    shift=key("КОГДА",1.82)
    first=key("ДЖЕНСЕН",2.04)
    hand=key("РУКУ",3.65)
    behind=key("ЗА",4.35)
    row=key("ЦЕЛЫЙ",5.86)
    roster=key("СПИСКЕ",7.36)
    only=key("ОДНО",8.60)
    flash=None; matte=None
    if n<shift:
        source_frame=min(55,n)
        rgb=rgb_at(source_frame)
        z=1.08+.07*min(1,n/38)
        rgb=crop(rgb,z,.55,.44)
    elif n<first:
        rgb=rgb_at(min(170,134+n-shift))
    elif n<behind:
        rgb,matte=hero()
        z=1.04+.045*min(1,max(0,n-first)/43)
        rgb=crop(rgb,z,.46,.38)
        matte=crop(matte,z,.46,.38)
        flash=first
    elif n<roster:
        rgb=rgb_at(195+n-behind)
        flash=behind if n<row else row
    else:
        rgb=rgb_at(2065+min(57,n-roster))
        z=1.04+.11*max(0,min(1,(n-roster)/55))
        rgb=crop(rgb,z,.45,.5)
        flash=only
    base=wide.full_camera(cv.LUT(rgb,warmth()))
    im=base.copy()
    d=ImageDraw.Draw(im)
    def rule(x,y,w,h,fill=RUST):
        d.rectangle((round(x*S),round(y*S),round((x+w)*S),round((y+h)*S)),fill=fill)
    if n<shift:
        if n>=key("ОСТАНОВИМ",.22):
            frame_text(im,"ОСТАНОВИМ",62,430,77,870)
        if n>=key("ЗАПИСЬ",.93):
            frame_text(im,"ЗАПИСЬ",57,509,109,900,PAPER,RUST)
    elif n<first:
        frame_text(im,"В ТОТ МИГ",66,526,89)
    elif n<behind:
        frame_text(im,"ДЖЕНСЕН",63,62,54,850,PAPER,RUST)
        if n>=key("ХУАНГ",2.72):
            word=wide.lettering("ХУАНГ",197,880,PAPER)
            word=word.resize((round(548*S),round(112*S)),Image.Resampling.LANCZOS)
            wide.paste(im,word,44,140,1,0)
        im.paste(base,(0,0),Image.fromarray(matte))
        if n>=hand:
            # Measured location of the raised hand in the source shot.
            x=460/1280;y=144/720
            cx=.46;cy=.38
            x0=max(0,min(1-1/z,cx-.5/z));y0=max(0,min(1-1/z,cy-.5/z))
            X=(x-x0)*z*1280;Y=(y-y0)*z*720
            dd=ImageDraw.Draw(im)
            for sx in (-1,1):
                for sy in (-1,1):
                    a,b=X+sx*29,Y+sy*42
                    dd.line([((a-sx*12)*S,b*S),(a*S,b*S),(a*S,(b-sy*12)*S)],fill=BRIGHT,width=6)
    elif n<roster:
        for i,(x,y) in enumerate(MARKS):
            if n<behind+i*3:continue
            age=n-behind-i*3
            extra=max(0,5-age)
            d.rectangle(((x-31-extra)*S,(y-39-extra)*S,(x+31+extra)*S,(y+45+extra)*S),outline=BRIGHT,width=11)
            frame_text(im,("03","02","01","05","04")[i],x-13,y+47,16,850,PAPER,RUST,width=32)
        phrase="ЗА ЕГО СПИНОЙ" if n<row else "ЦЕЛЫЙ РЯД"
        frame_text(im,phrase,61,512,81,880)
        if row<=n and n>=key("ЛЮДЕЙ",6.53):
            frame_text(im,"ЛЮДЕЙ",63,598,61,850,PAPER,RUST)
    else:
        if n<only:
            frame_text(im,"В СПИСКЕ",62,454,71)
            if n>=key("СВИДЕТЕЛЕЙ",7.56):
                frame_text(im,"СВИДЕТЕЛЕЙ",63,542,82,880)
        else:
            frame_text(im,"ОДНО",60,394,104,880,PAPER)
            if n>=key("ИМЯ",8.92):
                frame_text(im,"ИМЯ",58,501,130,900,PAPER,RUST)
    if flash is not None and 0<=n-flash<=2:
        # A three-frame local chromatic edge, not a flash of the entire screen.
        arr=np.array(im);band=arr[int(.72*H):int(.80*H)].copy()
        displacement=(7,3,1)[n-flash];band[:,:,0]=np.roll(band[:,:,0],displacement,axis=1)
        arr[int(.72*H):int(.80*H)]=band;im=Image.fromarray(arr)
    frame_text(im,"@nikita.shorts",1071,44,22,650,(208,202,195),width=165)
    return wide.print_screen(im,n)


def hook_clip(dest,words,count,encoder):
    cmd=["ffmpeg","-v","error","-y","-f","rawvideo","-pix_fmt","rgb24","-s","3840x2160",
         "-r","30","-i","pipe:0","-an","-vf","scale=out_color_matrix=bt709:out_range=tv,format=yuv420p",
         "-color_primaries","bt709","-colorspace","bt709","-color_trc","bt709",*encoder,
         "-movflags","+faststart",str(dest)]
    proc=subprocess.Popen(cmd,stdin=subprocess.PIPE)
    try:
        for n in range(count):
            proc.stdin.write(render_hook_frame(n,words,count).tobytes())
        proc.stdin.close()
        if proc.wait():raise RuntimeError("Could not encode the opening archive scene")
    finally:
        if proc.poll() is None:proc.kill();proc.wait()


@lru_cache(maxsize=5)
def hearing_portrait(filename, maskname, box):
    # The complete committee photograph remains opaque. Only the moving type
    # crosses this archival mask, so adjacent jackets and shoulders stay intact.
    plate=Image.open(filename).convert("RGB")
    mask=Image.open(maskname).convert("L")
    left,top,right,bottom=box
    eye_x=(left+right)*.5
    eye_y=top+(bottom-top)*.43
    iw,ih=plate.size
    crop_w=2.92*(right-left)
    crop_h=crop_w*720/(1280-wide.PHOTO_LEFT)
    x=max(0,min(iw-crop_w,eye_x-crop_w*.55))
    y=max(0,min(ih-crop_h,eye_y-crop_h*.30))
    region=(x,y,x+crop_w,y+crop_h)
    pad=21
    size=(W-wide.px(wide.PHOTO_LEFT)+pad,H+pad)
    photo=plate.resize(size,Image.Resampling.LANCZOS,region)
    alpha=mask.resize(size,Image.Resampling.BICUBIC,region)
    edge=wide.PHOTO_LEFT+(left-x)/crop_w*(1280-wide.PHOTO_LEFT)
    return photo,alpha,edge


def dossier_frame(record,n):
    from PIL import ImageChops
    key=record["person"]
    c=wide.PEOPLE[key]
    folder=Path(__file__).parent/"assets"
    photo,alpha,edge=hearing_portrait(str(record["file"]),str(folder/record["mask"]),tuple(record["face_bbox"]))
    shift=min(18,round(n*.17))
    panel=W-wide.px(wide.PHOTO_LEFT)
    region=(shift//2,shift,panel+shift//2,H+shift)
    print_area=photo.crop(region)
    mask=alpha.crop(region)
    im=wide.field().copy()
    im.paste(print_area,(wide.px(wide.PHOTO_LEFT),0))
    draw=ImageDraw.Draw(im)
    wide.rect(draw,(wide.PHOTO_LEFT-2,0,wide.PHOTO_LEFT,720),RUST)
    frame_text(im,c.first,66,182,57,850,PAPER,RUST)
    if n>2:
        x=56-9*math.exp(-(n-3)/3)
        layer=wide.panorama_name(key)
        width=int(wide.px(max(760,min(1045,edge+19-x))))
        layer=layer.resize((width,layer.height),Image.Resampling.LANCZOS)
        ink=layer.getchannel("A")
        left,top=wide.px(x),wide.px(265)
        gap=wide.px(wide.PHOTO_LEFT)-left
        if gap<layer.width:
            part=(gap,0,layer.width,layer.height)
            covered=mask.crop((0,top,layer.width-gap,top+layer.height))
            ink.paste(ImageChops.multiply(ink.crop(part),ImageChops.invert(covered)),(gap,0))
        im.paste(layer,(left,top),ink)
    role=record.get("role","")
    if role and n>7:
        import textwrap
        for i,row in enumerate(textwrap.wrap(role.upper(),37)):
            frame_text(im,row,66,512+39*i,31,750,width=640)
    frame_text(im,"@nikita.shorts",1071,44,22,650,(208,202,195),width=165)
    return wide.print_screen(im,n)


def dossier_clip(dest,record,count,encoder):
    """Use the full photograph. A local head matte suppresses only name glyphs."""
    cmd=["ffmpeg","-v","error","-y","-f","rawvideo","-pix_fmt","rgb24","-s","3840x2160",
         "-r","30","-i","pipe:0","-an","-vf","scale=out_color_matrix=bt709:out_range=tv,format=yuv420p",
         "-color_primaries","bt709","-colorspace","bt709","-color_trc","bt709",*encoder,
         "-movflags","+faststart",str(dest)]
    proc=subprocess.Popen(cmd,stdin=subprocess.PIPE)
    try:
        for n in range(count):
            proc.stdin.write(dossier_frame(record,n).tobytes())
        proc.stdin.close()
        if proc.wait():raise RuntimeError("Could not encode the portrait")
    finally:
        if proc.poll() is None:proc.kill();proc.wait()
