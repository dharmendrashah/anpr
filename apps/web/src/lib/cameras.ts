import type { CameraRow, CameraValues } from "../api/types.gen";

export type SettingName = keyof CameraValues;

export interface SettingDef {
  name: SettingName;
  label: string;
  hint: string;
}

export const SETTINGS: SettingDef[] = [
  { name: "exposure_mode", label: "Exposure", hint: "Automatic lets the camera choose; manual keeps the shutter and gain below." },
  { name: "shutter", label: "Shutter", hint: "250 means 1/250 s. This camera may ignore it while Exposure is Manual (its Custom mode); the limits below are what hold it." },
  { name: "gain", label: "Gain", hint: "Brightens a dark picture and adds grain. Same caveat as the shutter." },
  { name: "shutter_slowest", label: "Slowest shutter allowed", hint: "500 means never slower than 1/500 s, so a moving plate cannot smear. The camera was found at 30 (1/30 s)." },
  { name: "gain_max", label: "Highest gain allowed", hint: "Caps how bright and grainy the camera may get. The camera was found at 100." },
  { name: "day_night", label: "Day/Night mode", hint: "Automatic switches to black and white with infrared when it is dark. Day stays in colour and never uses the infrared filter. Blank leaves it as it is." },
  { name: "noise_2d", label: "Noise reduction 2D", hint: "Smooths grain inside one frame." },
  { name: "noise_3d", label: "Noise reduction 3D", hint: "Smooths grain across frames. Too much smears a moving plate." },
  { name: "sharpness", label: "Sharpness", hint: "" },
  { name: "bitrate", label: "Bitrate (Kbps)", hint: "Main stream only. More bits keep the plate letters clear but fill the recording storage faster." },
];

/** Editor templates: they fill the form, nothing reaches the camera until Save. */
export const PRESETS: { label: string; values: Partial<CameraValues> }[] = [
  { label: "Day plate", values: { exposure_mode: "automatic", noise_3d: 64, bitrate: 6144 } },
  {
    label: "Night plate",
    values: { exposure_mode: "manual", shutter: 500, gain: 25, noise_2d: 100, noise_3d: 40, sharpness: 128, bitrate: 6144 },
  },
];

export const STATUS: Record<string, { label: string; tone: "default" | "secondary" | "destructive" }> = {
  applied: { label: "Applied", tone: "default" },
  applying: { label: "Applying", tone: "secondary" },
  waiting: { label: "Waiting for the gate", tone: "secondary" },
  drift: { label: "Changed by hand", tone: "destructive" },
  failed: { label: "Last change failed", tone: "destructive" },
  unreachable: { label: "Camera not reachable", tone: "destructive" },
  no_control: { label: "Not a live camera", tone: "secondary" },
  update_gate: { label: "Update the gate software", tone: "secondary" },
};

/** A setting left blank is not changed, and one the gate could not read is not compared. */
export const changedNames = (wanted: CameraValues, found: CameraValues): SettingName[] =>
  SETTINGS.map((s) => s.name).filter((name) => (wanted[name] ?? null) !== null && wanted[name] !== found[name]);

export const cameraKey = (row: Pick<CameraRow, "device_id" | "camera_id">) => `${row.device_id}/${row.camera_id}`;
