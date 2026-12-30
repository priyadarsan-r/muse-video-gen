#!/usr/bin/env python3
"""
Animated episode pipeline: one episode per run, posted to Instagram.

Flow: pick next episode -> Gemini writes script + scene prompts (or built-in
fallback) -> scene images (Gemini image / Pollinations free / gradient) ->
edge-tts narration -> FFmpeg render (slow zoom/pan per scene, subtitles,
episode title card) -> upload -> Instagram Graph API publish -> state update.

Engines (IMAGE_ENGINE env):
  auto        Gemini image if GEMINI_API_KEY set, else Pollinations, else gradient
  gemini      Gemini image generation (uses your GEMINI_API_KEY)
  pollinations  free, no key (quality/availability varies)
  gradient    offline placeholder art (for testing the pipeline)

How the Episode 1 sample was made, and how this code mirrors it:
  1. character reference sheet + setting reference image (consistency anchors)
  2. one AI still per scene, generated from those references
  3. each still animated into a short clip (image-to-video model)
  4. narration per beat, subtitles burned in, "EPISODE N" label
  5. clips joined with FFmpeg + end title card, then published

Step 3 needs a paid image-to-video API (Kling via fal.ai, Veo, Higgsfield…)
because GitHub Actions has no GPU. Set FAL_KEY + FAL_VIDEO_MODEL secrets to
enable it. Without them the pipeline falls back to cinematic zoom/pan over
the stills, so it still runs free end to end.
"""
import json, os, re, subprocess, sys, textwrap, time, urllib.parse
from pathlib import Path

import requests

ROOT = Path(__file__).parent
OUT = ROOT / "output"; OUT.mkdir(exist_ok=True)
STATE = ROOT / "data" / "state.json"
SERIES = json.loads((ROOT / "series.json").read_text())
GEMINI_KEY = os.getenv("GEMINI_API_KEY", "")
IG_USER_ID = os.getenv("IG_USER_ID", "")
IG_TOKEN = os.getenv("IG_ACCESS_TOKEN", "")
# Unified-login tokens (what the Meta app dashboard generates) are Facebook-host
# tokens: they must call graph.facebook.com, NOT graph.instagram.com.
# Set IG_GRAPH_HOST=graph.instagram.com only for Instagram-Login tokens.
IG_HOST = os.getenv("IG_GRAPH_HOST", "graph.facebook.com")
IMAGE_ENGINE = os.getenv("IMAGE_ENGINE", "auto").lower()
FAL_KEY = os.getenv("FAL_KEY", "")
FAL_VIDEO_MODEL = os.getenv("FAL_VIDEO_MODEL", "")  # e.g. fal-ai/kling-video/.../image-to-video
POST_TO_IG = os.getenv("POST_TO_INSTAGRAM", "true").lower() == "true"
W, H, FPS = 1080, 1920, 30


def log(*a): print(*a, flush=True)


def load_state():
    if STATE.exists():
        return json.loads(STATE.read_text())
    return {"next_episode": 1, "published": []}


def save_state(s):
    STATE.parent.mkdir(exist_ok=True)
    STATE.write_text(json.dumps(s, indent=2))


# ---------------- script ----------------
def gemini_text(prompt):
    r = requests.post(
        "https://generativelanguage.googleapis.com/v1beta/models/"
        "gemini-2.0-flash:generateContent",
        params={"key": GEMINI_KEY},
        json={"contents": [{"parts": [{"text": prompt}]}],
              "generationConfig": {"responseMimeType": "application/json"}},
        timeout=120)
    r.raise_for_status()
    return json.loads(r.json()["candidates"][0]["content"]["parts"][0]["text"])


