"""Generate the eight original UHD explanatory figures used in the Gaia episode."""
import json
import math
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

BASE = Path(__file__).resolve().parent
OUT = BASE / "assets" / "diagrams"
FONT = BASE.parents[1] / "edit/assets/fonts/montserrat.ttf"
CREAM, RED, MUTED, GRID = "#fff0d6", "#f1684b", "#d0b4a9", "#785452"
ORIGIN = 162

@lru_cache(maxsize=160)
def font(size, weight):
    face = ImageFont.truetype(str(FONT), round(size * 2))
    if hasattr(face, "get_variation_axes"):
        try:
            axes = face.get_variation_axes()
            face.set_variation_by_axes([weight if a["name"] == b"Weight" else a["default"] for a in axes])
        except OSError:
            pass
    return face

def coords(points):
    return [(round(x*2), round(y*2)) for x,y in points]

class Figure:
    def __init__(self, title):
        self.image = Image.new("RGBA", (3840,2160), (0,0,0,0))
        self.d = ImageDraw.Draw(self.image)
        self.line([(ORIGIN,165),(ORIGIN+54,165)], RED, 5)
        
        self.text(ORIGIN,218,title,60,CREAM,750)

    def text(self,x,y,s,size=29,color=CREAM,weight=550,anchor="lt"):
        self.d.text((round(2*x),round(2*y)),s,font=font(size,weight),fill=color,anchor=anchor,stroke_width=0)

    def line(self,points,color=CREAM,w=3):
        self.d.line(coords(points),fill=color,width=round(2*w),joint="curve")

    def dot(self,x,y,r,color=CREAM,outline=None,w=2):
        self.d.ellipse((round(2*(x-r)),round(2*(y-r)),round(2*(x+r)),round(2*(y+r))),fill=color,outline=outline,width=w*2)

    def ring(self,x,y,rx,ry,color=GRID,w=2):
        self.d.ellipse((round(2*(x-rx)),round(2*(y-ry)),round(2*(x+rx)),round(2*(y+ry))),outline=color,width=round(w*2))

    def dash(self,a,b,color=GRID,width=2,step=12):
        dx,dy=b[0]-a[0],b[1]-a[1]
        dist=math.hypot(dx,dy)
        for t in range(0,int(dist),step*2):
            end=min(t+step,dist)
            self.line([(a[0]+dx*t/dist,a[1]+dy*t/dist),(a[0]+dx*end/dist,a[1]+dy*end/dist)],color,width)

    def arrow(self,a,b,color=CREAM,w=3):
        self.line([a,b],color,w)
        t=math.atan2(b[1]-a[1],b[0]-a[0])
        self.line([(b[0]-16*math.cos(t-.45),b[1]-16*math.sin(t-.45)),b,
                   (b[0]-16*math.cos(t+.45),b[1]-16*math.sin(t+.45))],color,w)

    def cross(self,x,y,r,color):
        self.line([(x-r,y),(x+r,y)],color,2)
        self.line([(x,y-r),(x,y+r)],color,2)

    def star(self,x,y,r=14):
        self.dot(x,y,r*.54,CREAM)
        self.line([(x-r,y),(x+r,y)],CREAM,2)
        self.line([(x,y-r),(x,y+r)],CREAM,2)

def timeline():
    f=Figure("Когда телескоп увидел этот свет")
    x0,x1,y=225,1642,552
    def position(month): return x0+(x1-x0)*month/149.0
    f.line([(x0,y),(x1,y)],GRID,4)
    for m in range(6,149,12):
        x=position(m); f.line([(x,y-8),(x,y+8)],GRID,2)
    f.line([(x0,y),(position(66),y)],RED,13)
    for x,label,desc,above,anchor in [
        (x0,"ИЮЛЬ 2014","Первые данные",False,"l"),
        (position(66),"ЯНВАРЬ 2020","Конец выборки DR4",True,"m"),
        (position(126),"ЯНВАРЬ 2025","Конец наблюдений",False,"m"),
        (x1,"ДЕКАБРЬ 2026","Публикация DR4",True,"m")]:
        end=y-86 if above else y+84
        f.line([(x,y),(x,end)],MUTED,2)
        f.dot(x,y,9,CREAM)
        f.text(x,end-54 if above else end+12,label,28,CREAM,760,anchor+"t")
        f.text(x,end-17 if above else end+53,desc,24,MUTED,520,anchor+"t")
    f.text((x0+position(66))/2,y+24,"66 месяцев",23,RED,660,"mt")
    return f

