import { render } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { PlateZoom, type Preloader } from "./PlateZoom";

const rect = { x1: 0.4, y1: 0.4, x2: 0.6, y2: 0.5 };

function recorder() {
  const made: Preloader[] = [];
  const makePreloader = () => {
    const one: Preloader = { onload: null, onerror: null, src: "" };
    made.push(one);
    return one;
  };
  return { made, makePreloader };
}

describe("PlateZoom preloader", () => {
  it("loads each picture once, not on every redraw, and again when the address changes", () => {
    const { made, makePreloader } = recorder();
    const onLoad = vi.fn();
    const props = { imageWidth: 100, imageHeight: 50, rect, onLoad, makePreloader };
    const { rerender } = render(<PlateZoom imageUrl="https://x/a.jpg" {...props} />);
    rerender(<PlateZoom imageUrl="https://x/a.jpg" {...props} />);
    expect(made.map((one) => one.src)).toEqual(["https://x/a.jpg"]);
    rerender(<PlateZoom imageUrl="https://x/b.jpg" {...props} />);
    expect(made.map((one) => one.src)).toEqual(["https://x/a.jpg", "https://x/b.jpg"]);
  });

  it("tells the page when the picture arrives or fails", () => {
    const { made, makePreloader } = recorder();
    const onLoad = vi.fn();
    const onError = vi.fn();
    render(<PlateZoom imageUrl="https://x/a.jpg" imageWidth={100} imageHeight={50} rect={rect} onLoad={onLoad} onError={onError} makePreloader={makePreloader} />);
    made[0]?.onload?.(new Event("load"));
    expect(onLoad).toHaveBeenCalledTimes(1);
    made[0]?.onerror?.(new Event("error"));
    expect(onError).toHaveBeenCalledTimes(1);
  });

  it("makes no preloader when nobody listens", () => {
    const { made, makePreloader } = recorder();
    render(<PlateZoom imageUrl="https://x/a.jpg" imageWidth={100} imageHeight={50} rect={rect} makePreloader={makePreloader} />);
    expect(made).toHaveLength(0);
  });

  it("stops listening when it goes away", () => {
    const { made, makePreloader } = recorder();
    const onLoad = vi.fn();
    const { unmount } = render(<PlateZoom imageUrl="https://x/a.jpg" imageWidth={100} imageHeight={50} rect={rect} onLoad={onLoad} makePreloader={makePreloader} />);
    unmount();
    made[0]?.onload?.(new Event("load"));
    expect(onLoad).not.toHaveBeenCalled();
  });
});
