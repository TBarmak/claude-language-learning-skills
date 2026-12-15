#!/usr/bin/env python3
"""Transcribe <workdir>/audio.wav with mlx-whisper, word-level timestamps.

Writes:
  transcript.json  [{start, end, text, words:[{start,end,word}]}]
  transcript.txt   one segment per line, words with start times: "[3.42] eu [3.60] acho ..."

Usage: transcribe.py <workdir> [--lang pt] [--model mlx-community/whisper-large-v3-turbo]
       transcribe.py <workdir> --envelope START END   # print 50 ms loudness bars (no model)
"""
import argparse, json, math, os, struct, wave

def envelope(wd, a, b):
    w = wave.open(os.path.join(wd, "audio.wav")); sr = w.getframerate(); n = w.getnframes()
    s = struct.unpack("<%dh" % n, w.readframes(n)); hop = int(sr * 0.05)
    for i in range(int(a * sr), min(n - hop, int(b * sr)), hop):
        r = math.sqrt(sum(x * x for x in s[i:i + hop]) / hop)
        db = 20 * math.log10(r / 32768 + 1e-9)
        print(f"{i / sr:6.2f} {db:6.1f} " + "#" * max(0, int(db + 60)))

def main():
    p = argparse.ArgumentParser()
    p.add_argument("workdir"); p.add_argument("--lang")
    p.add_argument("--model", default="mlx-community/whisper-large-v3-turbo")
    p.add_argument("--envelope", nargs=2, type=float, metavar=("START", "END"))
    a = p.parse_args()
    if a.envelope:
        return envelope(a.workdir, *a.envelope)

    import mlx_whisper
    r = mlx_whisper.transcribe(os.path.join(a.workdir, "audio.wav"), path_or_hf_repo=a.model,
                               language=a.lang, word_timestamps=True,
                               condition_on_previous_text=False)
    segs = [{"start": round(s["start"], 2), "end": round(s["end"], 2), "text": s["text"].strip(),
             "words": [{"start": round(w["start"], 2), "end": round(w["end"], 2), "word": w["word"].strip()}
                       for w in s.get("words", [])]} for s in r["segments"]]
    json.dump(segs, open(os.path.join(a.workdir, "transcript.json"), "w"), ensure_ascii=False, indent=1)
    lines = [f"({s['start']:.2f}-{s['end']:.2f}) " + " ".join(f"[{w['start']:.2f}] {w['word']}" for w in s["words"])
             for s in segs]
    open(os.path.join(a.workdir, "transcript.txt"), "w").write("\n".join(lines) + "\n")
    print(f"language: {r.get('language')}")
    print("\n".join(lines))

if __name__ == "__main__":
    main()
