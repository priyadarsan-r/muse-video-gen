# Animated Episodes — GitHub Actions → Instagram

One animated story episode per day, generated and posted automatically.

## What it does
1. Picks the next episode number from `data/state.json` (Episode 1, 2, 3…)
2. Gemini writes the episode: 7 scenes, narration, image prompts, caption,
   hook first line, cliffhanger ending
3. Generates a character reference sheet + setting reference (consistency
   anchors), then a cinematic AI still per scene from them
4. Animates each still into a short clip with an image-to-video model
   (Kling via fal.ai) when FAL_KEY is set; otherwise cinematic zoom/pan
5. Narrates with edge-tts, burns subtitles + "EPISODE N" label, joins clips
   with FFmpeg and adds an end title card, 1080×1920
5. Uploads and publishes as an Instagram Reel via the Graph API
6. Advances the episode counter and commits it back to the repo

## Setup (5 minutes)
1. Create a new GitHub repo and push these files (including `.github/`).
2. Repo → Settings → Secrets and variables → Actions → add:
   - `GEMINI_API_KEY` — script + scene images
   - `IG_USER_ID` — Instagram account ID of the posting account
   - `IG_ACCESS_TOKEN` — token with `instagram_business_content_publish`
   - `FAL_KEY` + `FAL_VIDEO_MODEL` — optional, for real character animation
     (e.g. a Kling image-to-video model id from fal.ai; paid per clip)
3. Edit `series.json` to make the series yours: title, premise, hero, style, voice.
   Voices: `en-IN-NeerjaNeural` (English, India), `ta-IN-PallaviNeural` (Tamil),
   `hi-IN-SwaraNeural` (Hindi), `ml-IN-SobhanaNeural` (Malayalam).
4. Actions tab → "Daily Animated Episode" → Run workflow.
   First run: untick "Post to Instagram" to check the video artifact first.
5. After that it runs daily at 7:00 PM IST automatically.

## Honest limits
- Full character animation needs a paid image-to-video API (Kling via
  fal.ai, Veo, Higgsfield) — GitHub Actions has no GPU. With FAL_KEY set,
  this pipeline matches the sample process. Without it, scenes use
  cinematic zoom/pan over AI stills and still post automatically.
- Character consistency comes from repeating the hero description in every
  image prompt; it is good, not perfect. A paid image/video API improves it.
- If Gemini image generation is unavailable on your key, the pipeline falls
  back automatically (check the run log for which engine was used).
- Make the series your own: don't reuse another channel's character,
  title or storylines.

## Files
- `main.py` — the whole pipeline
- `series.json` — your series bible (edit this)
- `data/state.json` — episode counter (auto-updated)
- `.github/workflows/episode.yml` — daily schedule + manual run
