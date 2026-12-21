import { memo, useEffect, useRef, useState } from "react";

type Props = {
  src: string;
  assetId?: string;
  height?: number;
  volume?: number;
  fadeInSec?: number;
  fadeOutSec?: number;
  durationSec?: number;
  className?: string;
};

const peakCache = new Map<string, number[]>();
const inflight = new Map<string, Promise<number[]>>();

function assetIdFromSrc(src: string): string | null {
  const match = /\/api\/assets\/([^/?#]+)\//.exec(src);
  return match ? decodeURIComponent(match[1]) : null;
}

async function loadServerPeaks(assetId: string, bars: number): Promise<number[]> {
  const res = await fetch(
    `/api/assets/${encodeURIComponent(assetId)}/waveform?bars=${bars}`,
    { credentials: "include" },
  );
  if (!res.ok) throw new Error(`waveform ${res.status}`);
  const payload = (await res.json()) as { peaks?: unknown };
  if (!Array.isArray(payload.peaks)) throw new Error("waveform invalid payload");
  return payload.peaks.map((value) => {
    const n = Number(value);
    return Number.isFinite(n) ? Math.max(0, Math.min(1, n)) : 0;
  });
}

async function loadClientPeaks(src: string, bars: number): Promise<number[]> {
  const res = await fetch(src, { credentials: "include" });
  if (!res.ok) throw new Error(`audio ${res.status}`);
  const buf = await res.arrayBuffer();
  const Ctx = window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
  const ctx = new Ctx();
  try {
    const audio = await ctx.decodeAudioData(buf.slice(0));
    const channels = [];
    for (let c = 0; c < audio.numberOfChannels; c++) channels.push(audio.getChannelData(c));
    const total = audio.length;
    const block = Math.max(1, Math.floor(total / bars));
    const peaks: number[] = [];
    for (let i = 0; i < bars; i++) {
      const start = i * block;
      const end = Math.min(total, start + block);
      let sum = 0;
      let count = 0;
      for (let j = start; j < end; j += Math.max(1, Math.floor(block / 32))) {
        let s = 0;
        for (let c = 0; c < channels.length; c++) s += Math.abs(channels[c][j] || 0);
        sum += s / Math.max(1, channels.length);
        count++;
      }
      peaks.push(count ? sum / count : 0);
    }
    const max = Math.max(0.001, ...peaks);
    return peaks.map((v) => Math.min(1, v / max));
  } finally {
    void ctx.close().catch(() => undefined);
  }
}

async function loadPeaks(src: string, bars = 160, preferredAssetId?: string): Promise<number[]> {
  const key = `${src}|${bars}`;
  const cached = peakCache.get(key);
  if (cached) return cached;
  const ex = inflight.get(key);
  if (ex) return ex;
  const p = (async () => {
    let peaks: number[] | null = null;
    const assetId = preferredAssetId || assetIdFromSrc(src);
    if (assetId) {
      // Server-side peaks: built once by FFmpeg (or stdlib for WAV) and cached
      // on disk, so the browser never downloads/decodes the whole media file.
      try {
        peaks = await loadServerPeaks(assetId, bars);
      } catch {
        peaks = null;
      }
    }
    if (!peaks) peaks = await loadClientPeaks(src, bars);
    peakCache.set(key, peaks);
    return peaks;
  })().finally(() => { inflight.delete(key); });
  inflight.set(key, p);
  return p;
}

export const Waveform = memo(function Waveform({ src, assetId, height = 48, volume = 1, fadeInSec = 0, fadeOutSec = 0, durationSec = 0, className }: Props) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const [peaks, setPeaks] = useState<number[] | null>(() => peakCache.get(`${src}|160`) ?? null);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    if (!src) { setPeaks(null); return; }
    const key = `${src}|160`;
    const cached = peakCache.get(key);
    if (cached) { setPeaks(cached); setErr(null); return; }
    setErr(null);
    void loadPeaks(src, 160, assetId).then((p) => { if (!cancelled) setPeaks(p); }).catch((e) => { if (!cancelled) setErr(e instanceof Error ? e.message : "waveform error"); });
    return () => { cancelled = true; };
  }, [src, assetId]);

  useEffect(() => {
    const c = canvasRef.current;
    if (!c) return;
    const w = Math.max(80, Math.floor(c.clientWidth || 300));
    const h = Math.max(20, Math.floor(height));
    if (c.width !== w) c.width = w;
    if (c.height !== h) c.height = h;
    const ctx = c.getContext("2d");
    if (!ctx) return;
    ctx.clearRect(0, 0, w, h);
    ctx.fillStyle = "rgba(255,255,255,0.03)";
    ctx.fillRect(0, 0, w, h);

    const gain = Math.max(0, Math.min(4, volume));
    const dur = Math.max(0.001, durationSec || 1);

    const gainAt = (x: number) => {
      const t = (x / Math.max(1, w - 1)) * dur;
      let g = gain;
      if (fadeInSec > 0 && t < fadeInSec) g *= (t / fadeInSec);
      if (fadeOutSec > 0 && t > dur - fadeOutSec) g *= Math.max(0, (dur - t) / fadeOutSec);
      return Math.max(0, Math.min(1.2, g));
    };

    // gain envelope line
    ctx.strokeStyle = "rgba(255, 210, 90, 0.85)";
    ctx.lineWidth = 1;
    ctx.beginPath();
    for (let x = 0; x < w; x++) {
      const g = gainAt(x);
      const y = h - (Math.min(1.2, g) / 1.2) * (h - 4) - 2;
      if (x === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
    }
    ctx.stroke();

    const bars = peaks ?? [];
    for (let x = 0; x < w; x++) {
      const p = bars.length ? bars[Math.min(bars.length - 1, Math.floor((x / w) * bars.length))] : 0.05;
      const g = gainAt(x);
      const amp = Math.max(1, p * (h - 4) * Math.min(1.2, Math.max(0.2, g)));
      ctx.fillStyle = "rgba(120, 220, 180, 0.85)";
      ctx.fillRect(x, h - 2 - amp, 1, amp);
    }

    if (!peaks && !err) {
      ctx.fillStyle = "rgba(255,255,255,0.35)";
      ctx.font = "11px sans-serif";
      ctx.fillText("Загрузка waveform...", 8, 14);
    }
    if (err) {
      ctx.fillStyle = "rgba(255,140,140,0.7)";
      ctx.font = "11px sans-serif";
      ctx.fillText("Waveform недоступна", 8, 14);
    }
  }, [peaks, err, height, volume, fadeInSec, fadeOutSec, durationSec]);

  return <canvas ref={canvasRef} className={className} style={{ width: "100%", height, display: "block" }} />;
});