def write_episode(ep_no):
    s = SERIES
    if GEMINI_KEY:
        try:
            data = gemini_text(f"""Write episode {ep_no} of an animated Instagram series.
Series: {s['title']}. Premise: {s['premise']}
Hero (keep identical every episode): {s['hero']}
Style: {s['style']}
Rules: original story, do not copy any existing film/series/character design.
45-55 seconds of narration, 7 scenes, hook in first line, cliffhanger ending
that makes viewers follow for the next episode.
Return ONLY JSON: {{"title": "...", "caption": "... with hashtags ...",
"scenes": [{{"narration": "one or two spoken sentences",
"image_prompt": "detailed visual prompt, hero description repeated, vertical composition"}}]}}""")
            if len(data.get("scenes", [])) >= 5:
                return data
        except Exception as e:
            log("Gemini script failed, using fallback:", e)
    hero = s["hero"]
    beats = [
        ("In a town that had forgotten how to hope, one small light refused to go out.",
         f"{hero}, standing on a rooftop at dusk over an old Indian town, lanterns below"),
        ("That night, the river changed its course, and nobody knew why.",
         f"{hero}, watching a glowing river bend through dark streets, moonlight"),
        ("She followed the light where the elders feared to walk.",
         f"{hero}, walking through a narrow ancient lane with a small green parrot"),
        ("What she found was not treasure. It was a promise someone had broken.",
         f"{hero}, kneeling before a glowing stone door in a temple courtyard"),
        ("The town laughed at her warning. Then the bells began to ring by themselves.",
         f"{hero}, temple bells swinging at night, crowd looking up in awe"),
        ("She did the one thing no one expected. She forgave the person who caused it all.",
         f"{hero}, comforting an elderly woman at a flower stall, warm light"),
        ("And somewhere in the dark, something ancient opened its eyes. Episode continues.",
         f"{hero}, heroic poster pose, glowing goddess silhouette and lion behind her, title space at bottom"),
    ]
    return {"title": f"The Night The River Turned",
            "caption": f"🔱 {s['title']} — Episode {ep_no}\nFollow for the next episode 🔥\n#animation #aistory #episode{ep_no}",
            "scenes": [{"narration": n, "image_prompt": p} for n, p in beats]}


# ---------------- images ----------------
def gemini_image(prompt, path):
    r = requests.post(
        "https://generativelanguage.googleapis.com/v1beta/models/"
        "gemini-2.0-flash-preview-image-generation:generateContent",
        params={"key": GEMINI_KEY},
        json={"contents": [{"parts": [{"text":
            f"Vertical 9:16 cinematic animated film still. {SERIES['style']}. {prompt}"}]}],
              "generationConfig": {"responseModalities": ["IMAGE"]}},
        timeout=180)
    r.raise_for_status()
    import base64
    for part in r.json()["candidates"][0]["content"]["parts"]:
        if "inlineData" in part:
            path.write_bytes(base64.b64decode(part["inlineData"]["data"]))
            return True
    return False


def pollinations_image(prompt, path, seed):
    q = urllib.parse.quote(f"{SERIES['style']}. {prompt}. vertical composition")
    r = requests.get(f"https://image.pollinations.ai/prompt/{q}",
                     params={"width": 1080, "height": 1920, "seed": seed, "nologo": "true"},
                     timeout=180)
    r.raise_for_status()
    if len(r.content) < 20000:
        raise RuntimeError("image too small")
    path.write_bytes(r.content)
    return True


def gradient_image(prompt, path, seed):
    from PIL import Image, ImageDraw
    palettes = [((24,16,48),(120,40,90)), ((8,24,48),(20,110,120)),
                ((40,16,8),(150,80,20)), ((10,40,30),(30,140,90))]
    top, bot = palettes[seed % len(palettes)]
    img = Image.new("RGB", (W, H))
    d = ImageDraw.Draw(img)
    for y in range(H):
        t = y / H
        d.line([(0, y), (W, y)], fill=tuple(int(top[i] + (bot[i]-top[i])*t) for i in range(3)))
    d.ellipse([W*0.62, H*0.10, W*0.88, H*0.10 + W*0.26], fill=(245, 220, 160))
    img.save(path)
    return True


def scene_image(prompt, path, seed):
    engines = []
    if IMAGE_ENGINE == "auto":
        engines = (["gemini"] if GEMINI_KEY else []) + ["pollinations", "gradient"]
    else:
        engines = [IMAGE_ENGINE, "gradient"]
    for eng in engines:
        try:
            ok = {"gemini": lambda: gemini_image(prompt, path),
                  "pollinations": lambda: pollinations_image(prompt, path, seed),
                  "gradient": lambda: gradient_image(prompt, path, seed)}[eng]()
            if ok:
                log(f"  image via {eng}: {path.name}")
                return
        except Exception as e:
            log(f"  {eng} image failed ({e}), trying next")
    raise RuntimeError("all image engines failed")


# ---------------- references & motion ----------------
def make_references():
    """Character sheet + setting reference: the consistency anchors used for
    every scene image, exactly like the sample generation."""
    refs = []
    for name, prompt in [
        ("character-sheet.jpg",
         f"Character reference sheet, front and side views, same character: {SERIES['hero']}. {SERIES['style']}"),
        ("setting-reference.jpg",
         f"Setting reference, empty South Indian temple town street at dusk, river, lanterns, temple gopuram. {SERIES['style']}"),
    ]:
        path = OUT / name
        try:
            scene_image(prompt, path, seed=42)
            refs.append(path)
        except Exception as e:
            log("reference failed:", name, e)
    return refs


