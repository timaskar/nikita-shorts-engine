"""Rebuild the registered Silicon Valley sign insert from the 44-frame SR panel.

Run python edit/restore_sign.py path/to/valley-sign-base-4k.mp4
The source is the 2018 × 2160 right panel before overprinting. Frame i uses
vertical-archive frame min(1141, 1101+i), cropped to x[0,720), y[190,989).
The measured print geometry is stored in assets/cards/valley-sign-geometry.npz.
"""
import argparse
from pathlib import Path
import subprocess
import tempfile

import cv2
import numpy as np


ASSETS = Path(__file__).resolve().parent / "assets"
PANEL_WIDTH, PANEL_HEIGHT = 2018, 2160
WINDOW_LEFT, WINDOW_TOP, WINDOW_RIGHT, WINDOW_BOTTOM = 64, 560, 1715, 1732
SUBSAMPLE = 3


def build_fields(coverage):
    """Signed distance to the photographed paint edge, in rectified source pixels."""
    smooth = cv2.GaussianBlur(coverage, (0, 0), .67)
    shape = cv2.resize(smooth, None, fx=SUBSAMPLE, fy=SUBSAMPLE, interpolation=cv2.INTER_CUBIC)
    permitted = np.zeros(coverage.shape, np.uint8)
    # First line, second line with the y descender, separate right arrow.
    for left, top, right, bottom in [(37, 18, 490, 138), (38, 145, 427, 278), (510, 144, 591, 255)]:
        permitted[top:bottom, left:right] = 255
    permitted = cv2.resize(permitted, shape.shape[::-1], interpolation=cv2.INTER_NEAREST)
    inside = ((shape > .50) & (permitted > 0)).astype(np.uint8)
    interior = cv2.distanceTransform(inside, cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
    exterior = cv2.distanceTransform(1 - inside, cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
    distance = np.where(inside, interior - .5, .5 - exterior) / SUBSAMPLE
    distance = cv2.GaussianBlur(np.clip(distance, -7, 7).astype(np.float32), (0, 0), 1.25)
    permitted = permitted.astype(np.float32) / 255
    # Retain the original silver border where the descender meets the frame.
    fade = 7 * SUBSAMPLE
    permitted[-fade:] *= np.linspace(1, 0, fade)[:, None]
    return np.stack([distance, permitted], axis=2)


def bilinear(plane, x, y):
    x = np.clip(x, 0, plane.shape[1] - 1.001)
    y = np.clip(y, 0, plane.shape[0] - 1.001)
    ix, iy = x.astype(int), y.astype(int)
    fx, fy = x - ix, y - iy
    top = (1 - fx) * plane[iy, ix] + fx * plane[iy, ix + 1]
    bottom = (1 - fx) * plane[iy + 1, ix] + fx * plane[iy + 1, ix + 1]
    return (1 - fy) * top + fy * bottom


def homogeneous(matrix):
    return np.vstack([matrix, [0, 0, 1]])


def paint_edges(rgb, fields, geometry, archive_offset):
    image = rgb[WINDOW_TOP:WINDOW_BOTTOM, WINDOW_LEFT:WINDOW_RIGHT]
    result = image.copy()
    window_size = (image.shape[1], image.shape[0])
    from_archive = np.float64([
        [PANEL_WIDTH / 720, 0, -WINDOW_LEFT],
        [0, PANEL_HEIGHT / 799, -190 * PANEL_HEIGHT / 799 - WINDOW_TOP],
        [0, 0, 1],
    ])
    camera = homogeneous(geometry["frame_transforms"][archive_offset])
    channels = geometry["channel_transforms"][archive_offset]
    from_shape = np.diag([1 / SUBSAMPLE, 1 / SUBSAMPLE, 1])
    from_sign = from_archive @ camera @ np.linalg.inv(geometry["to_rectified"])
    separation = abs(channels[0, 0, 2] - channels[2, 0, 2])
    strength = float(np.interp(separation, [1, 5, 12], [.90, .84, .60]))
    for channel, registration in enumerate(channels):
        warp = from_sign @ homogeneous(registration) @ from_shape
        field = cv2.warpPerspective(fields, warp, window_size, flags=cv2.INTER_LINEAR,
                                    borderMode=cv2.BORDER_CONSTANT, borderValue=(-7, 0))
        distance = field[:, :, 0].copy()
        y, x = np.where((np.abs(distance) < 4) & (field[:, :, 1] > .005))
        dx = cv2.Sobel(distance, -1, 1, 0, ksize=3)[y, x]
        dy = cv2.Sobel(distance, -1, 0, 1, ksize=3)[y, x]
        length = np.hypot(dx, dy) + .0001
        nx, ny = dx / length, dy / length
        position = distance[y, x]
        plane = image[:, :, channel]
        # 2.76 is the local ratio of panel pixels to photographed sign pixels.
        inner = (4.2 - position) * 2.76
        outer = (-4.2 - position) * 2.76
        ink = bilinear(plane, x + inner * nx, y + inner * ny)
        green = bilinear(plane, x + outer * nx, y + outer * ny)
        alpha = (np.tanh(position / .39) + 1) * .5
        new_edge = ink * alpha + green * (1 - alpha)
        weight = np.clip((4 - abs(position)) / 2.3, 0, 1) * field[y, x, 1] * strength
        result[y, x, channel] = np.uint8(np.clip(plane[y, x] + (new_edge - plane[y, x]) * weight, 0, 255).round())
    rgb[WINDOW_TOP:WINDOW_BOTTOM, WINDOW_LEFT:WINDOW_RIGHT] = result
    return rgb


def restore(source, output):
    with np.load(ASSETS / "cards/valley-sign-geometry.npz") as archive:
        geometry = {key: archive[key] for key in archive.files}
    fields = build_fields(geometry["rectified"])
    video = cv2.VideoCapture(str(source))
    specs = tuple(round(video.get(flag)) for flag in (
        cv2.CAP_PROP_FRAME_WIDTH, cv2.CAP_PROP_FRAME_HEIGHT, cv2.CAP_PROP_FRAME_COUNT))
    if not video.isOpened() or specs != (PANEL_WIDTH, PANEL_HEIGHT, 44) or abs(video.get(cv2.CAP_PROP_FPS) - 30) > .001:
        video.release()
        raise ValueError(f"{source} must be a 2018 × 2160 panel with 44 frames at 30 fps")
    output.parent.mkdir(parents=True, exist_ok=True)
    try:
        with tempfile.TemporaryDirectory(dir=output.parent) as temp:
            stage = Path(temp) / "sign.mp4"
            command = [
                "ffmpeg", "-hide_banner", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
                "-s", f"{PANEL_WIDTH}x{PANEL_HEIGHT}", "-r", "30", "-i", "pipe:", "-an", "-vf",
                "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p", "-c:v", "libx264",
                "-preset", "veryfast", "-crf", "13", "-g", "30", "-colorspace", "bt709",
                "-color_primaries", "bt709", "-color_trc", "bt709", "-movflags", "+faststart", str(stage),
            ]
            with subprocess.Popen(command, stdin=subprocess.PIPE) as encoder:
                try:
                    for index in range(44):
                        ok, bgr = video.read()
                        if not ok:
                            raise ValueError(f"Missing frame {index} in {source}")
                        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
                        encoder.stdin.write(paint_edges(rgb, fields, geometry, min(40, index)).tobytes())
                except BaseException:
                    encoder.kill()
                    raise
                finally:
                    encoder.stdin.close()
                if encoder.wait() != 0:
                    raise RuntimeError("FFmpeg could not encode the sign panel")
            stage.replace(output)
    finally:
        video.release()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="SR panel before edge reconstruction")
    parser.add_argument("output", type=Path, nargs="?", default=ASSETS / "video/valley-sign-4k.mp4")
    args = parser.parse_args()
    cv2.setNumThreads(3)
    restore(args.source, args.output)
