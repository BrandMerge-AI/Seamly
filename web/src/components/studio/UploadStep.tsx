import React, { useRef, useState } from 'react';
import { Film, UploadCloud, X } from 'lucide-react';

export interface LocalVideo {
  file: File;
  url: string;
  duration?: number;
  width?: number;
  height?: number;
}

const OK_EXT = /\.(mp4|mov)$/i;
const fmtTime = (s?: number) => (s == null || !isFinite(s) ? '–' : `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, '0')}`);
const fmtSize = (b: number) => (b > 1e9 ? `${(b / 1e9).toFixed(1)} GB` : `${(b / 1e6).toFixed(1)} MB`);

export const UploadStep: React.FC<{
  video: LocalVideo | null;
  onChange: (v: LocalVideo | null) => void;
  onNext: () => void;
}> = ({ video, onChange, onNext }) => {
  const input = useRef<HTMLInputElement>(null);
  const [drag, setDrag] = useState(false);
  const [err, setErr] = useState('');

  const take = (f?: File) => {
    if (!f) return;
    if (!OK_EXT.test(f.name) && !/^video\/(mp4|quicktime)$/.test(f.type)) {
      setErr('Acceptăm doar fișiere video MP4 sau MOV.');
      return;
    }
    setErr('');
    if (video) URL.revokeObjectURL(video.url);
    onChange({ file: f, url: URL.createObjectURL(f) });
  };

  return (
    <div className="grid gap-6">
      {!video ? (
        <div
          onDragOver={(e) => {
            e.preventDefault();
            setDrag(true);
          }}
          onDragLeave={() => setDrag(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDrag(false);
            take(e.dataTransfer.files[0]);
          }}
          className={`card relative flex flex-col items-center justify-center gap-4 border-dashed px-6 py-16 text-center transition-all duration-300 sm:py-24 ${
            drag ? 'scale-[1.01] border-[var(--green)] bg-white/[.06]' : ''
          }`}
        >
          <div className="grid h-16 w-16 place-items-center rounded-2xl" style={{ background: 'var(--grad)' }}>
            <UploadCloud size={28} color="#fff" aria-hidden="true" />
          </div>
          <div>
            <p className="text-xl font-bold">Trage videoul aici</p>
            <p className="mt-1 text-sm text-[var(--muted)]">MP4 sau MOV, deja filmat. Nu refilmăm nimic.</p>
          </div>
          <button type="button" className="btn btn-ghost" onClick={() => input.current?.click()}>
            Alege fișier
          </button>
          <input
            ref={input}
            type="file"
            accept="video/mp4,video/quicktime,.mp4,.mov"
            className="sr-only"
            aria-label="Alege un video MP4 sau MOV"
            onChange={(e) => {
              take(e.target.files?.[0]);
              e.target.value = '';
            }}
          />
          {err && (
            <p role="alert" className="text-sm text-[#f0506e]">
              {err}
            </p>
          )}
        </div>
      ) : (
        <div className="card overflow-hidden p-3 sm:p-4">
          <div className="grid gap-4 md:grid-cols-[minmax(0,1fr)_260px]">
            <video
              src={video.url}
              controls
              playsInline
              className="max-h-[60vh] w-full rounded-2xl bg-black object-contain"
              onLoadedMetadata={(e) => {
                const v = e.currentTarget;
                onChange({ ...video, duration: v.duration, width: v.videoWidth, height: v.videoHeight });
              }}
            />
            <div className="flex flex-col gap-3 p-2">
              <div className="flex items-start gap-3">
                <Film size={18} className="mt-1 shrink-0 text-[var(--pink)]" aria-hidden="true" />
                <p className="break-all font-semibold">{video.file.name}</p>
              </div>
              <dl className="grid grid-cols-2 gap-2 font-mono text-xs">
                {[
                  ['Durată', fmtTime(video.duration)],
                  ['Rezoluție', video.width ? `${video.width}×${video.height}` : '–'],
                  ['Mărime', fmtSize(video.file.size)],
                  ['Format', video.width && video.height ? (video.height > video.width ? 'Vertical' : 'Orizontal') : '–'],
                ].map(([k, v]) => (
                  <div key={k} className="rounded-xl border border-[var(--line)] bg-white/[.03] p-2.5">
                    <dt className="text-[var(--dim)]">{k}</dt>
                    <dd className="mt-0.5 text-[var(--ink)]">{v}</dd>
                  </div>
                ))}
              </dl>
              <div className="mt-auto flex gap-2">
                <button type="button" className="btn btn-primary flex-1" onClick={onNext}>
                  Continuă
                </button>
                <button
                  type="button"
                  className="btn btn-ghost"
                  aria-label="Elimină videoul"
                  onClick={() => {
                    URL.revokeObjectURL(video.url);
                    onChange(null);
                  }}
                >
                  <X size={16} aria-hidden="true" />
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
