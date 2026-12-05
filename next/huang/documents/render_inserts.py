"""Render transparent motion-graphics plates from original congressional documents.

Coordinates for page crops and editorial highlights are measured in PDF points.
Source pixels and the official text remain intact. Needs pdftoppm and Pillow.
"""
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / "assets" / "diagrams"
FONT = HERE.parents[2] / "edit/assets/fonts/montserrat.ttf"
CREAM, RED = "#f8eedc", "#e26849"
D = 2

def typeface(px,weight):
    f=ImageFont.truetype(str(FONT),2*px)
    try:
        f.set_variation_by_axes([weight if a["name"]==b"Weight" else a["default"] for a in f.get_variation_axes()])
    except OSError:
        pass
    return f

def layer():
    return Image.new("RGBA",(3840,2160),(0,0,0,0))

def title(canvas, label, title_line, x, y):
    """Reference-style flat captions, a typographic offset and a short rust rule."""
    d=ImageDraw.Draw(canvas)
    d.rectangle((x*D,y*D,(x+62)*D,(y+4)*D),fill=RED)
    d.text(((x+78)*D,(y+2)*D),label,font=typeface(21,670),anchor="lm",fill=CREAM,
           stroke_width=2,stroke_fill="#3c2326")
    d.text((x*D,(y+32)*D),title_line,font=typeface(46,800),anchor="lt",fill=CREAM,
           stroke_width=3,stroke_fill="#302027")

def source_page(doc,page,cache):
    path=cache/f"{doc}-{page}.png"
    if not path.exists():
        subprocess.run(["pdftoppm","-f",str(page),"-l",str(page),"-r","360","-singlefile","-png",
                        str(HERE/(doc+".pdf")),str(path.with_suffix(""))],check=True)
    with Image.open(path) as im: return im.convert("RGB")

def paper(canvas,doc,page,box,marks,center,width,angle,cache):
    if doc=="toronto-table":
        page_image=Image.open(HERE/"toronto-table.png").convert("RGB")
        factor=5
        excerpt=page_image
    else:
        page_image=source_page(doc,page,cache)
        factor=page_image.width/612
        rect=tuple(round(q*factor) for q in box)
        excerpt=page_image.crop(rect)
    # A gentle warm print tone; the original letter shapes and black redactions survive.
    excerpt=Image.merge("RGB",tuple(excerpt.getchannel(k).point(lambda v,t=t: round(v*t/255)) for k,t in zip("RGB",(252,244,227)))).convert("RGBA")
    emphasis=Image.new("RGBA",excerpt.size,(0,0,0,0))
    mark=ImageDraw.Draw(emphasis)
    for x0,y0,x1,y1 in marks:
        bb=((x0-box[0])*factor,(y0-box[1])*factor,(x1-box[0])*factor,(y1-box[1])*factor)
        mark.rectangle(bb,fill=(229,103,64,76))
        mark.line((bb[0],bb[3],bb[2],bb[3]),fill=(175,58,40,205),width=max(1,round(factor*.55)))
    excerpt=Image.alpha_composite(excerpt,emphasis)
    excerpt=excerpt.resize((width*D,round(width*D*excerpt.height/excerpt.width)),Image.Resampling.LANCZOS)
    card=excerpt.rotate(angle,Image.Resampling.BICUBIC,expand=True)
    x,y=round(center[0]*D-card.width/2),round(center[1]*D-card.height/2)
    shadow=layer();sh=Image.new("RGBA",card.size,(10,6,9,0))
    sh.putalpha(card.getchannel("A").point(lambda v:round(.62*v)))
    shadow.alpha_composite(sh,(x+12*D,y+16*D))
    canvas.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(12*D)))
    canvas.alpha_composite(card,(x,y))

def render(cache):
    # Each display uses a tight rectangular extract; full originals are shipped alongside.
    g=layer();title(g,"КОНГРЕСС США · ДЕКАБРЬ 2026","Два дня. Две палаты.",810,195)
    paper(g,"house-interview",1,(50,396,515,536),[(252,497,395,509)],(1250,484),945,2.4,cache)
    paper(g,"senate-statement",1,(157,65,461,149),[(248,127,365,141)],(1420,704),726,-2,cache)
    yield "dates",g
    g=layer(); title(g,"ПАЛАТА ПРЕДСТАВИТЕЛЕЙ · СТР. 6","Те же пять фамилий",757,185)
    paper(g,"house-interview",6,(63,73,559,205),
          [(172,84,232,96),(176,109,245,122),(183,135,255,148),(188,161,253,174),(198,187,276,200)],
          (1260,550),1085,-1.7,cache)
    yield "counsel",g
    g=layer();title(g,"ПОДРОСТКОВЫЕ ГОДЫ · ОРЕГОН","Работа в Denny’s",776,205)
    paper(g,"senate-statement",1,(60,236,547,336),[(71,288,283,302)],
          (1260,574),1089,1.7,cache)
    yield "dennys",g
    g=layer();title(g,"ТОРОНТО · 2012","Пять попыток угадать",814,197)
    paper(g,"toronto-table",1,(250,421,504,506),[(458,443,488,453),(458,488,488,501)],
          (1290,568),945,-1.2,cache)
    yield "toronto",g
    g=layer();title(g,"NVIDIA · ФОРМА 8-K","Прогноз от 15 апреля 2025 года",656,205)
    paper(g,"nvidia-april-2025-8k",2,(10,65,602,189),[(563,162,595,173),(18,173,148,185)],
          (1210,566),1160,-1.4,cache)
    yield "filing",g
    g=layer();title(g,"ПИСЬМЕННЫЕ ПОКАЗАНИЯ · СТР. 2","Что Хуанг заявил под запись",679,205)
    paper(g,"senate-statement",2,(60,398,550,454),[(151,405,226,418)],
          (1220,566),1160,1.3,cache)
    yield "belief",g

if __name__=="__main__":
    OUT.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory() as dist:
        for name,canvas in render(Path(dist)):
            canvas.save(OUT/(name+"-overlay.png"),compress_level=4)