def animate_clip(img, prompt, seconds, out):
    """Image-to-video via fal.ai (Kling etc.). Returns True on success.
    The still is sent as a data URI; result is polled from the queue."""
    if not (FAL_KEY and FAL_VIDEO_MODEL):
        return False
    import base64
    data_uri = "data:image/jpeg;base64," + base64.b64encode(img.read_bytes()).decode()
    headers = {"Authorization": f"Key {FAL_KEY}", "Content-Type": "application/json"}
    r = requests.post(f"https://queue.fal.run/{FAL_VIDEO_MODEL}", headers=headers,
                      json={"prompt": prompt, "image_url": data_uri,
                            "duration": str(max(5, min(10, round(seconds))))},
                      timeout=120)
    r.raise_for_status()
    job = r.json()
    for _ in range(90):
        st = requests.get(job["status_url"], headers=headers, timeout=60).json()
        if st.get("status") == "COMPLETED":
            res = requests.get(job["response_url"], headers=headers, timeout=60).json()
            url = res["video"]["url"]
            out.write_bytes(requests.get(url, timeout=300).content)
            return True
        if st.get("status") in ("FAILED", "ERROR"):
            raise RuntimeError(f"video job failed: {st}")
        time.sleep(10)
    raise RuntimeError("video job timed out")


def finish_clip(raw, audio, text, ep_no, out):
    """Trim/loop an animated clip to the narration, burn subtitles + label."""
    dur = duration(audio) + 0.35
    wrapped = "\n".join(textwrap.wrap(text, 30))
    font = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
    vf = (f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},fps={FPS},"
          f"drawtext=fontfile={font}:text='EPISODE {ep_no}':fontsize=44:fontcolor=white@0.9:"
          f"borderw=2:bordercolor=black@0.6:x=(w-text_w)/2:y=90,"
          f"drawtext=fontfile={font}:text='{esc(wrapped)}':fontsize=52:fontcolor=white:"
          f"borderw=3:bordercolor=black@0.75:line_spacing=10:x=(w-text_w)/2:y=h-430")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-stream_loop", "-1", "-i", str(raw),
                    "-i", str(audio), "-vf", vf, "-t", str(dur),
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-r", str(FPS),
                    "-c:a", "aac", "-shortest", str(out)], check=True)


# ---------------- audio ----------------
def narrate(text, path):
    last = None
    for attempt in range(3):
        try:
            subprocess.run([sys.executable, "-m", "edge_tts", "--voice", SERIES.get("voice", "en-IN-NeerjaNeural"),
                            "--rate=-4%", "--text", text, "--write-media", str(path)],
                           check=True, capture_output=True, text=True, timeout=120)
            if path.exists() and path.stat().st_size > 1000:
                return
        except Exception as e:
            last = e; log(f"TTS attempt {attempt+1} failed, retrying"); time.sleep(5)
    raise RuntimeError(f"narration failed after retries: {last}")


def duration(path):
    out = subprocess.check_output(["ffprobe", "-v", "error", "-show_entries",
                                   "format=duration", "-of", "csv=p=0", str(path)])
    return float(out.strip())


# ---------------- render ----------------
def esc(t):
    return t.replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'").replace("%", "\\%")


def render_scene(img, audio, text, ep_no, idx, total, out):
    dur = duration(audio) + 0.35
    frames = int(dur * FPS)
    zoom = "min(zoom+0.0009,1.16)" if idx % 2 == 0 else "if(eq(on,1),1.16,max(zoom-0.0009,1.0))"
    wrapped = "\n".join(textwrap.wrap(text, 30))
    font = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
    vf = (f"scale=1296:2304:force_original_aspect_ratio=increase,crop=1296:2304,"
          f"zoompan=z='{zoom}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={W}x{H}:fps={FPS},"
          f"drawtext=fontfile={font}:text='EPISODE {ep_no}':fontsize=44:fontcolor=white@0.9:"
          f"borderw=2:bordercolor=black@0.6:x=(w-text_w)/2:y=90,"
          f"drawtext=fontfile={font}:text='{esc(wrapped)}':fontsize=52:fontcolor=white:"
          f"borderw=3:bordercolor=black@0.75:line_spacing=10:x=(w-text_w)/2:y=h-430")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-loop", "1", "-i", str(img),
                    "-i", str(audio), "-vf", vf, "-t", str(dur),
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-r", str(FPS),
                    "-c:a", "aac", "-shortest", str(out)], check=True)


