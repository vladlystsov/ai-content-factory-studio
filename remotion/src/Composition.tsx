import React from "react";
import { AbsoluteFill, Sequence, useCurrentFrame, useVideoConfig, interpolate } from "remotion";
import type { MotionRenderInput, MotionScene } from "./types";

const clamp = (v: number, a: number, b: number) => Math.max(a, Math.min(b, v));

function TitleCard({ scene, palette }: { scene: MotionScene; palette: string[] }) {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const opacity = interpolate(frame, [0, 0.4 * fps], [0, 1], { extrapolateRight: "clamp" });
  const y = interpolate(frame, [0, 0.5 * fps], [30, 0], { extrapolateRight: "clamp" });
  return (
    <AbsoluteFill style={{ justifyContent: "center", alignItems: "center", color: palette[2] || "#fff", opacity }}>
      <div style={{ transform: `translateY(${y}px)`, textAlign: "center", padding: 60 }}>
        <div style={{ fontSize: 72, fontWeight: 800, lineHeight: 1.1 }}>{scene.text || ""}</div>
        <div style={{ marginTop: 18, fontSize: 34, opacity: 0.85 }}>{String(scene.data?.artist || "")}</div>
        {scene.data?.subtitle ? <div style={{ marginTop: 28, fontSize: 28, opacity: 0.75 }}>{String(scene.data.subtitle)}</div> : null}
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
    <AbsoluteFill style={{ justifyContent: "flex-end", alignItems: "center", padding: 80, color: palette[2] || "#fff", opacity: enter * exit }}>
      <div style={{ fontSize: 54, fontWeight: 700, textAlign: "center", textShadow: "0 4px 24px rgba(0,0,0,0.45)", maxWidth: 920 }}>
        {scene.text || ""}
      </div>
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
    case "outro_card": return <OutroCard scene={scene} palette={palette} />;
    default: return null;
  }
}

export const ACFMotion: React.FC<MotionRenderInput> = (input) => {
  const { fps } = useVideoConfig();
  const palette = (input.palette && input.palette.length ? input.palette : ["#2A3550", "#0B1018", "#E6EDF7"]);
  const bg0 = palette[0] || "#2A3550";
  const bg1 = palette[1] || "#0B1018";
  const scenes = (input.scenes || []).filter((s) => s.end_sec > s.start_sec);

  return (
    <AbsoluteFill style={{ background: `linear-gradient(180deg, ${bg0}, ${bg1})`, fontFamily: "Inter, Arial, sans-serif" }}>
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
