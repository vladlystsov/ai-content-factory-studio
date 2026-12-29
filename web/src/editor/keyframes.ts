export type VideoKeyframe = {
  time: number;
  opacity?: number | null;
  scale?: number | null;
  pos_x?: number | null;
  pos_y?: number | null;
  rotation?: number | null;
};

export type KeyframeTransform = {
  x: number;
  y: number;
  scale: number;
  rotation: number;
  opacity: number;
};

type KeyframeProp = "opacity" | "scale" | "pos_x" | "pos_y" | "rotation";

const PROP_TO_TRANSFORM: Record<KeyframeProp, keyof KeyframeTransform> = {
  opacity: "opacity",
  scale: "scale",
  pos_x: "x",
  pos_y: "y",
  rotation: "rotation",
};

function sampleProp(
  keyframes: VideoKeyframe[],
  prop: KeyframeProp,
  fallback: number,
  time: number,
): number {
  const points: Array<[number, number]> = [];
  for (const keyframe of keyframes) {
    const value = keyframe[prop];
    const t = Number(keyframe.time);
    if (value == null || !Number.isFinite(Number(value)) || !Number.isFinite(t)) continue;
    points.push([t, Number(value)]);
  }
  if (points.length === 0) return fallback;
  points.sort((a, b) => a[0] - b[0]);
  if (time <= points[0][0]) return points[0][1];
  if (time >= points[points.length - 1][0]) return points[points.length - 1][1];
  for (let i = 0; i < points.length - 1; i++) {
    const [t0, v0] = points[i];
    const [t1, v1] = points[i + 1];
    if (time >= t0 && time <= t1) {
      if (Math.abs(t1 - t0) < 1e-9) return v1;
      const ratio = (time - t0) / (t1 - t0);
      return v0 + (v1 - v0) * ratio;
    }
  }
  return points[points.length - 1][1];
}

/**
 * Linearly interpolate video-segment keyframes at segment-local `time` (seconds).
 * Properties without any keyframe keep the static segment value.
 */
export function sampleKeyframes(
  base: KeyframeTransform,
  keyframes: VideoKeyframe[] | null | undefined,
  time: number,
): KeyframeTransform {
  const list = keyframes ?? [];
  if (list.length === 0) return base;
  const out: KeyframeTransform = { ...base };
  for (const prop of Object.keys(PROP_TO_TRANSFORM) as KeyframeProp[]) {
    const target = PROP_TO_TRANSFORM[prop];
    out[target] = sampleProp(list, prop, base[target], time);
  }
  return out;
}

export function sortKeyframes(keyframes: VideoKeyframe[]): VideoKeyframe[] {
  return [...keyframes].sort((a, b) => Number(a.time) - Number(b.time));
}