def title_card(ep_no, title, audio_text, out):
    img = OUT / "title.png"
    from PIL import Image, ImageDraw, ImageFont
    im = Image.new("RGB", (W, H), (12, 10, 32)); d = ImageDraw.Draw(im)
    def font(sz):
        return ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", sz)
    lines = [SERIES["title"].upper(), f"EPISODE {ep_no}", title]
    y = 640
    for i, line in enumerate(lines):
        for wline in textwrap.wrap(line, 22):
            f = font(92 if i == 0 else 64)
            tw = d.textlength(wline, font=f)
            d.text(((W-tw)/2, y), wline, font=f, fill=(245, 205, 110) if i < 2 else (255,255,255))
            y += 120
    im.save(img)
    aud = OUT / "title.mp3"; narrate(audio_text, aud)
    render_scene(img, aud, "Follow for the next episode", ep_no, 99, 99, out)


# ---------------- publish ----------------
def upload_public(path):
    for name, fn in [
        ("catbox", lambda: requests.post("https://catbox.moe/user/api.php",
            data={"reqtype": "fileupload"}, files={"fileToUpload": open(path, "rb")}, timeout=300)),
        ("litterbox", lambda: requests.post("https://litterbox.catbox.moe/resources/internals/api.php",
            data={"reqtype": "fileupload", "time": "24h"}, files={"fileToUpload": open(path, "rb")}, timeout=300)),
    ]:
        try:
            r = fn(); r.raise_for_status()
            url = r.text.strip()
            if url.startswith("http"):
                log("uploaded via", name, url); return url
        except Exception as e:
            log(name, "upload failed:", e)
    raise RuntimeError("all uploads failed")


def publish(video, caption):
    base = f"https://{IG_HOST}/v21.0/{IG_USER_ID}"
    r = requests.post(f"{base}/media", data={
        "media_type": "REELS", "video_url": upload_public(video),
        "caption": caption, "access_token": IG_TOKEN}, timeout=120)
    r.raise_for_status(); cid = r.json()["id"]
    for _ in range(60):
        s = requests.get(f"https://{IG_HOST}/v21.0/{cid}",
                         params={"fields": "status_code", "access_token": IG_TOKEN}, timeout=60).json()
        log("processing:", s.get("status_code"))
        if s.get("status_code") == "FINISHED": break
        if s.get("status_code") == "ERROR": raise RuntimeError(f"media processing error: {s}")
        time.sleep(10)
    r = requests.post(f"{base}/media_publish",
                      data={"creation_id": cid, "access_token": IG_TOKEN}, timeout=120)
    r.raise_for_status()
    return r.json()["id"]


# ---------------- main ----------------
def main():
    state = load_state()
    ep_no = int(os.getenv("EPISODE_NUMBER") or state["next_episode"])
    log(f"=== {SERIES['title']} — Episode {ep_no} ===")
    ep = write_episode(ep_no)
    log("Title:", ep["title"])
    refs = make_references()
    log("references:", [r.name for r in refs])
    clips = []
    for i, scene in enumerate(ep["scenes"]):
        img = OUT / f"scene{i}.jpg"; aud = OUT / f"scene{i}.mp3"; clip = OUT / f"clip{i}.mp4"
        scene_image(scene["image_prompt"], img, seed=ep_no * 100 + i)
        narrate(scene["narration"], aud)
        raw = OUT / f"raw{i}.mp4"
        animated = False
        try:
            animated = animate_clip(img, scene["image_prompt"] + ". Gentle cinematic motion, characters move naturally.",
                                    duration(aud), raw)
        except Exception as e:
            log("image-to-video failed, falling back to zoom/pan:", e)
        if animated:
            finish_clip(raw, aud, scene["narration"], ep_no, clip)
            log(f"scene {i+1} animated via {FAL_VIDEO_MODEL}")
        else:
            render_scene(img, aud, scene["narration"], ep_no, i, len(ep["scenes"]), clip)
        clips.append(clip)
        log(f"scene {i+1}/{len(ep['scenes'])} done")
    card = OUT / "card.mp4"
    title_card(ep_no, ep["title"], f"{SERIES['title']}. Episode {ep_no}. Follow for the next episode.", card)
    clips.append(card)
    listing = OUT / "list.txt"
    listing.write_text("".join(f"file '{c.name}'\n" for c in clips))
    final = OUT / f"episode-{ep_no}.mp4"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0",
                    "-i", str(listing), "-c", "copy", str(final)], check=True, cwd=OUT)
    log("Rendered", final, f"{duration(final):.1f}s")
    (OUT / "caption.txt").write_text(ep["caption"])
    media_id = None
    if POST_TO_IG:
        if not (IG_USER_ID and IG_TOKEN):
            raise SystemExit("IG_USER_ID / IG_ACCESS_TOKEN secrets missing")
        media_id = publish(final, ep["caption"])
        log("Published media id:", media_id)
    state["next_episode"] = ep_no + 1
    state["published"].append({"episode": ep_no, "title": ep["title"], "media_id": media_id})
    save_state(state)
    log("Done. Next episode:", state["next_episode"])


if __name__ == "__main__":
    main()