def scan():
    f=Figure("Два направления, одна камера")
    cx,cy=915,728
    def ray(t,r): return cx+r*math.cos(math.radians(t)),cy+r*math.sin(math.radians(t))
    for angle,label in [(-143.25,"Поле зрения 1"),(-36.75,"Поле зрения 2")]:
        pts=[ray(angle-3,586),ray(angle+3,586),(cx,cy)]
        f.d.polygon(coords(pts),fill="#643430")
        f.line([ray(angle,590),(cx,cy)],RED,3)
        sx,sy=ray(angle,560);f.star(sx,sy,19)
        f.text(sx,sy-54,label,28,CREAM,600,"mb")
    arc=[ray(float(a),175) for a in np.linspace(-143.25,-36.75,100)]
    f.line(arc,MUTED,3)
    f.text(cx,cy-211,"106,5°",49,CREAM,720,"mb")
    f.ring(cx,cy,34,16,CREAM,3);f.dot(cx,cy,6,RED)
    f.line([(cx+40,cy),(cx+148,cy)],GRID,2); f.text(cx+158,cy,"Камера «Гайи»",26,MUTED,550,"lm")
    return f

def parallax():
    f=Figure("Как измеряют глубину")
    a,b,p=(486,716),(1372,716),(929,490)
    f.ring(929,716,443,45,GRID,2);f.dot(929,716,18,RED)
    f.text(929,761,"Солнце",25,MUTED,600,"mt")
    for start,color in [(a,RED),(b,CREAM)]:
        end=(p[0]+(p[0]-start[0])*0.72,p[1]+(p[1]-start[1])*0.72)
        f.line([start,p],color,4);f.dash(p,end,color,2,9);f.cross(*end,11,color)
        f.dot(*start,10,color)
    f.star(*p,20);f.text(p[0]+35,p[1]+3,"Близкая звезда",26,CREAM,620,"lm")
    f.text(928,329,"Далёкий фон",25,MUTED,560,"mt")
    for x,y in [(550,345),(700,365),(900,378),(1070,352),(1390,343)]: f.star(x,y,6)
    f.text(a[0],765,"Первая точка",26,CREAM,580,"mt");f.text(b[0],765,"Через полгода",26,CREAM,580,"mt")
    return f

def motion():
    f=Figure("Два движения в одном следе")
    for y in [435,540,645,750]:f.dash((235,y),(1655,y),GRID,1,6)
    start=(295,690); end=(1570,470)
    f.arrow(start,end,MUTED,2)
    pts=[]
    for t in np.linspace(0,1,625):
        a=t*7.5*math.pi
        pts.append((295+1275*t+89*math.sin(a),690-220*t-74*math.cos(a)))
    f.line(pts,RED,5)
    for x,y in pts[::34]: f.dot(x,y,4.2,CREAM)
    f.text(310,355,"Годовой параллакс",30,CREAM,650)
    f.line([(560,403),(600,421),(654,526)],MUTED,2)
    f.text(1245,714,"Собственное движение",26,MUTED,550)
    f.line([(1332,690),(1395,658),(1430,498)],MUTED,2)
    return f

def spectrum():
    f=Figure("Скорость записана в свете")
    xa,xb=570,1642
    for row,name,shift in [(430,"Эталон",0),(595,"Свет звезды",62)]:
        f.text(228,row,name,32,CREAM,660,"lm")
        for i in range(109):
            t=i/108
            col=tuple(int(a+(b-a)*t) for a,b in zip((148,159,189),(233,126,82)))
            x=xa+(xb-xa)*t
            f.d.rectangle((int(x*2),int((row-32)*2),int((x+10)*2),int((row+32)*2)),fill=col)
        for pos,width in [(160,4),(326,9),(539,5),(702,10),(733,4),(899,5)]:
            x=xa+pos+shift;f.line([(x,row-32),(x,row+32)],"#2e1b24",width)
    for pos in [326,702]:
        f.dash((xa+pos,467),(xa+pos+62,555),MUTED,2,5)
    f.arrow((xa,728),(xb,728),MUTED,2)
    f.text(xa,758,"Короткие волны",23,MUTED,560)
    f.text(xb,758,"Длинные волны",23,MUTED,560,"rt")
    f.text(1000,510,"Сдвиг к красному",23,CREAM,580,"mm")
    return f

