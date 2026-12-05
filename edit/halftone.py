"""A fine, angled print screen for vertical and landscape 1080p masters."""

from functools import lru_cache

import cv2
import numpy as np
from PIL import Image


@lru_cache(maxsize=8)
def _screen(width, height, phase):
    # A 153 by 153 pixel tile contains an integer number of rotated periods.
    # This keeps the plate seamless. The 1080p pitch is about 11.5 pixels.
    y, x = np.mgrid[0:153, 0:153].astype(np.float32)
    u = (13*x + 4*y) / 153 + (0, .018, .025, .009)[phase]
    v = (-4*x + 13*y) / 153 + (0, -.009, .008, .016)[phase]
    radius = np.hypot((u+.5) % 1-.5, (v+.5) % 1-.5)
    ink = np.uint8(255 * np.clip((.245-radius)/.12, 0, 1))
    pixels = max(1, round(153*min(width, height)/1080))
    ink = cv2.resize(ink, (pixels, pixels), interpolation=cv2.INTER_LINEAR)
    return np.tile(ink, ((height+pixels-1)//pixels, (width+pixels-1)//pixels))[:height,:width]


def apply_halftone(image, frame, strength=1.0):
    rgb = np.asarray(image)
    height, width = rgb.shape[:2]
    luminance = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    # Paper white, deep blacks and light skin carry less ink than mid-tones.
    level = np.array([3,5,11,13,10,7,5,3], dtype=np.float32)
    lut = np.uint8(np.clip(np.interp(np.arange(256), np.linspace(0,255,8), level)*strength, 0, 255))
    density = cv2.LUT(luminance, lut)
    screen = _screen(width,height,(frame//4)%4)
    dots = cv2.multiply(density, screen, scale=1/255, dtype=cv2.CV_8U)
    pigment = cv2.merge((cv2.convertScaleAbs(dots,alpha=.72), dots, dots))
    return Image.fromarray(cv2.subtract(rgb, pigment))
