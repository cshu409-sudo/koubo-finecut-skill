"""Compose real cutaways, a synchronized round presenter inset, titles and captions."""
import argparse
import json
import os
import subprocess
import tempfile
from pathlib import Path


def ass_time(frame):
    cs = round(frame * 100 / 30)
    sec, cs = divmod(cs, 100)
    m, sec = divmod(sec, 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02}:{sec:02}.{cs:02}"


def write_type(path, cues, titles, font):
    if any(c in font for c in ",\r\n"):
        raise ValueError("invalid font family")
    header = """[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
ScaledBorderAndShadow: yes
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
"""
    common = "&H00FFFFFF,&H80202020,&H80202020,-1,0,0,0,84,100,0,0,1,0,2"
    header += f"Style: Caption,{font},62,&H00FFFFFF,{common},2,60,60,505,1\n"
    header += f"Style: Gold,{font},110,&H004DC5FF,{common},1,60,60,630,1\n"
    header += "\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    lines = []
    for style, rows in (("Gold", titles), ("Caption", cues)):
        for cue in rows:
            txt = cue["text"].replace("\\", "＼").replace("{", "｛").replace("}", "｝")
            txt = r"\N".join(txt.splitlines())
            lines.append(f"Dialogue: 0,{ass_time(cue['in'])},{ass_time(cue['out'])},{style},"
                         + r",0,0,0,,{\fax-0.12}" + txt)
    path.write_text(header + "\n".join(lines) + "\n", encoding="utf-8-sig")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("master_dir", type=Path)
    p.add_argument("design", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--font", default="Microsoft YaHei")
    p.add_argument("--ffmpeg", default="ffmpeg")
    args = p.parse_args()
    out = args.output.resolve()
    if out.suffix.lower() != ".mp4" or out.exists():
        p.error("choose a new .mp4 output")
    srt = out.with_suffix(".srt")
    if srt.exists():
        p.error("the subtitle output already exists")
    master = args.master_dir.resolve()
    tl = json.loads((master / "timeline.json").read_text(encoding="utf-8-sig"))
    design = json.loads(args.design.read_text(encoding="utf-8-sig"))
    shots = design.get("shots", [])
    titles = design.get("titles", [])
    for item in [*shots, *titles]:
        if not all(type(item[k]) is int for k in ("in", "out")):
            p.error("in/out must be final frame numbers")
        if not 0 <= item["in"] < item["out"] <= tl["frames"]:
            p.error("event outside final timeline")
    if any(a["out"] > b["in"] for a, b in zip(shots, shots[1:])):
        p.error("shots must be ordered and cannot overlap")
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".finecut-", dir=out.parent) as tmp:
        stage = Path(tmp)
        write_type(stage / "type.ass", tl["captions"], titles, args.font)
        ff = [args.ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-xerror"]
        cmd = [*ff, "-i", str(master / "master.mp4")]
        graph = []
        v = "0:v:0"
        intervals = []
        for i, shot in enumerate(shots, 1):
            a, b = shot["in"], shot["out"]
            media = (args.design.parent / shot["file"]).resolve()
            offset = float(shot.get("offset", 0))
            if not media.is_file() or not 0 <= offset < float("inf"):
                raise ValueError(f"invalid shot {i}")
            # Check actual decodable frames at the requested source offset.
            checked = subprocess.run([*ff, "-ss", str(offset), "-i", str(media), "-an",
                                      "-vf", "fps=30", "-frames:v", str(b-a),
                                      "-progress", "pipe:1", "-f", "null", "-"],
                                     check=True, capture_output=True, text=True)
            counts = [int(x[6:]) for x in checked.stdout.splitlines() if x.startswith("frame=")]
            if not counts or counts[-1] < b-a:
                raise ValueError(f"shot {i} is too short at its chosen offset")
            cmd += ["-ss", str(offset), "-t", str((b-a)/30 + .1), "-i", str(media)]
            graph.append(f"[{i}:v:0]fps=30,scale=1080:1920:force_original_aspect_ratio=increase,"
                         f"crop=1080:1920,setsar=1,trim=end_frame={b-a},setpts=PTS-STARTPTS+{a}/30/TB[s{i}]")
            active = f"between(n,{a},{b-1})"
            graph.append(f"[{v}][s{i}]overlay=enable='{active}':eof_action=pass[v{i}]")
            intervals.append(active)
            v = f"v{i}"
        if shots:
            x, y, side = design["face_crop"]
            if not all(type(k) is int for k in (x, y, side)) or min(x, y) < 0 or side <= 0 or x+side > 1080 or y+side > 1920:
                raise ValueError("face_crop is [x,y,side] inside the vertical master")
            graph.append(f"[0:v:0]crop={side}:{side}:{x}:{y},scale=204:204,setsar=1,format=rgba,"
                         "geq=r='r(X,Y)':g='g(X,Y)':b='b(X,Y)':"
                         "a='clip((102-hypot(X-101.5,Y-101.5))*255,0,255)'[pip]")
            graph.append(f"[{v}][pip]overlay=822:106:enable='{'+'.join(intervals)}'[withpip]")
            v = "withpip"
        graph.append(f"[{v}]ass=type.ass,format=yuv420p[final]")
        (stage / "design.ffgraph").write_text(";\n".join(graph), encoding="ascii")
        cmd += ["-filter_complex_threads", "2", "-filter_complex_script", "design.ffgraph",
                "-map", "[final]", "-map", "0:a:0", "-c:v", "libx264", "-crf", "18",
                "-preset", "veryfast", "-c:a", "copy", "-movflags", "+faststart", "final.mp4"]
        subprocess.run(cmd, cwd=stage, check=True)
        (stage / "final.srt").write_bytes((master / "captions.srt").read_bytes())
        if out.exists() or srt.exists():
            raise FileExistsError(out)
        os.rename(stage / "final.srt", srt)
        try:
            os.rename(stage / "final.mp4", out)
        except OSError:
            srt.unlink()
            raise


if __name__ == "__main__":
    main()

