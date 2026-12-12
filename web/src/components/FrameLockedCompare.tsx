import React, { forwardRef, useEffect, useImperativeHandle, useRef, useState } from 'react';

/**
 * Before/after from ONE video file whose left half is "before" and right half is "after" (same size, same frames).
 * Every displayed frame is drawn from a single decoded frame, so the two sides can never drift apart
 * (two <video> elements buffer and seek independently and do drift).
 * mode "split": before on the left of `split` %, after on the right. mode "side": the two halves next to each other.
 */
interface Props {
  src: string;
  poster?: string;
  split?: number;
  mode?: 'split' | 'side';
  playing?: boolean;
  loop?: boolean;
  muted?: boolean;
  className?: string;
  label: string;
  onTime?: (t: number, duration: number) => void;
  onPlayState?: (playing: boolean) => void;
}

type FrameVideo = HTMLVideoElement & { requestVideoFrameCallback?: (cb: () => void) => number; cancelVideoFrameCallback?: (h: number) => void };

export const FrameLockedCompare = forwardRef<HTMLVideoElement, Props>(function FrameLockedCompare(
  { src, poster, split = 50, mode = 'split', playing, loop = true, muted = true, className, label, onTime, onPlayState },
  ref,
) {
  const video = useRef<FrameVideo>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const opts = useRef({ split, mode });
  opts.current = { split, mode };
  const [drawn, setDrawn] = useState(false);
  useImperativeHandle(ref, () => video.current as HTMLVideoElement);

  const draw = () => {
    const v = video.current, c = canvas.current;
    if (!v || !c || v.readyState < 2 || !v.videoWidth) return;
    const half = v.videoWidth / 2, h = v.videoHeight;
    const side = opts.current.mode === 'side';
    const w = side ? v.videoWidth : half;
    if (c.width !== w || c.height !== h) { c.width = w; c.height = h; }
    const ctx = c.getContext('2d');
    if (!ctx) return;
    if (side) {
      ctx.drawImage(v, 0, 0);
    } else {
      const sx = Math.round((half * Math.min(100, Math.max(0, opts.current.split))) / 100);
      if (sx < half) ctx.drawImage(v, half + sx, 0, half - sx, h, sx, 0, half - sx, h); // after, right of the split
      if (sx > 0) ctx.drawImage(v, 0, 0, sx, h, 0, 0, sx, h); // before, left of the split (same decoded frame)
    }
    if (!drawn) setDrawn(true);
  };

  // Redraw on every new video frame (requestVideoFrameCallback), or every animation frame as a fallback.
  useEffect(() => {
    const v = video.current;
    if (!v) return;
    let handle = 0, raf = 0, alive = true;
    if (v.requestVideoFrameCallback) {
      const cb = () => { if (!alive) return; draw(); handle = v.requestVideoFrameCallback!(cb); };
      handle = v.requestVideoFrameCallback(cb);
    } else {
      const loopFn = () => { if (!alive) return; draw(); raf = requestAnimationFrame(loopFn); };
      raf = requestAnimationFrame(loopFn);
    }
    return () => { alive = false; if (handle) v.cancelVideoFrameCallback?.(handle); cancelAnimationFrame(raf); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [src]);

  useEffect(draw, [split, mode]); // dragging while paused must still update

  useEffect(() => {
    const v = video.current;
    if (!v || playing === undefined) return;
    if (playing) v.play().catch(() => {});
    else v.pause();
  }, [playing, src]);

  useEffect(() => { if (video.current) video.current.muted = muted; }, [muted]);

  const fill = 'absolute inset-0 h-full w-full object-cover';
  return (
    <div className={className || 'relative'}>
      {/* The video stays laid out (not display:none) so browsers keep decoding it; the canvas covers it. */}
      <video
        ref={video}
        src={src}
        muted={muted}
        loop={loop}
        playsInline
        preload="auto"
        aria-hidden="true"
        className={`${fill} opacity-0`}
        onLoadedData={draw}
        onSeeked={draw}
        onTimeUpdate={(e) => onTime?.(e.currentTarget.currentTime, e.currentTarget.duration || 0)}
        onLoadedMetadata={(e) => onTime?.(0, e.currentTarget.duration || 0)}
        onPlay={() => onPlayState?.(true)}
        onPause={() => onPlayState?.(false)}
      />
      {poster && !drawn && <img src={poster} alt="" aria-hidden="true" className={fill} />}
      <canvas ref={canvas} role="img" aria-label={label} className={`${fill} ${mode === 'side' ? '!object-contain' : ''}`} />
    </div>
  );
});
