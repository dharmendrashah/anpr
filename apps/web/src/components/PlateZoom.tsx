import type { Rect } from "../lib/geometry";

interface Props {
  imageUrl: string;
  imageWidth: number;
  imageHeight: number;
  rect: Rect;
}

/**
 * The plate, enlarged, so it can be read on a phone. The full frame is 4 MP and the plate a few
 * hundred pixels: this shows just that part, using the same picture, with no extra download.
 */
export function PlateZoom({ imageUrl, imageWidth, imageHeight, rect }: Props) {
  // a little margin around the box so the plate edge is not cut off
  const pad = 0.15;
  const w = rect.x2 - rect.x1;
  const h = rect.y2 - rect.y1;
  const x1 = Math.max(0, rect.x1 - w * pad);
  const y1 = Math.max(0, rect.y1 - h * pad);
  const x2 = Math.min(1, rect.x2 + w * pad);
  const y2 = Math.min(1, rect.y2 + h * pad);
  const cw = x2 - x1;
  const ch = y2 - y1;
  const aspect = (cw * imageWidth) / (ch * imageHeight);
  return (
    <div
      role="img"
      aria-label="Plate, enlarged"
      data-testid="plate-zoom"
      className="w-full rounded-md border bg-black"
      style={{
        aspectRatio: String(aspect),
        backgroundImage: `url(${imageUrl})`,
        backgroundRepeat: "no-repeat",
        backgroundSize: `${100 / cw}% ${100 / ch}%`,
        backgroundPosition: `${cw >= 1 ? 0 : (x1 / (1 - cw)) * 100}% ${ch >= 1 ? 0 : (y1 / (1 - ch)) * 100}%`,
      }}
    />
  );
}
