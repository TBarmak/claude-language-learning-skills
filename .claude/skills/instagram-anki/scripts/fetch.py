#!/usr/bin/env python3
"""Download an Instagram reel and prepare it for card-making.

Writes into <workdir>:
  reel.mp4         the video (yt-dlp, no login needed for public reels)
  reel.info.json   yt-dlp metadata (caption lives in "description")
  audio.wav        16 kHz mono, for transcription and loudness analysis
  sheet.png        contact sheet: frame k (reading order, from 0) = second k, 8 per row
  meta.json        {url, id, channel, uploader, duration, caption, width, height}

Usage: fetch.py <reel-url> <workdir>
"""
import json, os, subprocess, sys

def run(*cmd):
    subprocess.run(cmd, check=True)

def main():
    url, wd = sys.argv[1], sys.argv[2]
    os.makedirs(wd, exist_ok=True)
    vid = os.path.join(wd, "reel.mp4")
    if not os.path.exists(vid):
        run("yt-dlp", "-q", "--no-warnings", "--write-info-json", "-f", "bv*+ba/b",
            "--merge-output-format", "mp4", "-o", os.path.join(wd, "reel.%(ext)s"), url)
    info = json.load(open(os.path.join(wd, "reel.info.json")))

    run("ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", vid,
        "-vn", "-ac", "1", "-ar", "16000", os.path.join(wd, "audio.wav"))
    dur = float(subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", vid]).decode())
    w, h = map(int, subprocess.check_output(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
         "-of", "csv=p=0:s=x", vid]).decode().split()[0].split("x")[:2])  # some videos print a trailing "x"

    rows = max(1, -(-int(dur + 1) // 8))
    run("ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", vid, "-vf",
        f"fps=1,scale=270:-1,tile=8x{rows}:padding=4",
        "-frames:v", "1", os.path.join(wd, "sheet.png"))

    meta = {"url": url, "id": info.get("id"), "channel": info.get("channel"),
            "uploader": info.get("uploader"), "duration": round(dur, 2),
            "caption": info.get("description") or "", "width": w, "height": h}
    json.dump(meta, open(os.path.join(wd, "meta.json"), "w"), ensure_ascii=False, indent=1)
    print(json.dumps(meta, ensure_ascii=False, indent=1))
    print(f"sheet: {os.path.join(wd, 'sheet.png')}  (frame k in reading order = second k; 8 per row)")

if __name__ == "__main__":
    main()
