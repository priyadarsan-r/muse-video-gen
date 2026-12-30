# Animated Episodes — GitHub Actions → Instagram

One animated story episode per day, generated and posted automatically.

## What it does
1. Picks the next episode number from `data/state.json` (Episode 1, 2, 3…)
2. Gemini writes the episode: 7 scenes, narration, image prompts, caption,
   hook first line, cliffhanger ending
3. Generates a cinematic AI still per scene (same hero description every scene)
4. Narrates with edge-tts, renders 1080×1920 with slow zoom/pan per scene,
   subtitles, "EPISODE N" label and an end title card (FFmpeg)
5. Uploads and publishes as an Instagram Reel via the Graph API
6. Advances the episode counter and commits it back to the repo

## Setup (5 minutes)
1. Create a new GitHub repo and push these files (including `.github/`).
2. Repo → Settings → Secrets and variables → Actions → add:
   - `GEMINI_API_KEY` — script + scene images
   - `IG_USER_ID` — Instagram account ID of the posting account
   - `IG_ACCESS_TOKEN` — token with `instagram_business_content_publish`
3. Edit `series.json` to make the series yours: title, premise, hero, style, voice.
   Voices: `en-IN-NeerjaNeural` (English, India), `ta-IN-PallaviNeural` (Tamil),
   `hi-IN-SwaraNeural` (Hindi), `ml-IN-SobhanaNeural` (Malayalam).
4. Actions tab → "Daily Animated Episode" → Run workflow.
   First run: untick "Post to Instagram" to check the video artifact first.
5. After that it runs daily at 7:00 PM IST automatically.

## Honest limits
- The reference style (full character animation) is made with a paid
  image-to-video model (Kling/Higgsfield/Veo). This free pipeline animates
  AI stills with cinematic camera movement + narration + subtitles.
  It looks like a narrated animated story, not full character motion.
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
