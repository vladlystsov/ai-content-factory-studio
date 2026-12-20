export type MotionScene = {
  id: string;
  template: "title_card" | "lyric_line" | "progress_bar" | "beat_pulse" | "lower_third" | "outro_card";
  start_sec: number;
  end_sec: number;
  text?: string | null;
  data?: Record<string, unknown>;
};

export type MotionRenderInput = {
  schema_version: number;
  track_id: string;
  title?: string | null;
  artist?: string | null;
  duration_sec: number;
  fps: number;
  resolution: [number, number];
  mood?: string | null;
  palette?: string[];
  audio_asset_id?: string | null;
  lyrics?: Array<{ id?: string; start_sec: number; end_sec: number; text: string }>;
  beats?: number[];
  sections?: Array<{ label: string; start_sec: number; end_sec: number }>;
  promo?: Record<string, unknown> | null;
  scenes?: MotionScene[];
};
