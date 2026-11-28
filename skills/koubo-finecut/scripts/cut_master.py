"""Build a pitch-preserved talking-head master from an approved source-time edit list."""
import argparse
import json
import math
import os
import shutil
import subprocess
import tempfile
from fractions import Fraction
from pathlib import Path

FPS = 30
RATE = 48000


def source_frame(seconds):
    value = Fraction(str(seconds))
    if value < 0:
        raise ValueError("source times must be nonnegative")
    return math.floor(value * FPS + Fraction(1, 2))


def srt_stamp(frame):
    ms = round(Fraction(frame * 1000, FPS))
    sec, ms = divmod(ms, 1000)
    minutes, sec = divmod(sec, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02}:{minutes:02}:{sec:02},{ms:03}"


def plan_timeline(plan):
    speed = Fraction(str(plan.get("speed", 1.1)))
    if not Fraction(1, 2) <= speed <= 2:
        raise ValueError("speed must be between 0.5 and 2")
    clips = []
    total = 0
    for begin, end in plan["keep"]:
        a, b = source_frame(begin), source_frame(end)
        if b <= a or (clips and a < clips[-1][1]):
            raise ValueError("keep must have ordered, nonempty, non-overlapping intervals")
        clips.append((a, b, total))
        total += b - a
    if not clips:
        raise ValueError("at least one keep interval is required")

    def span(begin, end=None):
        a = source_frame(begin)
        b = source_frame(end) if end is not None else a
        for left, right, offset in clips:
            if left <= a < right and a <= b <= right:
                return [math.ceil((offset + f - left) / speed) for f in (a, b)]
        raise ValueError(f"cue outside a single keep interval: {begin}, {end}")

    captions = []
    for item in plan["captions"]:
        a, b = span(item["start"], item["end"])
        words = item["text"].strip()
        if not words or a >= b or (captions and a < captions[-1]["out"]):
            raise ValueError("captions must have text and positive, ordered duration")
        captions.append({"in": a, "out": b, "text": words})
    markers = [{"frame": span(m["time"])[0], "label": m["label"]}
               for m in plan.get("markers", [])]
    timeline = {
        "fps": FPS, "speed": float(speed), "frames": math.ceil(total / speed),
        "cuts": [{"source_in": a, "source_out": b, "in": math.ceil(off / speed),
                  "out": math.ceil((off + b - a) / speed)} for a, b, off in clips],
        "captions": captions, "markers": markers,
    }
    return timeline


def ffmpeg_frames(ffmpeg, options):
    proc = subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin",
                           "-xerror", "-nostats", "-progress", "pipe:1", *options],
                          stdout=subprocess.PIPE, check=True, text=True, encoding="utf-8")
    counts = [int(line.split("=", 1)[1]) for line in proc.stdout.splitlines()
              if line.startswith("frame=")]
    return counts[-1] if counts else 0


def render(src, plan, stage, ffmpeg):
    cuts = plan["cuts"]
    last = cuts[-1]["source_out"]
    fps = f"fps={FPS}:start_time=0"
    checked = ffmpeg_frames(ffmpeg, ["-i", str(src), "-map", "0:v:0", "-an", "-vf", fps,
                                     "-frames:v", str(last), "-f", "null", "-"])
    if checked != last:
        raise ValueError("the last keep interval exceeds the source video")
    keep = "+".join(f"between(n,{c['source_in']},{c['source_out']-1})" for c in cuts)
    speed, frames = plan["speed"], plan["frames"]
    video = (f"[0:v:0]{fps},select='{keep}',settb=1/90000,setpts=N/({FPS}*{speed}*TB),"
             f"fps={FPS}:round=up,tpad=stop_mode=clone:stop_duration=0.1,trim=end_frame={frames},"
             "scale='trunc(min(1080,1920*dar)/2)*2':'trunc(min(1920,1080/dar)/2)*2',"
             "setsar=1,pad=1080:1920:(ow-iw)/2:(oh-ih)/2,format=yuv420p[v]")
    graph = [video]
    # One audio sample index on the edit timeline is always 1/48000 second.
    for i, c in enumerate(cuts):
        a, b = (c[k] * RATE // FPS for k in ("source_in", "source_out"))
        graph.append(f"[0:a:0]aresample={RATE}:first_pts=0,atrim=start_sample={a}:end_sample={b},"
                     f"asetpts=PTS-STARTPTS,apad,atrim=end_sample={b-a}[a{i}]")
    inputs = "".join(f"[a{i}]" for i in range(len(cuts)))
    graph.append(f"{inputs}concat=n={len(cuts)}:v=0:a=1,atempo={speed},"
                 f"apad,atrim=end_sample={frames * RATE // FPS}[outa]")
    # Use a filter file so large edit lists do not hit shell command-length limits.
    filter_path = stage / "edit.ffgraph"
    filter_path.write_text(";\n".join(graph), encoding="ascii")
    actual = ffmpeg_frames(ffmpeg, ["-i", str(src), "-filter_complex_script", str(filter_path),
                                    "-map", "[v]", "-map", "[outa]", "-c:v", "libx264",
                                    "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
                                    "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
                                    str(stage / "master.mp4")])
    if actual != frames:
        raise RuntimeError(f"expected {frames} video frames, rendered {actual}")
    filter_path.unlink()
    cues = [f"{i}\n{srt_stamp(c['in'])} --> {srt_stamp(c['out'])}\n{c['text']}"
            for i, c in enumerate(plan["captions"], 1)]
    (stage / "captions.srt").write_text("\n\n".join(cues) + "\n", encoding="utf-8-sig")
    (stage / "timeline.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2),
                                         encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("plan", type=Path)
    parser.add_argument("output", type=Path, help="new output directory")
    parser.add_argument("--ffmpeg", default="ffmpeg")
    args = parser.parse_args()
    if not args.input.is_file() or args.output.exists():
        parser.error("input must exist and the output directory must be new")
    timeline = plan_timeline(json.loads(args.plan.read_text(encoding="utf-8-sig")))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=".finecut-", dir=args.output.parent))
    try:
        render(args.input.resolve(), timeline, stage, args.ffmpeg)
        if args.output.exists():
            raise FileExistsError(args.output)
        os.rename(stage, args.output)
    finally:
        if stage.exists():
            shutil.rmtree(stage)


if __name__ == "__main__":
    main()

