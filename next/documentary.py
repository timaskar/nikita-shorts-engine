"""Rebuild both 8-minute Gaia masters. Requires ffmpeg/libass and Pillow/numpy."""
import argparse
import concurrent.futures
import hashlib
import json
import os
import re
import subprocess
import tempfile
from collections import Counter, defaultdict
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageFont

REPO = Path(__file__).resolve().parents[1]
FPS, WIDTH, HEIGHT, FRAMES = 30, 3840, 2160, 14400
FONT_DIR = REPO / "edit/assets/fonts"
FONT_FILE = FONT_DIR / "montserrat.ttf"
STATIC_FONTS = REPO / "next/gaia/assets/fonts"
PAPER = "E9E6DE"
RUST = "EB7058"
DARK = "211820"


def configure(directory):
    global HERE, PROJECT, CALLOUTS, ANCHORS, CUES, DEFAULT_WORK
    HERE=Path(directory).resolve()
    PROJECT=read(HERE/"visuals.json")
    CALLOUTS={int(k):v for k,v in PROJECT.get("calls",{}).items()}
    ANCHORS={int(k):tuple(v) for k,v in PROJECT.get("anchors",{}).items()}
    CUES={int(k):v for k,v in PROJECT.get("cues",{}).items()}
    DEFAULT_WORK=Path(tempfile.gettempdir())/(PROJECT["slug"]+"-cut")/"work"


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def probe(path):
    proc = subprocess.run(["ffprobe","-v","error","-select_streams","v:0","-show_entries",
                           "stream=width,height,duration,nb_frames:format=duration","-of","json",str(path)],
                          capture_output=True,text=True,check=True)
    data = json.loads(proc.stdout)
    stream = data["streams"][0]
    return (int(stream["width"]),int(stream["height"]),
            float(stream.get("duration") or data["format"].get("duration") or 0))


def source_records():
    manifest = HERE / "assets/sources.json"
    records = read(manifest)["assets"]
    if not records:
        raise ValueError("The picture manifest is empty")
    measured = {}
    seen = set()
    for item in records:
        if item["id"] in seen:
            raise ValueError(f"Duplicate media ID {item['id']}")
        seen.add(item["id"])
        path = (manifest.parent/item["path"]).resolve()
        if path not in measured:
            measured[path] = probe(path)
        w,h,duration = measured[path]
        item["file"] = path
        item["width"],item["height"] = w,h
        start = item.get("start",item.get("use_from",0)) or 0
        if not isinstance(start,(float,int)):
            start = 0
        item["in"] = max(0,float(start))
        end = item.get("end")
        item["out"] = min(duration,float(end)) if isinstance(end,(float,int)) else duration
        item["chapters"] = [int(c) for c in item.get("chapters",[])]
        if item["type"]=="video" and not item["out"]>item["in"]:
            raise ValueError(f"Empty source range in {item['id']}")
    return records


def choose_source(pool, chapter, line_id, secs, usage, path_usage, recent, windows, variant):
    cues = CUES.get(line_id,"").casefold().split()
    options = []
    for item in pool:
        if chapter not in item["chapters"]:
            continue
        if item["type"]=="video" and item["out"]-item["in"]+.04 < secs:
            continue
        desc = " ".join(str(item.get(k,"")) for k in ("id","label","kind","tags","title")).casefold()
        affinity = sum(1 for word in cues if word in desc)
        path = str(item["file"])
        score = 2.4*min(affinity,7) - 7.5*usage[item["id"]] - 2*path_usage[path]
        if recent and path==recent[-1]:
            score -= 31
        if path in recent[-4:]:
            score -= 5
        if item["type"]=="video":
            score += 1.7
        # Stable tie-break, with no dependence on hash randomisation or file ordering.
        seed=int.from_bytes(hashlib.sha256(f"{variant}-{item['id']}".encode()).digest()[:2],"big")
        options.append((score+seed/65536*.6,item))
    if not options:
        raise ValueError(f"No sufficiently long shot for chapter {chapter}, phrase {line_id}, {secs:.1f} s")
    shot = max(options,key=lambda pair: pair[0])[1]
    path=str(shot["file"])
    usage[shot["id"]]+=1
    path_usage[path]+=1
    recent.append(path)
    start=0.
    if shot["type"]=="video":
        first, last = shot["in"], max(shot["in"],shot["out"]-secs-.04)
        points = np.linspace(first,last,35)
        history=windows[path]
        def overlap(point):
            return sum(max(0,min(point+secs,b)-max(point,a)) for a,b in history)
        # When the manifest supplies a shot, start near its selected action.
        ideal = first+min((last-first)*.12,2.4) if not history else first+(last-first)*((variant*.381966)%1)
        start = float(min(points,key=lambda x:(round(overlap(x),3),abs(x-ideal))))
        history.append((start,start+secs))
    return shot,start


