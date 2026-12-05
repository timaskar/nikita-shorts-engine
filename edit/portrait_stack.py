"""Reveal the five matted closing portraits in 720 × 1280 design coordinates."""

from functools import lru_cache
from pathlib import Path

from PIL import Image


# Measured upper-left corners of the five tilted frames in the reference.
STACK_CARDS = (
    ('fischman', 24, 521),
    ('reisner', 161, 543),
    ('haag', 299, 528),
    ('levy', 428, 543),
    ('brown', 558, 521),
)
LIFT = (150, 85, 50, 24, 10, 3, 0)
OPACITY = (.14, .35, .56, .77, .94, .99, 1.)


@lru_cache(maxsize=10)
def _stack_sprite(folder, name, pixel_scale):
    with Image.open(Path(folder) / f'cta-{name}.png') as source:
        size = (round(source.width * pixel_scale), round(source.height * pixel_scale))
        return source.convert('RGBA').resize(size, Image.Resampling.LANCZOS)


def draw_cta_stack(image, age, cards_dir, *, center_x, center_y, scale):
    """Start each successive portrait two frames later, settling after six frames."""
    ratio = image.width / 720
    for index, (name, left, top) in enumerate(STACK_CARDS):
        phase = age - 2 * index
        if phase < 0:
            break
        phase = min(phase, len(LIFT) - 1)
        sprite = _stack_sprite(cards_dir, name, scale * ratio)
        x = round((center_x + (left - 359.5) * scale) * ratio)
        y = round((center_y + (top - 609 + LIFT[phase]) * scale) * ratio)
        matte = sprite.getchannel('A')
        opacity = OPACITY[phase]
        if opacity < 1:
            matte = matte.point(lambda value: round(value * opacity))
        image.paste(sprite, (x, y), matte)
