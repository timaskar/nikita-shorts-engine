"""Rebuild the two stereo instrumental soundtracks from the packaged recordings."""

from pathlib import Path
import subprocess
import tempfile


AUDIO = Path(__file__).resolve().parent / "assets" / "audio"
SOURCES = AUDIO / "music-sources"
RATE = 48000


def mix(name, music_file, samples, music_gain_db, effects_gain_db, fade_samples, effects_end):
    graph = (
        f"[0:a]aresample={RATE},aformat=sample_fmts=fltp:channel_layouts=stereo,"
        f"atrim=end_sample={samples},volume={music_gain_db}dB,"
        f"afade=t=in:ns=960,afade=t=out:ss={samples - fade_samples}:ns={fade_samples}[bed];"
        f"[1:a]atrim=end_sample={effects_end},afade=t=out:ss={effects_end - 1440}:ns=1440,"
        f"volume={effects_gain_db}dB,apad=whole_len={samples},asplit[key][fx];"
        "[bed][key]sidechaincompress=threshold=0.075:ratio=1.5:attack=6:release=100[ducked];"
        "[ducked][fx]amix=inputs=2:normalize=0,"
        "alimiter=limit=0.82:attack=4:release=60:level=false:latency=true,"
        f"atrim=end_sample={samples}[out]"
    )
    destination = AUDIO / f"{name}-instrumental.flac"
    with tempfile.TemporaryDirectory(dir=AUDIO) as temporary:
        output = Path(temporary) / destination.name
        subprocess.run([
            "ffmpeg", "-v", "error", "-nostdin", "-i", str(SOURCES / music_file),
            "-i", str(AUDIO / "fx.flac"), "-filter_complex", graph, "-map", "[out]",
            "-map_metadata", "-1", "-c:a", "flac", "-sample_fmt", "s32",
            "-bits_per_raw_sample", "24", "-compression_level", "8", str(output),
        ], check=True)
        output.replace(destination)
    print(destination.name, samples, "samples")


if __name__ == "__main__":
    mix("reel", "the-complex-opening.mp3", 2296000, 0.0, 5.0, 33600, 2296000)
    mix("youtube", "unsolved-investigation.flac", 2025600, 6.5, 5.0, 38400, 2022720)