def closest_boundary(start, end, words, ratio):
    target = start+(end-start)*ratio
    choices=[int(w.get("frame",round(float(w.get("start",0))*FPS))) for w in words]
    near=[f for f in choices if start+int(1.2*FPS)<=f<=end-int(1.2*FPS) and abs(f-target)<FPS*.38]
    return min(near,key=lambda x:abs(x-target)) if near else round(target)


def apply_picture_edl(segments, media, filename):
    """Resolve the approved picture edit against the local, verified media."""
    edl=read(HERE/filename)
    if edl["fps"]!=FPS or edl["frames"]!=FRAMES or len(edl["cuts"])!=len(segments):
        raise ValueError(f"{filename} and the narration clock differ")
    by_id={s["id"]:s for s in media}
    for segment,cut in zip(segments,edl["cuts"]):
        if any(segment[k]!=cut[k] for k in ("start","end","line","chapter")):
            raise ValueError(f"Edit boundaries differ at frame {cut['start']}")
        source=by_id[cut["source_id"]]
        offset=cut["source_start_seconds"]
        length=(segment["end"]-segment["start"])/FPS
        if source["type"]=="video" and (offset<source["in"]-.04 or offset+length>source["out"]+.05):
            raise ValueError(f"Edit exceeds {source['id']} at frame {cut['start']}")
        segment.update(layout=cut["layout"],source=source,src_start=offset)
        if "cue" in cut:
            segment["cue"]=cut["cue"]
        if cut["layout"]=="diagram":
            segment.update(diagram_path=HERE/cut["overlay"],diagram_start=cut["overlay_start"],
                           diagram_end=cut["overlay_end"],diagram_label=cut["overlay_label"])


