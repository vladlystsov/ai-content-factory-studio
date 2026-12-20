import React from "react";
import { AbsoluteFill, Sequence, interpolate, useCurrentFrame, useVideoConfig } from "remotion";
import type { MotionRenderInput, MotionScene } from "./types";

function TitleCard({ scene, palette }: { scene: MotionScene; palette: string[] }) {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const opacity = interpolate(frame, [0, 0.4 * fps], [0, 1], { extrapolateRight: "clamp" });
  const y = interpolate(frame, [0, 0.5 * fps], [30, 0], { extrapolateRight: "clamp" });
  const accent = palette[0] || "#5A1A6A";
  return (
    <AbsoluteFill style={{ justifyContent: "center", alignItems: "center", color: palette[2] || "#fff", opacity }}>
      <div style={{ position: "absolute", inset: 0, background: `linear-gradient(180deg, ${accent}55, transparent 35%, transparent 70%, ${accent}44)` }} />
      <div style={{ transform: `translateY(${y}px)`, textAlign: "center", padding: 60 }}>
        <div style={{ fontSize: 72, fontWeight: 800, lineHeight: 1.1, textShadow: "0 6px 28px rgba(0,0,0,0.5)" }}>{scene.text || ""}</div>
        <div style={{ marginTop: 18, fontSize: 34, opacity: 0.9, textShadow: "0 4px 18px rgba(0,0,0,0.45)" }}>{String(scene.data?.artist || "")}</div>
        {scene.data?.subtitle ? <div style={{ marginTop: 28, fontSize: 28, opacity: 0.82, color: palette[2] || "#fff" }}>{String(scene.data.subtitle)}</div> : null}
      </div>
    </AbsoluteFill>
  );
}

function LyricLine({ scene, palette }: { scene: MotionScene; palette: string[] }) {
  const frame = useCurrentFrame();
  const { fps, durationInFrames } = useVideoConfig();
  const enter = interpolate(frame, [0, 0.2 * fps], [0, 1], { extrapolateRight: "clamp" });
  const exit = interpolate(frame, [Math.max(0, durationInFrames - 0.2 * fps), durationInFrames], [1, 0], { extrapolateLeft: "clamp" });
  return (
    <AbsoluteFill style={{ justifyContent: "flex-end", alignItems: "center", padding: "0 80px 140px", color: palette[2] || "#fff", opacity: enter * exit }}>
      <div style={{
        fontSize: 54,
        fontWeight: 700,
        textAlign: "center",
        lineHeight: 1.2,
        textShadow: "0 4px 24px rgba(0,0,0,0.65)",
        maxWidth: 920,
        padding: "18px 28px",
        borderRadius: 18,
        background: "rgba(0,0,0,0.22)",
      }}>
        {scene.text || ""}
      </div>
    </AbsoluteFill>
  );
}

function LowerThird({ scene, palette }: { scene: MotionScene; palette: string[] }) {
  const frame = useCurrentFrame();
  const { fps, durationInFrames } = useVideoConfig();
  const enter = interpolate(frame, [0, 0.25 * fps], [0, 1], { extrapolateRight: "clamp" });
  const exit = interpolate(frame, [Math.max(0, durationInFrames - 0.25 * fps), durationInFrames], [1, 0], { extrapolateLeft: "clamp" });
  const x = interpolate(frame, [0, 0.25 * fps], [-40, 0], { extrapolateRight: "clamp" });
  const accent = palette[0] || "#5A1A6A";
  return (
    <AbsoluteFill style={{ justifyContent: "flex-start", alignItems: "flex-start", padding: 56, opacity: enter * exit }}>
      <div style={{ transform: `translateX(${x}px)`, background: "rgba(0,0,0,0.28)", borderLeft: `8px solid ${accent}`, padding: "16px 22px", borderRadius: 10, color: palette[2] || "#fff", maxWidth: 760 }}>
        <div style={{ fontSize: 18, letterSpacing: 2, opacity: 0.8, marginBottom: 6 }}>{String(scene.data?.label || "INFO")}</div>
        <div style={{ fontSize: 34, fontWeight: 700, lineHeight: 1.2 }}>{scene.text || ""}</div>
      </div>
    </AbsoluteFill>
  );
}

