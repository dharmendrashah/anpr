import { useEffect } from "react";
import type { Rect } from "../lib/geometry";

/** The part of an `Image` that the zoom uses to learn the picture arrived. */
export interface Preloader {
  onload: ((event: Event) => void) | null;
  onerror: ((event: Event) => void) | null;
  src: string;
}

interface Props {
  imageUrl: string;
  imageWidth: number;
  imageHeight: number;
  rect: Rect;
  /** The picture can be read. A `div` background has no load event, so a preloader tells us. */
  onLoad?: () => void;
  onError?: () => void;
  makePreloader?: () => Preloader;
}

/**
 * The plate, enlarged, so it can be read on a phone. The full frame is 4 MP and the plate a few
 * hundred pixels: this shows just that part, using the same picture, with no extra download.
 */
export function PlateZoom({ imageUrl, imageWidth, imageHeight, rect, onLoad, onError, makePreloader = () => new Image() }: Props) {
  useEffect(() => {
    if (!onLoad && !onError) return;
    const loader = makePreloader();
    loader.onload = onLoad ?? null;
    loader.onerror = onError ?? null;
    loader.src = imageUrl;
    return () => {
      loader.onload = null;
      loader.onerror = null;
    };
    // one load per picture: the callbacks are read when it arrives
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [imageUrl]);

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