def coverage():
    f=Figure("Какие данные есть в каталоге")
    xa,xb=775,1674
    for y,n,label,caption in [(385,2.8,"Обработанные источники","2,8 млрд"),
                                (541,2.0,"Основная таблица","≈ 2 млрд"),
                                (697,.085,"С лучевой скоростью","85 млн")]:
        f.text(220,y,label,32,CREAM,620,"lm")
        f.line([(xa,y+34),(xb,y+34)],GRID,2)
        f.line([(xa,y+34),(xa+(xb-xa)*n/2.8,y+34)],RED,14)
        f.text(xa,y-5,caption,39,CREAM,760,"lb")
    return f

def binary():
    f=Figure("Как взвесить невидимого соседа")
    cx,cy=937,561
    f.ring(cx,cy,507,154,MUTED,3);f.ring(cx,cy,119,36,RED,3)
    theta=math.radians(22)
    s=(cx+507*math.cos(theta),cy+154*math.sin(theta))
    h=(cx-119*math.cos(theta),cy-36*math.sin(theta))
    f.dash(h,s,GRID,2,8);f.cross(cx,cy,10,CREAM)
    f.star(*s,22);f.dot(*h,13,"#160d16",RED,3)
    f.line([h,(h[0]-55,484),(h[0]-230,484)],RED,2);f.text(h[0]-245,484,"Компаньон",30,RED,660,"rm")
    f.line([s,(s[0]+64,cy+100)],MUTED,2);f.text(s[0]+75,cy+115,"Видимая",27,CREAM,640,"mt")
    f.text(s[0]+75,cy+149,"звезда",27,CREAM,640,"mt")
    f.line([(cx,cy+13),(cx,677)],MUTED,2);f.text(cx,724,"Общий центр масс",25,MUTED,550,"mt")
    return f

def eclipse():
    f=Figure("Что прячет средняя яркость")
    xa,xb,y=302,1654,451
    f.arrow((xa,740),(xb,740),MUTED,2);f.arrow((xa,740),(xa,358),MUTED,2)
    f.text(xa+16,357,"Ярче",22,MUTED,550);f.text(xb,758,"Время",22,MUTED,550,"rt")
    def curve(t):
        dip=sum(depth*math.exp(-((t-c)/.023)**2) for c,depth in [(.15,196),(.35,89),(.55,196),(.75,89),(.95,196)])
        return (xa+(xb-xa)*t,y+dip)
    pts=[curve(t) for t in np.linspace(0,1,800)]
    f.line(pts,RED,4)
    for t in np.linspace(0.018,.988,56):f.dot(*curve(t),3.7,CREAM)
    mean_y=sum(p[1] for p in pts)/len(pts)
    f.dash((xa,mean_y),(xb,mean_y),MUTED,2,8)
    f.text(xa+460,mean_y+21,"Средняя яркость",25,MUTED,600,"rt")
    f.text(907,675,"Главный минимум",24,CREAM,600,"mt")
    f.line([(913,665),(977,634),(1026,634)],MUTED,2)
    return f

FIGURES = [
    (timeline,3,.54,"Наблюдения и публикация"),(scan,6,.17,"Две линии зрения"),
    (parallax,13,.48,"Орбитальный параллакс"),(motion,18,.48,"Годовой и поступательный ход"),
    (spectrum,21,.14,"Смещение спектральных линий"),(coverage,28,.50,"Охват каталога DR4"),
    (binary,33,.43,"Орбиты вокруг центра масс"),(eclipse,37,.21,"Кривая блеска затменной двойной"),
]
if __name__ == "__main__":
    from PIL import ImageCms
    OUT.mkdir(parents=True,exist_ok=True)
    profile=ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    index=[]
    for chapter,(draw,phrase,at,label) in enumerate(FIGURES,1):
        figure=draw(); uid=f"{chapter:02}"
        figure.image.save(OUT/(uid+"-overlay.png"),icc_profile=profile,compress_level=4)
        index.append(dict(id=uid,chapter=chapter,file=uid+"-overlay.png",line=phrase,phrase=phrase,at=at,detail=[.50,.50],label=label))
    (OUT/"index.json").write_text(json.dumps(index,ensure_ascii=False,indent=2)+"\n")
