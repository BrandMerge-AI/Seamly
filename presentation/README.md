# Seamly presentation video (Remotion)

A ~86 s, 1920×1080, 30 fps pitch video built as code with [Remotion](https://www.remotion.dev) (React → MP4).
It uses the website's look (`web/src/index.css` tokens, Satoshi + JetBrains Mono, the chain logo) and real
screenshots of the running site.

## Scenes (`src/scenes.tsx`, timing in `src/Video.tsx`)

| # | Scene | Content |
|---|---|---|
| 1 | Intro | Chain logo draws itself, "Seamly", tagline |
| 2 | Mission | "Simplificăm editarea video cu 80%, eliminăm blocajele și conectăm creatorii cu branduri internaționale." |
| 3 | Problem | The original hackathon clip in a phone frame |
| 4 | Magic | Before/after split from `public/compare.mp4` + the 4 pipeline stages |
| 5 | Platform | Scroll through the real homepage |
| 6 | Studio | Upload → processing → result screenshots |
| 7 | Agent | The Agent AI writing a Beach, Please! brief |
| 8 | Campaigns | 12 example campaigns with Beach, Please! and its sponsors (same as `web/src/data/discover.ts`) |
| 9 | SCOP | +85% viteză, +300% conținut, +50% timp creativ, +40% eficiență globală, +100% aliniere |
| 10 | Outro | Logo, tagline, "0 refilmări · 0 editori · livrare în maxim 1 oră" |

The before/after uses the two halves of one file (`compare.mp4`: left = original, right = AI). Remotion extracts
the exact frame for every video element, so the split is frame-locked in the render.

## Run

```powershell
npm ci
# 1. screenshots: start the site first (cd ../web; npm run dev), then
npm run capture            # writes public/shots/*.png (git-ignored)
# 2. the demo clip
# phone-size halves of the demo clip (used by the before/after scenes)
ffmpeg -i ..\web\public\demo\compare.mp4 -vf "crop=720:1280:0:0,scale=500:888" -an public\before.mp4
ffmpeg -i ..\web\public\demo\compare.mp4 -vf "crop=720:1280:720:0,scale=500:888" -an public\after.mp4
# music: copy the track to public\music.mp3 (git-ignored)
# 3. preview / render
npm run studio             # live preview in the browser
npm run render             # out/seamly-presentation.mp4 (needs plenty of free memory)
bash scripts/render-chunks.sh  # low-memory alternative: resumable 150-frame chunks, then FFmpeg adds the music
```

- `--concurrency=2` keeps memory use low (the laptop also runs the heavy node and LM Studio).
- Fonts load from Fontshare / Google Fonts at render time, so rendering needs internet.
- Soundtrack: `public/music.mp3` (git-ignored; the organisers allowed any music), started 30.25 s in
  (`MUSIC_START` in `src/Video.tsx`) so the drop lands on the before/after sweep; fades in and out.
- Licence: Remotion is free for individuals and companies of up to 3 people; larger teams need a company licence
  (https://www.remotion.dev/docs/license).
