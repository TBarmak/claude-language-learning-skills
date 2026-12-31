#!/usr/bin/env python3
"""Turn a cards spec into media + an HTML preview, and optionally push to Anki.

Usage:
  build.py <spec.json>            # cut media, write preview.html, open it
  build.py <spec.json> --push     # store media + add notes via AnkiConnect (localhost:8765)

Spec (written by Claude, lives in the reel workdir next to reel.mp4):
{
  "style": "expression",              # styles/<style>.json: note type, fields, templates, css
  "deck": "Português",
  "tags": ["instagram", "jheysonchavesz"],
  "notes": [
    {"key": "unique-per-note",        # slug base for media names; also the Key field
     "fields": {"Expression": "...", "Explanation": "..."},          # plain text/HTML fields
     "clips":  {"Audio": {"start": 4.68, "end": 6.45}},               # field -> [sound:...]
     "images": {"Picture": {"t": 5.5, "crop": [w, h, x, y], "width": 480}}}  # field -> <img>; crop optional
                                                                     # {"start","end"} instead of "t" -> looping GIF ("fps" optional)
  ]
}
Missing style fields are left empty. Source is filled automatically from meta.json.
Media names: ig_<reelid>_<key>_<field>.{mp3,jpg,gif} (stable, so re-runs overwrite, not duplicate).
"""
import html, json, os, re, subprocess, sys, unicodedata, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
STYLES = os.path.join(HERE, "..", "styles")
ANKI = "http://localhost:8765"

def slug(s):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "_", s).strip("_")[:40] or "x"

def ff(*a):
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *a], check=True)

def ac(action, **params):
    req = json.dumps({"action": action, "version": 6, "params": params}).encode()
    try:
        r = json.load(urllib.request.urlopen(ANKI, req, timeout=10))
    except OSError as e:
        sys.exit(f"AnkiConnect unreachable at {ANKI} ({e}). Is Anki open with AnkiConnect installed?")
    if r["error"]:
        sys.exit(f"AnkiConnect {action}: {r['error']}")
    return r["result"]

def main():
    spec_path = sys.argv[1]; push = "--push" in sys.argv[2:]
    wd = os.path.dirname(os.path.abspath(spec_path))
    spec = json.load(open(spec_path))
    meta = json.load(open(os.path.join(wd, "meta.json")))
    style = json.load(open(os.path.join(STYLES, spec["style"] + ".json")))
    vid = os.path.join(wd, "reel.mp4"); media = os.path.join(wd, "media"); os.makedirs(media, exist_ok=True)
    rid = slug(meta["id"])
    source = (f'<a href="{meta["url"]}">@{html.escape(meta.get("channel") or "")}</a> '
              f'({html.escape(meta.get("uploader") or "")}) on Instagram')

    notes, files = [], []
    for n in spec["notes"]:
        key = n["key"]; f = {k: "" for k in style["fields"]}
        f.update(n.get("fields", {})); f["Key"] = key
        if "Source" in f: f["Source"] = source
        for field, c in n.get("clips", {}).items():
            name = f"ig_{rid}_{slug(key)}_{slug(field)}.mp3"; d = c["end"] - c["start"]
            ff("-ss", f"{c['start']:.2f}", "-t", f"{d:.2f}", "-i", vid, "-vn", "-ac", "1", "-af",
               f"afade=t=in:d=0.03,afade=t=out:st={max(0, d - 0.06):.2f}:d=0.06,loudnorm=I=-18:TP=-2",
               "-ar", "44100", "-b:a", "128k", os.path.join(media, name))
            f[field] = f"[sound:{name}]"; files.append(name)
        for field, im in n.get("images", {}).items():
            gif = "start" in im
            name = f"ig_{rid}_{slug(key)}_{slug(field)}.{'gif' if gif else 'jpg'}"
            vf = [f"crop={':'.join(map(str, im['crop']))}"] if im.get("crop") else []
            vf.append(f"scale={im.get('width', 480)}:-2")
            if gif:
                vf = [f"fps={im.get('fps', 12)}", *vf]
                ff("-ss", f"{im['start']:.2f}", "-t", f"{im['end'] - im['start']:.2f}", "-i", vid, "-an", "-vf",
                   ",".join(vf) + ",split[a][b];[a]palettegen=max_colors=128[p];[b][p]paletteuse=dither=bayer:bayer_scale=4",
                   "-loop", "0", os.path.join(media, name))
            else:
                ff("-ss", f"{im['t']:.2f}", "-i", vid, "-frames:v", "1", "-vf", ",".join(vf), "-q:v", "3",
                   os.path.join(media, name))
            f[field] = f'<img src="{name}">'; files.append(name)
        unknown = set(f) - set(style["fields"])
        if unknown:
            sys.exit(f"note {key!r}: fields not in style {spec['style']!r}: {sorted(unknown)}")
        notes.append(f)

    write_preview(wd, spec, style, notes, meta, open_it=not push)
    if push:
        push_anki(spec, style, notes, files, media)

