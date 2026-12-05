"""Restore the photographic layers before 4K typesetting. Uses ONNX Model Zoo ESPCN ×3."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import cv2
import numpy as np
import onnxruntime as ort

ASSETS = Path(__file__).resolve().parent / 'assets'
MODEL_SHA256 = '85f36ff88cc504a24af5e0602148bc56a8aa09a58eca8c0da2756f3e8186035e'
CARD_NAMES = ('levy','brown','fischman','reisner','haag')
HEARING_RANGES = ((0,56),(176,330),(512,545),(801,817),(1041,1064),(1371,1403),(2065,2123))


class Upscaler:
    def __init__(self, path):
        if hashlib.sha256(path.read_bytes()).hexdigest() != MODEL_SHA256:
            raise ValueError('Unexpected model checksum')
        options = ort.SessionOptions()
        options.log_severity_level = 3
        options.intra_op_num_threads = 5
        self.session = ort.InferenceSession(str(path), options, providers=['CPUExecutionProvider'])
        self.input = self.session.get_inputs()[0].name

    def image(self, bgr):
        y, cr, cb = cv2.split(cv2.cvtColor(bgr, cv2.COLOR_BGR2YCrCb))
        h,w = y.shape
        # 224px fixed model input; use overlap and reflect-pad so tile seams disappear.
        pad,step = 8,208
        nw,nh = (w+step-1)//step*step,(h+step-1)//step*step
        padded = cv2.copyMakeBorder(y,pad,pad+nh-h,pad,pad+nw-w,cv2.BORDER_REFLECT_101)
        high = np.empty((nh*3,nw*3),np.uint8)
        for row in range(0,nh,step):
            strips = [padded[row:row+224,x:x+224] for x in range(0,nw,step)]
            tensor = np.ascontiguousarray(np.array(strips,dtype=np.float32)[:,None]/255.)
            sr = self.session.run(None,{self.input:tensor})[0][:,0,24:-24,24:-24]
            high[row*3:(row+step)*3] = np.clip(np.round(np.hstack(sr)*255),0,255).astype(np.uint8)
        high = high[:h*3,:w*3]
        # Blend the learned luminance with an optical resize to retain facial texture.
        native = cv2.resize(y,(w*3,h*3),interpolation=cv2.INTER_LANCZOS4)
        high = cv2.addWeighted(high,.70,native,.30,0)
        chroma = [cv2.resize(c,(w*3,h*3),interpolation=cv2.INTER_CUBIC) for c in (cr,cb)]
        return cv2.cvtColor(cv2.merge((high,*chroma)),cv2.COLOR_YCrCb2BGR)


def frames(source, indices):
    cap = cv2.VideoCapture(str(source)); last = -2; last_frame = None
    try:
        for index in indices:
            if index != last:
                if index != last+1:
                    cap.set(cv2.CAP_PROP_POS_FRAMES,index)
                ok,last_frame = cap.read()
                if not ok:
                    raise ValueError(f'Cannot decode {source} at {index}')
                last=index
            yield last_frame
    finally:
        cap.release()


def movie(sr, source, indices, destination, bounds, size):
    width,height = size
    cmd=['ffmpeg','-v','error','-y','-f','rawvideo','-pix_fmt','bgr24','-s',f'{width}x{height}',
         '-r','30','-i','-','-an','-vf','scale=out_color_matrix=bt709:out_range=tv,format=yuv420p',
         '-c:v','libx264','-preset','veryfast','-crf','15','-threads','4','-colorspace','bt709',
         '-color_primaries','bt709','-color_trc','bt709','-movflags','+faststart',str(destination)]
    with subprocess.Popen(cmd, stdin=subprocess.PIPE) as encoder:
        for position, frame in enumerate(frames(source,indices)):
            if bounds:
                top,bottom=bounds;frame=frame[top:bottom]
            enhanced = sr.image(frame)
            if enhanced.shape[:2] != (height,width):
                enhanced = cv2.resize(enhanced,size,interpolation=cv2.INTER_LANCZOS4)
            encoder.stdin.write(enhanced.tobytes())
            if position%60==0:print(destination.name,position,flush=True)
        encoder.stdin.close()
        if encoder.wait():raise RuntimeError('Upscale encode failed')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('model',type=Path)
    parser.add_argument('--parts',nargs='+',choices=['portraits','sign','pan','hearing'],default=['portraits','sign','pan','hearing'])
    parser.add_argument('--sign-base',type=Path,default=Path('valley-sign-base-4k.mp4'))
    args=parser.parse_args();cv2.setNumThreads(3)
    sr=Upscaler(args.model); video=ASSETS/'video'
    for key in args.parts:
        if key=='portraits':
            dest=ASSETS/'cards/4k';dest.mkdir(exist_ok=True)
            for name in CARD_NAMES:
                path=ASSETS/f'cards/{name}-plate.jpg';image=sr.image(cv2.imread(str(path)))
                if not cv2.imwrite(str(dest/path.name),image,[cv2.IMWRITE_JPEG_QUALITY,96]):raise OSError(path)
                print('Restored',name,flush=True)
        elif key=='sign':
            movie(sr,video/'inserts.mp4',[min(1141,1101+i) for i in range(44)],args.sign_base,(190,989),(2018,2160))
        elif key=='pan':
            movie(sr,video/'inserts.mp4',range(1149,1194),video/'valley-pan-4k.mp4',(320,725),(3840,2160))
        else:
            indices=[i for a,b in HEARING_RANGES for i in range(a,b)]
            movie(sr,video/'hearing-wide.mp4',indices,video/'hearing-detail-4k.mp4',None,(3840,2160))
            (video/'hearing-detail-4k.json').write_text(json.dumps({str(n):i for i,n in enumerate(indices)},indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':main()