function ProgressBar({ scene, palette }: { scene: MotionScene; palette: string[] }) {
  const frame = useCurrentFrame();
  const { durationInFrames } = useVideoConfig();
  const progress = durationInFrames <= 1 ? 1 : frame / (durationInFrames - 1);
  const accent = palette[0] || "#5A1A6A";
  const fg = palette[2] || "#F2D14E";
  const sections = Array.isArray(scene.data?.sections) ? (scene.data?.sections as Array<any>) : [];
  const total = Math.max(0.001, (scene.end_sec - scene.start_sec));
  return (
    <AbsoluteFill>
      <div style={{ position: "absolute", left: 40, right: 40, bottom: 42, height: 8, borderRadius: 999, background: "rgba(255,255,255,0.18)" }}>
        <div style={{ width: `${Math.max(0, Math.min(100, progress * 100))}%`, height: "100%", borderRadius: 999, background: `linear-gradient(90deg, ${accent}, ${fg})` }} />
        {sections.map((s: any, i: number) => {
          const start = Number(s?.start_sec ?? 0);
          const left = Math.max(0, Math.min(100, (start / total) * 100));
          return <div key={i} style={{ position: "absolute", left: `${left}%`, top: -3, width: 2, height: 14, background: "rgba(255,255,255,0.35)" }} />;
        })}
      </div>
    </AbsoluteFill>
  );
}

function BeatPulse({ scene, palette }: { scene: MotionScene; palette: string[] }) {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const t = frame / fps;
  const beats = Array.isArray(scene.data?.beats) ? (scene.data?.beats as number[]).filter((b) => typeof b === "number") : [];
  // find nearest previous beat
  let nearest = -999;
  for (let i = 0; i < beats.length; i++) {
    const b = beats[i];
    if (b <= t) nearest = b;
    else if (b > t + 1) break;
  }
  const dt = t - nearest;
  const pulse = dt >= 0 && dt < 0.18 ? (1 - dt / 0.18) : 0;
  const accent = palette[0] || "#5A1A6A";
  return (
    <AbsoluteFill style={{ justifyContent: "center", alignItems: "center" }}>
      <div style={{
        position: "absolute",
        width: 420,
        height: 420,
        borderRadius: "50%",
        border: `4px solid ${accent}`,
        opacity: pulse * 0.18,
        transform: `scale(${1 + pulse * 0.08})`,
      }} />
    </AbsoluteFill>
  );
}

function OutroCard({ scene, palette }: { scene: MotionScene; palette: string[] }) {
  return <TitleCard scene={scene} palette={palette} />;
}

function SceneView({ scene, palette }: { scene: MotionScene; palette: string[] }) {
  switch (scene.template) {
    case "title_card": return <TitleCard scene={scene} palette={palette} />;
    case "lyric_line": return <LyricLine scene={scene} palette={palette} />;
    case "lower_third": return <LowerThird scene={scene} palette={palette} />;
    case "progress_bar": return <ProgressBar scene={scene} palette={palette} />;
    case "beat_pulse": return <BeatPulse scene={scene} palette={palette} />;
    case "outro_card": return <OutroCard scene={scene} palette={palette} />;
    default: return null;
  }
}

export const ACFMotion: React.FC<MotionRenderInput> = (input) => {
  const { fps } = useVideoConfig();
  const palette = (input.palette && input.palette.length ? input.palette : ["#2A3550", "#0B1018", "#E6EDF7"]);
  const scenes = (input.scenes || []).filter((s) => s.end_sec > s.start_sec);

  return (
    <AbsoluteFill style={{ backgroundColor: "transparent", fontFamily: "Inter, Arial, sans-serif" }}>
      {scenes.map((scene) => {
        const from = Math.max(0, Math.round(scene.start_sec * fps));
        const durationInFrames = Math.max(1, Math.round((scene.end_sec - scene.start_sec) * fps));
        return (
          <Sequence key={scene.id} from={from} durationInFrames={durationInFrames}>
            <SceneView scene={scene} palette={palette} />
          </Sequence>
        );
      })}
    </AbsoluteFill>
  );
};
