import React from "react";
import { Composition } from "remotion";
import { ACFMotion } from "./Composition";
import type { MotionRenderInput } from "./types";

const defaultProps: MotionRenderInput = {
  schema_version: 1,
  track_id: "demo",
  title: "Demo Track",
  artist: "Artist",
  duration_sec: 20,
  fps: 30,
  resolution: [1080, 1920],
  mood: "neutral",
  palette: ["#2A3550", "#0B1018", "#E6EDF7"],
  lyrics: [],
  beats: [],
  sections: [],
  promo: null,
  scenes: [
    { id: "scene-title", template: "title_card", start_sec: 0, end_sec: 3, text: "Demo Track", data: { artist: "Artist" } },
    { id: "scene-outro", template: "outro_card", start_sec: 17, end_sec: 20, text: "Demo Track", data: { artist: "Artist" } },
  ],
};

export const RemotionRoot: React.FC = () => {
  const fps = defaultProps.fps;
  const durationInFrames = Math.max(1, Math.round(defaultProps.duration_sec * fps));
  return (
    <Composition
      id="ACFMotion"
      component={ACFMotion}
      durationInFrames={durationInFrames}
      fps={fps}
      width={defaultProps.resolution[0]}
      height={defaultProps.resolution[1]}
      defaultProps={defaultProps}
      calculateMetadata={({ props }) => {
        const p = props as MotionRenderInput;
        return {
          fps: p.fps,
          durationInFrames: Math.max(1, Math.round(p.duration_sec * p.fps)),
          width: p.resolution[0],
          height: p.resolution[1],
        };
      }}
    />
  );
};