def plan(timeline=None, words=None):
    if timeline is None:
        timeline=read(HERE/"timeline.json")
    chapters={int(row["id"]):row for row in timeline["chapters"]}
    if list(chapters)!=list(range(1,9)) or round(float(timeline["duration"])*FPS)!=FRAMES:
        raise ValueError("Expected 8 chapters and an 8:00 narration clock")
    if words is None:
        words=read(HERE/"words.json")
    by_line=defaultdict(list)
    for w in words:
        by_line[int(w["phrase"])].append(w)
    lines=timeline["lines"]
    first_id={chapter:next(p["id"] for p in lines if int(p["chapter"])==chapter) for chapter in chapters}
    segments=[]
    for i,phrase in enumerate(lines):
        line_id=int(phrase["id"])
        start=round(float(phrase["start"])*FPS) if i else 0
        end=round(float(lines[i+1]["start"])*FPS) if i+1<len(lines) else FRAMES
        if end<=start:
            raise ValueError("Unordered narration clock")
        duration=(end-start)/FPS
        count=max(1,round(duration/(2.39 if line_id<=2 else (2.65 if i%3 else 2.45))))
        cuts=[start]+[closest_boundary(start,end,by_line[line_id],j/count) for j in range(1,count)]+[end]
        cuts=sorted(set(cuts))
        for j in range(len(cuts)-2,0,-1):
            if min(cuts[j]-cuts[j-1],cuts[j+1]-cuts[j])<31:
                cuts.pop(j)
        chapter=int(phrase["chapter"])
        for j,(a,b) in enumerate(zip(cuts,cuts[1:])):
            segments.append({"start":a,"end":b,"line":line_id,"chapter":chapter,"part":j,
                             "chapter_start":bool(line_id==int(first_id[chapter]) and j==0),
                             "title":chapters[chapter]["title"],"layout":"film",
                             "words":[w for w in by_line[line_id] if a-1<=w["frame"]<b]})
    diagrams=read(HERE/"assets/diagrams/index.json")
    for diag in diagrams:
        ch=int(diag["chapter"])
        line_id=int(diag.get("line",diag.get("phrase",0)))
        candidates=[s for s in segments if s["line"]==line_id and not s["chapter_start"]]
        if not candidates:
            continue
        target=FPS*(float(chapters[ch]["start"])+float(diag["at"])*
                    (float(chapters[ch]["end"])-float(chapters[ch]["start"])))
        nearest=min(range(len(candidates)),key=lambda i:abs((candidates[i]["start"]+candidates[i]["end"])/2-target))
        first=max(0,min(nearest,len(candidates)-2))
        file=HERE/"assets/diagrams"/diag["file"]
        if not file.exists():
            raise ValueError(f"Missing transparent diagram {file}")
        slide=candidates[first:first+2]
        for j,s in enumerate(slide):
            s.update(layout="diagram",diagram_path=file,diagram_label=diag["label"],
                     diagram_start=slide[0]["start"],diagram_end=slide[-1]["end"])
    all_records=source_records()
    if PROJECT.get("picture_edl"):
        apply_picture_edl(segments,all_records,PROJECT["picture_edl"])
        return segments,chapters
    include=set(PROJECT.get("selection_pool",[]))
    media=[a for a in all_records if not include or a["id"] in include]
    usage,path_usage=Counter(),Counter()
    recent,windows=[],defaultdict(list)
    real=[a for a in media if a["type"]=="video" and a.get("kind") in ("footage","observation","documentary","archive","technical_footage")]
    for ix,s in enumerate(segments):
        line,ch=s["line"],s["chapter"]
        seconds=(s["end"]-s["start"])/FPS
        pool=media
        if PROJECT["slug"]=="huang":
            person_for_line={8:"levy",9:"brown",11:"fischman",12:"reisner",13:"haag"}
            person=person_for_line.get(line)
            # Never illustrate one lawyer's career with another lawyer's face.
            pool=[a for a in media if not a.get("person")]
            featured={17:"denny-1",18:"denny-1",21:"geforce256-1",23:"gpu-die-1",
                      24:"gpu-die-2",26:"gtx580-1",27:"gtx580-1",31:"ames-3",40:"oath-wide"}
            if s["part"]==1 and line in featured:
                matched=[a for a in pool if a["id"]==featured[line]]
                if matched:pool=matched
            if line in (21,26,27):
                # Modern unboxing is not archival evidence of either historical board.
                pool=[a for a in pool if not a["id"].startswith("gaming-")]
            if person and s["part"]==1:
                wanted=[a for a in media if a.get("person")==person]
                if wanted:pool=wanted
            if line in (36,37,38,39,41,42):
                relevant={"warren","huang-response","huang-hands","opening-address","opening-papers","oath-wide"}
                if line in (37,39,41):relevant-={"warren"}
                if line==36 and s["part"] in (0,1):relevant={"warren"}
                candidates=[a for a in pool if a["id"] in relevant and ch in a["chapters"]]
                if candidates:pool=candidates
        if s["layout"]=="diagram" and real:
            local=[a for a in real if ch in a["chapters"]]
            pool=[dict(a,chapters=[ch]) for a in (local or real)]
            if PROJECT["slug"]=="huang":
                pinned={4:["oath-wide","opening-address"],7:["oath-wide","opening-papers"],
                        17:["denny","huang-hands","diner"],30:["ames","lab","server","gpu"],
                        34:["chip","wafer","manufact","huang-hands"],39:["huang-response","huang-hands"]}
                candidates=[a for a in pool if any(w in a["id"] for w in pinned.get(line,()))]
                if candidates:pool=candidates
        if PROJECT['slug']=='gaia' and line==1 and s["part"]==0:
            specific=[a for a in media if a["id"]=="spacecraft-cleanroom"]
            if specific:pool=specific
        if PROJECT['slug']=='gaia' and line==1 and s["part"]==1:
            specific=[a for a in media if a["id"]=="gaia-disappears"]
            if specific:pool=specific
        if PROJECT['slug']=='gaia' and line==1 and s["part"]==2:
            specific=[a for a in media if a["id"]=="dr4-face-on"]
            if specific:pool=specific
        a,ss=choose_source(pool,ch,line,seconds,usage,path_usage,recent,windows,ix)
        s.update(source=a,src_start=ss)
        if s["chapter_start"]:
            s["layout"]="opener" if line==1 else "chapter"
        elif line==42 and ix==len(segments)-1:
            s["layout"]="outro"
    for line,call in CALLOUTS.items():
        choices=[s for s in segments if s["line"]==line and s["layout"]=="film"]
        if not choices or line==42:
            continue
        words=by_line[line]
        match=next((w for w in words if any(w["word"].casefold().replace("ё","е").startswith(p)
                   for p in ANCHORS.get(line,()))),None)
        if match:
            target=match["frame"]
            available=[s for s in choices if s["start"]<=target<s["end"]-13]
            if not available:
                # The document or chapter already owns this utterance. Do not
                # show its number over a different, unsynchronised sentence.
                continue
            use=available[0]
        else:
            use=choices[len(choices)//2]
            target=use["start"]+4
        use["layout"]="figure" if call[0] else "feature"
        use["cue"]=(target-use["start"])/FPS
    if PROJECT["slug"]=="huang":
        opening=[s for s in segments if s["line"]==1]
        opening[0].update(layout="huang_hook",end=opening[-1]["end"],words=by_line[1])
        segments=[opening[0]]+[s for s in segments if s["line"]!=1]
        for s in segments:
            person=s["source"].get("person")
            if person and s["layout"] not in ("chapter","diagram","outro"):
                s.update(layout="portrait",person=person,role=s["source"].get("role",""))
    by_id={a["id"]:a for a in all_records}
    for s in segments:
        selection=PROJECT.get("picture_pins",{}).get(f"{s['line']}.{s['part']}")
        if selection:
            identifier,offset=selection
            a=by_id[identifier]
            secs=(s["end"]-s["start"])/FPS
            if a["type"]=="video":
                if a["out"]-a["in"]+.04<secs:
                    raise ValueError(f"{identifier} is too short for phrase {s['line']}")
                lo,hi=a["in"],max(a["in"],a["out"]-secs-.01)
                offset=max(lo,min(hi,lo+.18 if offset is None else float(offset)))
            else:
                offset=0.
            s.update(source=a,src_start=offset)
    if segments[0]["start"]!=0 or segments[-1]["end"]!=FRAMES:
        raise ValueError("Picture does not fill the narration clock")
    return segments,chapters


def stamp(seconds):
    cent=max(0,round(seconds*100))
    return f"{cent//360000}:{(cent//6000)%60:02}:{(cent//100)%60:02}.{cent%100:02}"


def ass_string(s):
    return str(s).replace("\\","／").replace("{","(").replace("}",")").replace("\n",r"\N")


def color(s):
    return "&H"+s[4:6]+s[2:4]+s[:2]+"&"


@lru_cache(maxsize=60)
def typeface(size, weight):
    f=ImageFont.truetype(str(FONT_FILE),size)
    f.set_variation_by_axes([weight])
    return f


def wrap(value,size,maximum,weight=760):
    font=typeface(round(size*2),weight)
    lines=[]
    for paragraph in value.splitlines():
        current=""
        for word in paragraph.split():
            test=(current+" "+word).strip()
            if current and font.getlength(test)/2>maximum:
                lines.append(current);current=word
            else:
                current=test
        lines.append(current)
    return "\n".join(lines)


def write_ass(s, file):
    # The 1920 design grid is rasterized by libass on the final 4K frame.
    end=(s["end"]-s["start"])/FPS
    layout=s["layout"]
    events=[]
    def add(text,x,y,size,weight=760,shade=PAPER,t0=0.,t1=None,align=7,track=0,
            rise=0,punch=False,layer=2,fade=True):
        until=end if t1 is None else min(end,t1)
        if until-t0<.055 or not text:
            return
        loc=rf"\move({x},{y+rise},{x},{y},0,185)" if rise else rf"\pos({x},{y})"
        fx=rf"\fad(36,50)" if fade else ""
        if punch:
            fx+=r"\fscx92\fscy92\t(0,83,\fscx104\fscy104)\t(83,190,\fscx100\fscy100)"
        face="Gaia Film Display" if weight>=700 else "Gaia Film Medium"
        bold=700 if weight>=700 else 400
        tags=rf"{{\an{align}{loc}\fn{face}\fs{size}\b{bold}\fsp{track}\1c{color(shade)}\bord0\shad0{fx}}}"
        events.append(f"Dialogue: {layer},{stamp(t0)},{stamp(until)},Main,,0,0,0,,{tags}{ass_string(text)}")
    def box(x,y,w,h,t0=0.,t1=None,shade=RUST,alpha=0):
        until=end if t1 is None else min(end,t1)
        tags=rf"{{\an7\pos({x},{y})\bord0\shad0\p1\1c{color(shade)}\1a&H{alpha:02X}&}}"
        events.append(f"Dialogue: 1,{stamp(t0)},{stamp(until)},Main,,0,0,0,,{tags}m 0 0 l {w} 0 {w} {h} 0 {h}")
    words=s.get("words",[])
    # Real emission onsets. Short groups get a stable position while each
    # syllabic word enters, exactly as in the original editorial reference.
    if layout=="opener":
        hook=[w for w in words if w["word"].strip(".,?!").casefold() in ("телескоп","уже","выключили")]
        for j,w in enumerate(hook):
            t=max(0,(w["frame"]-s["start"])/FPS)
            if j<2:
                add(w["word"].strip(".,?!").upper(),83 if j==0 else 715,321,108,850,t0=t,punch=True)
            else:
                box(83,486,1045,145,t0=t,shade="A83B30")
                add("ВЫКЛЮЧИЛИ",99,480,124,850,t0=t,rise=12,punch=True)
    elif layout=="chapter":
        title=wrap(s["title"].upper(),86,1000)
        box(86,284,120,7,.05)
        add(title,80,345,86,850,t0=.075,rise=15,punch=True)
    elif layout in ("figure","feature"):
        numeral,caption=CALLOUTS[s["line"]]
        cue=s.get("cue",.12)
        if numeral:
            size=136 if len(numeral)>5 else 221
            add(numeral,87,285,size,850,RUST,cue,cue+.095,rise=5)
            add(numeral,77,280,size,850,PAPER,t0=cue+.033,rise=15,punch=True)
            box(88,625,87,7,cue+.12)
            add(wrap(caption,43,750),87,665,43,820,t0=cue+.23,rise=8)
        else:
            box(86,330,96,7,cue)
            add(wrap(caption,70,775),80,395,70,850,t0=cue+.05,rise=15,punch=True)
    elif layout=="outro":
        add(PROJECT.get("outro","ГДЕ СКРЫТ СЛЕД\nСПУТНИКА?"),78,392,89,850,t0=.07,rise=15,punch=True)
    if layout not in ("opener","figure","feature","outro","chapter","diagram") and words and s["part"]%3!=2:
        # Leave every third ordinary shot free of narrative type.
        meaningful=[w for w in words if len(w["word"].strip(".,:;?!—"))>3]
        if meaningful:
            first=next((k for k,w in enumerate(words) if w is meaningful[0]),0)
            group=words[first:first+min(4,len(words)-first)]
            # Split long utterances rather than squeezing the typography.
            chosen=[]
            for w in group:
                proposal=" ".join(x["word"] for x in chosen+[w]).strip(" .,?!;:—").upper()
                if not proposal or typeface(123,850).getlength(proposal)/2>1020:
                    break
                chosen.append(w)
            if chosen:
                first_t=max(0,(chosen[0]["frame"]-s["start"])/FPS)
                until=min(end,max(first_t+1.12,(float(chosen[-1]["end"])-s["start"]/FPS)+.30))
                box(83,783,8,88,first_t,until,"C34D39")
                for k,w in enumerate(chosen):
                    t=max(0,(w["frame"]-s["start"])/FPS)
                    following=max(t+.075,(chosen[k+1]["frame"]-s["start"])/FPS) if k+1<len(chosen) else until
                    label=" ".join(q["word"] for q in chosen[:k+1]).strip(" .,?!;:—").upper()
                    add(label,106,783,59,850,t0=t,t1=following,rise=4 if k==0 else 0,fade=False)
    if layout!="diagram":
        a=s["source"]
        label=str(a.get("label","")).strip()
        kind=str(a.get("kind","")).casefold()
        nonphotographic=("animation","reconstruction","simulation","illustration","visualisation","visualization","иллюстр","модел")
        if any(f in kind for f in nonphotographic) and not re.search("анимац|модел|визуал|иллюстр|схем|реконстр",label,re.I):
            label="Визуализация · "+label
        credit=str(a.get("credit","")).strip()
        if label:
            add(wrap(label,22,810,600),1827,944,22,600,PAPER,align=3)
        if credit:
            add(wrap(credit,16,850,500),1827,1009,16,500,"C8C5C3",align=3)
    if layout=="diagram" and PROJECT["slug"]=="huang":
        location=str(s["source"].get("label",""))
        if location:
            add(wrap("Архивный фон · "+location,19,580,600),80,1009,19,600,"D9D0C8",align=1)
    # A single subdued author mark is shared by all layouts.
    add("@nikita.shorts",1827,70,23,620,"CCC3C1",align=9,fade=False)
    head="""[Script Info]
ScriptType: v4.00+
PlayResX: 1920
PlayResY: 1080
WrapStyle: 2
ScaledBorderAndShadow: yes
YCbCr Matrix: TV.709

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Main,Gaia Film Medium,54,&H00DEE6E9,&H00DEE6E9,&H00332A24,&H00000000,0,0,0,0,100,100,0,0,1,0,0,7,0,0,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    file.write_text(head+"\n".join(events)+"\n",encoding="utf-8")


def generate_looks(folder):
    # A thin lithographic finish lives on a separate native-resolution layer.
    # The alpha is deliberately low against astronomical maps and tiny point sources.
    x=np.arange(WIDTH,dtype=np.float32)[None,:]/WIDTH
    y=np.arange(HEIGHT,dtype=np.float32)[:,None]/HEIGHT
    u=(x*WIDTH*.911+y*HEIGHT*.413)/13
    v=(-x*WIDTH*.413+y*HEIGHT*.911)/13
    dots=(np.hypot((u+.5)%1-.5,(v+.5)%1-.5)<.18).astype(np.float32)
    lower=1/(1+np.exp(-(y-.84)*28))
    left=np.clip((.78-x)/.67,0,1)
    rng=np.random.default_rng(77)
    paper=rng.normal(0,1.9,(HEIGHT,WIDTH)).astype(np.float32)
    for name in ("film","title","spread"):
        arr=np.empty((HEIGHT,WIDTH,4),np.uint8)
        shade=np.array([17,15,23],np.float32)
        for k in range(3):
            arr[:,:,k]=np.uint8(np.clip(shade[k]+paper,0,255))
        if name=="film":
            alpha=3.0+4*dots+132*lower*np.clip((x-.14)/.86,.24,1)
        elif name=="title":
            alpha=16+4*dots+118*left+48*lower
        else:
            # The right-hand picture is not stretched through the editorial page.
            # A hard edge, paper grain and a printed rule define the split.
            panel=x<.478
            for k,base in enumerate((55,25,32)):
                arr[:,:,k]=np.where(panel,np.clip(base+12*(1-y)+paper,0,255),arr[:,:,k])
            arr[:,round(WIDTH*.478)-4:round(WIDTH*.478),:3]=(154,57,51)
            alpha=np.where(panel,255,4+4*dots+105*lower)
        arr[:,:,3]=np.uint8(np.clip(alpha,0,255))
        Image.fromarray(arr).save(folder/f"{name}.png",compress_level=2)


def encoder_flags(name):
    if name=="hardware":
        return ["-c:v","hevc_videotoolbox","-profile:v","main","-b:v","6100k","-maxrate","7600k",
                "-g","60","-allow_sw","0","-tag:v","hvc1"]
    return ["-c:v","libx265","-preset","ultrafast","-b:v","5600k","-maxrate","7500k","-bufsize","12M",
            "-x265-params","pools=4:frame-threads=2:log-level=error:keyint=60:scenecut=0",
            "-threads","4","-tag:v","hvc1"]


def select_encoder(name,work):
    if name!="auto":
        return name
    cmd=["ffmpeg","-v","error","-y","-f","lavfi","-i","color=s=3840x2160:r=30","-frames:v","2",
         "-pix_fmt","yuv420p",*encoder_flags("hardware"),str(work/"codec-test.mp4")]
    check=subprocess.run(cmd,capture_output=True)
    return "hardware" if check.returncode==0 else "software"


def filter_path(path):
    return str(path).replace("\\","\\\\").replace(":","\\:").replace("'","\\'")


def archive_module():
    import importlib.util
    spec=importlib.util.spec_from_file_location("huang_archive_picture",HERE/"archive.py")
    mod=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def encode_shot(index,s,work,name):
    n=s["end"]-s["start"]
    a=s["source"]
    layout=s["layout"]
    tmp=work/f"s{index:03}-working.mp4"
    out=work/f"s{index:03}.mp4"
    if layout in ("huang_hook","portrait"):
        if layout=="huang_hook":
            archive_module().hook_clip(tmp,s["words"],n,encoder_flags(name))
        else:
            archive_module().dossier_clip(tmp,s["source"],n,encoder_flags(name))
    else:
        encode_ffmpeg(index,s,work,name,tmp)
    actual=read_video_frames(tmp)
    if actual!=n:
        raise ValueError(f"Shot {index:03} / {a['id']} needs {n} frames, got {actual}")
    os.replace(tmp,out)
    return out


def encode_ffmpeg(index,s,work,name,tmp):
    n=s["end"]-s["start"]
    a=s["source"]; layout=s["layout"]
    overlay={"opener":"title","chapter":"title","outro":"title","figure":"spread","feature":"spread"}.get(layout,"film")
    opts=["ffmpeg","-nostdin","-hide_banner","-loglevel","error","-y","-filter_complex_threads","3","-threads","3"]
    if a["type"]=="video":
        opts+=["-ss",f"{s['src_start']:.6f}","-i",str(a["file"])]
    else:
        opts+=["-i",str(a["file"])]
    opts+=["-i",str(work/f"{overlay}.png")]
    if layout=="diagram":
        opts+=["-i",str(s["diagram_path"])]
    target_w=round(WIDTH*(1-.478)/2)*2 if overlay=="spread" else WIDTH
    native_ratio=a["width"]/a["height"]
    data=any(k in str(a.get("kind","")).casefold() for k in ("data","diagram","карт","схем"))
    contain=data or native_ratio>2.25 or native_ratio<1.38
    box=f"{target_w}:{HEIGHT}"
    if contain:
        scale=f"scale={box}:force_original_aspect_ratio=decrease:force_divisible_by=2:flags=lanczos,pad={box}:(ow-iw)/2:(oh-ih)/2:color=0x16151b"
    else:
        scale=f"scale={box}:force_original_aspect_ratio=increase:flags=lanczos,crop={box}"
    if a["type"]=="video":
        pic=f"[0:v]fps=30,{scale},setsar=1,trim=end_frame={n},setpts=PTS-STARTPTS"
        if layout=="diagram" and PROJECT["slug"]=="huang":
            pic+=f",zoompan=z='1.44+.012*on/{max(n-1,1)}':x='(iw-iw/zoom)*.95':y='(ih-ih/zoom)*.32':d=1:s={target_w}x{HEIGHT}:fps=30"
        if layout!="diagram" and n>=56 and index%3!=1:
            # A change in scale on an actual spoken word creates a second
            # editorial accent inside the archival shot.
            late=[w["frame"]-s["start"] for w in s.get("words",[]) if .34*n<w["frame"]-s["start"]<.71*n]
            hit=late[0] if late else round(.5*n)
            z=f"if(lt(on,{hit}),1.004,1.047+.017*min(1,(on-{hit})/8))"
            pic+=f",zoompan=z='{z}':x='(iw-iw/zoom)*.5':y='(ih-ih/zoom)*.42':d=1:s={target_w}x{HEIGHT}:fps=30"
    else:
        z=f"1+{.030 if data else .069:.3f}*on/{max(n-1,1)}"
        horiz=.48+.025*((index%3)-1)
        pic=(f"[0:v]{scale},zoompan=z='{z}':x='(iw-iw/zoom)*{horiz}':"
             f"y='(ih-ih/zoom)*.46':d={n}:s={target_w}x{HEIGHT}:fps=30,setsar=1")
    if PROJECT["slug"]=="huang":
        pic+=",eq=contrast=1.035:saturation=.91:brightness=-.006:gamma_r=1.022:gamma_b=.981"
    if overlay=="spread":
        pic+=f",pad={WIDTH}:{HEIGHT}:{WIDTH-target_w}:0:color=0x2d1f25"
    filt=pic+"[moving];[moving][1:v]overlay=0:0:eof_action=repeat:format=yuv420"
    if layout=="diagram":
        veil=.38 if PROJECT["slug"]=="huang" else .67
        filt+=f",drawbox=x=0:y=0:w=iw:h=ih:c=0x171018@{veil}:t=fill[under];"
        if s["diagram_start"]==s["start"]:
            filt+=(f"[2:v]loop=loop={n-1}:size=1:start=0,setpts=N/(30*TB),fps=30,format=rgba,"
                   "fade=t=in:st=0:d=0.16:alpha=1[art];[under][art]")
        else:
            filt+="[under][2:v]"
        filt+="overlay=0:0:eof_action=repeat:format=yuv420"
    ass=work/f"s{index:03}.ass"
    write_ass(s,ass)
    filt+=f",ass=filename='{filter_path(ass)}':fontsdir='{filter_path(STATIC_FONTS)}'"
    if layout=="chapter":
        filt+=",fade=t=in:s=0:n=4:color=0x3e1f29"
    if layout=="outro":
        filt+=f",fade=t=out:s={max(0,n-12)}:n=12"
    filt+="[v]"
    cmd=opts+["-filter_complex",filt,"-map","[v]","-an","-frames:v",str(n),"-r","30","-pix_fmt","yuv420p",
              "-colorspace","bt709","-color_primaries","bt709","-color_trc","bt709",
              *encoder_flags(name),"-movflags","+faststart",str(tmp)]
    proc=subprocess.run(cmd,capture_output=True,text=True)
    if proc.returncode:
        raise RuntimeError(f"Shot {index:03} ({a['id']}) failed:\n{proc.stderr[-3200:]}")


def read_video_frames(path):
    return int(subprocess.check_output(["ffprobe","-v","error","-select_streams","v:0","-show_entries",
               "stream=nb_frames","-of","default=nw=1:nk=1",str(path)],text=True).strip())


def ensure_segment(i,s,work,encoder):
    target=work/f"s{i:03}.mp4"
    stamp_file=work/f"s{i:03}.sha"
    a=s["source"]["file"]
    stat=a.stat()
    dependencies=[Path(__file__).read_text(encoding="utf-8")]
    if s["layout"] in ("huang_hook","portrait"):
        dependencies.append((HERE/"archive.py").read_text(encoding="utf-8"))
    if s.get("diagram_path"):
        f=s["diagram_path"].stat()
        dependencies.append((f.st_size,f.st_mtime_ns))
    key=hashlib.sha256(json.dumps([dependencies,encoder,s,stat.st_size,stat.st_mtime_ns],default=str,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    if target.exists() and stamp_file.exists() and stamp_file.read_text()==key:
        return target
    file=encode_shot(i,s,work,encoder)
    stamp_file.write_text(key)
    return file


def mux(work,segments,chapters):
    concat=work/"concat.txt"
    concat.write_text("".join(f"file 's{i:03}.mp4'\nduration {(seg['end']-seg['start'])/FPS:.9f}\n" for i,seg in enumerate(segments)))
    silent=work/"picture.mp4"
    subprocess.run(["ffmpeg","-v","error","-y","-f","concat","-safe","0","-i",str(concat),
                    "-map","0:v","-c","copy","-bsf:v","hevc_metadata=colour_primaries=1:transfer_characteristics=1:matrix_coefficients=1:sample_aspect_ratio=1/1",
                    "-tag:v","hvc1","-color_primaries","bt709","-colorspace","bt709","-color_trc","bt709","-movflags","+faststart",str(silent)],check=True)
    if read_video_frames(silent)!=FRAMES:
        raise ValueError("The picture master does not contain 14400 frames")
    meta=work/"chapters.txt"
    rows=[";FFMETADATA1","title="+PROJECT["title"]]
    for row in chapters.values():
        rows+=["[CHAPTER]","TIMEBASE=1/1000",f"START={round(float(row['start'])*1000)}",
               f"END={round(float(row['end'])*1000)}","title="+row["title"]]
    meta.write_text("\n".join(rows)+"\n",encoding="utf-8")
    outputs=[]
    for variant,suffix in (("narrated",""),("instrumental","-instrumental")):
        wav=HERE/f"audio/{variant}.flac"
        srt=HERE/"russian.srt"
        if not wav.exists() or not srt.exists():
            raise FileNotFoundError(f"Missing {wav} or {srt}")
        dest=HERE/f"{PROJECT['slug']}-8min-4k{suffix}.mp4"
        tmp=work/f"master-{variant}.mp4"
        subprocess.run(["ffmpeg","-v","error","-y","-i",str(silent),"-i",str(wav),"-i",str(srt),
                        "-f","ffmetadata","-i",str(meta),"-map","0:v","-map","1:a","-map","2:s",
                        "-map_metadata","3","-map_chapters","3","-c:v","copy","-tag:v","hvc1",
                        "-c:a","aac","-b:a","208k","-ar","48000","-ac","2","-c:s","mov_text",
                        "-metadata:s:s:0","language=rus","-disposition:s:0","0","-t","480",
                        "-movie_timescale","1000","-movflags","+faststart",str(tmp)],check=True)
        if read_video_frames(tmp)!=FRAMES:
            raise ValueError(f"Incomplete mux in {variant}")
        os.replace(tmp,dest)
        outputs.append(dest)
    return outputs


def main(directory):
    configure(directory)
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work",type=Path,default=DEFAULT_WORK)
    parser.add_argument("--encoder",choices=("auto","hardware","software"),default="auto")
    parser.add_argument("--jobs",type=int,default=2)
    parser.add_argument("--plan-only",action="store_true")
    parser.add_argument("--mux-only",action="store_true",help="Repackage existing shot files using their saved exact edit list")
    parser.add_argument("--range",nargs=2,type=int,metavar=("FIRST","LAST"),
                        help="Render selected shot indices (inclusive) without muxing")
    args=parser.parse_args()
    work=args.work.resolve()
    work.mkdir(parents=True,exist_ok=True)
    if args.mux_only:
        segments=read(work/"edit-plan.json")
        chapters={int(c["id"]):c for c in read(HERE/"timeline.json")["chapters"]}
        for path in mux(work,segments,chapters):
            print(path,flush=True)
        return
    segments,chapters=plan()
    (work/"edit-plan.json").write_text(json.dumps(segments,default=str,ensure_ascii=False,indent=2),encoding="utf-8")
    print(f"{len(segments)} shots, {len(set(s['source']['id'] for s in segments))} distinct source records",flush=True)
    if args.plan_only:
        return
    encoder=select_encoder(args.encoder,work)
    print(f"Encoder: {encoder}",flush=True)
    generate_looks(work)
    selected=list(enumerate(segments))
    if args.range:
        selected=selected[args.range[0]:args.range[1]+1]
    with concurrent.futures.ThreadPoolExecutor(max(1,args.jobs)) as pool:
        jobs={pool.submit(ensure_segment,i,s,work,encoder):i for i,s in selected}
        for done,job in enumerate(concurrent.futures.as_completed(jobs),1):
            job.result()
            if done%5==0 or done==len(jobs):
                print(f"{done}/{len(jobs)} shots",flush=True)
    if not args.range:
        for path in mux(work,segments,chapters):
            print(path,flush=True)



