#!/usr/bin/env bash
# Low-memory render: short chunks, each in a fresh browser, retried on failure; finished chunks are kept, so a
# rerun resumes. Then the chunks are joined and the music is added with FFmpeg (same offset/fades as src/Video.tsx).
# Usage (from presentation/): bash scripts/render-chunks.sh
set -u
cd "$(dirname "$0")/.."
TOTAL=2595 STEP=150 MUSIC_START=30.25 DUR=86.5
mkdir -p out/chunks
npx remotion bundle --out-dir=out/bundle > /dev/null 2>&1 || { echo "bundle failed"; exit 1; }
: > out/chunks/list.txt
for ((s = 0; s < TOTAL; s += STEP)); do
  e=$((s + STEP - 1)); ((e >= TOTAL)) && e=$((TOTAL - 1))
  f=out/chunks/c$(printf %05d $s).mp4
  for try in 1 2 3; do
    [ -s "$f" ] && break
    npx remotion render out/bundle Seamly "$f.tmp.mp4" --frames=$s-$e --muted --concurrency=1 --crf=17 \
      --x264-preset=veryfast --offthreadvideo-cache-size-in-bytes=60000000 --offthreadvideo-threads=1 > "$f.log" 2>&1 \
      && mv "$f.tmp.mp4" "$f" || echo "chunk $s try $try failed: $(grep -oE 'Rendered [0-9]+/[0-9]+' "$f.log" | tail -1)"
  done
  [ -s "$f" ] || { echo "giving up at chunk $s"; exit 1; }
  echo "file '$(basename "$f")'" >> out/chunks/list.txt
  echo "frames $s-$e done"
done
ffmpeg -v error -y -f concat -safe 0 -i out/chunks/list.txt -c copy out/video-only.mp4 &&
ffmpeg -v error -y -i out/video-only.mp4 -ss $MUSIC_START -t $DUR -i public/music.mp3 -map 0:v -map 1:a -c:v copy \
  -af "volume=0.9,afade=t=in:d=0.67,afade=t=out:st=84.0:d=2.33" -c:a aac -b:a 192k -shortest -movflags +faststart \
  out/seamly-presentation.mp4 && ffprobe -v error -show_entries format=duration,size -of compact out/seamly-presentation.mp4