def render(tpl, f, front=""):
    out = tpl.replace("{{FrontSide}}", front)
    out = re.sub(r"\{\{(?:[#^/][^}]*|(\w+))\}\}", lambda m: f.get(m.group(1), "") if m.group(1) else "", out)
    return re.sub(r"\[sound:([^\]]+)\]", r'<audio controls preload="none" src="\1"></audio>', out)

def write_preview(wd, spec, style, notes, meta, open_it=True):
    secs = []
    for f in notes:
        for t in style["templates"]:
            fr = render(t["front"], f); bk = render(t["back"], f, fr)
            secs.append(f'<section><h3>{html.escape(f["Key"])} <small>· {html.escape(t["name"])}</small></h3>'
                        f'<div class="row"><div class="side"><b class="lbl">FRONT</b><div class="card">{fr}</div></div>'
                        f'<div class="side"><b class="lbl">BACK</b><div class="card">{bk}</div></div></div></section>')
    page = f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>Preview: {html.escape(meta['id'])}</title>
<style>{style['css']}
body{{background:#eef0f4;margin:0;padding:24px;font-family:-apple-system,sans-serif}}
.sub{{color:#555;margin-bottom:24px}} section{{margin-bottom:28px}} h3{{margin:0 0 8px;color:#333}} h3 small{{color:#888;font-weight:400}}
.row{{display:flex;gap:16px;flex-wrap:wrap}} .side{{flex:1;min-width:320px;max-width:560px}}
.lbl{{font-size:12px;color:#888;letter-spacing:.08em}} .side .card{{border-radius:12px;padding:16px;box-shadow:0 1px 4px #0002}}
audio{{height:32px;vertical-align:middle;max-width:240px}}</style></head><body>
<h1>Preview: @{html.escape(meta.get('channel') or '')} · {html.escape(meta['id'])}</h1>
<div class="sub">{len(notes)} notes · {len(secs)} cards · note type "{html.escape(style['model'])}" · deck "{html.escape(spec['deck'])}" · tags {html.escape(' '.join(spec.get('tags', [])))}</div>
{''.join(secs)}</body></html>"""
    out = os.path.join(wd, "media", "preview.html")
    open(out, "w").write(page)
    print("preview:", out)
    if open_it:
        subprocess.run(["open", out])

def push_anki(spec, style, notes, files, media):
    models = ac("modelNames")
    if style["model"] not in models:
        ac("createModel", modelName=style["model"], inOrderFields=style["fields"], css=style["css"],
           cardTemplates=[{"Name": t["name"], "Front": t["front"], "Back": t["back"]} for t in style["templates"]])
        print("created note type:", style["model"])
    else:
        have = ac("modelFieldNames", modelName=style["model"])
        if have != style["fields"]:
            sys.exit(f"note type {style['model']!r} exists with fields {have}, style expects {style['fields']}")
    if spec["deck"] not in ac("deckNames"):
        sys.exit(f"deck {spec['deck']!r} not found in Anki")
    for name in files:
        ac("storeMediaFile", filename=name, path=os.path.join(media, name))
    res = ac("addNotes", notes=[{"deckName": spec["deck"], "modelName": style["model"], "fields": f,
                                 "tags": spec.get("tags", []), "options": {"allowDuplicate": False}} for f in notes])
    ok = [f["Key"] for f, r in zip(notes, res) if r]; bad = [f["Key"] for f, r in zip(notes, res) if not r]
    print(f"stored {len(files)} media; added {len(ok)}/{len(notes)} notes to {spec['deck']!r}")
    if bad:
        print("not added (duplicate Key or error):", bad)

if __name__ == "__main__":
    main()
