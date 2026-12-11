import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { EditableBox } from "../lib/editableBox";
import { BoxEditor } from "./BoxEditor";

const existing: EditableBox = {
  classId: 0,
  rect: { x1: 0.2, y1: 0.2, x2: 0.4, y2: 0.4 },
  origin: "ai",
  confidence: 0.9,
};

function setup(boxes: EditableBox[] = [], selected: number | null = null) {
  const onChange = vi.fn();
  const onSelect = vi.fn();
  render(
    <BoxEditor
      imageUrl="https://img/x.jpg"
      boxes={boxes}
      selected={selected}
      drawClass={1}
      onChange={onChange}
      onSelect={onSelect}
    />,
  );
  const surface = screen.getByTestId("box-surface");
  // jsdom has no layout: pretend the surface is 1000 x 500 pixels at the page origin
  surface.getBoundingClientRect = () => ({ left: 0, top: 0, width: 1000, height: 500 }) as DOMRect;
  const at = (x: number, y: number) => ({ clientX: x * 1000, clientY: y * 500, pointerId: 1 });
  return { surface, onChange, onSelect, at };
}

describe("BoxEditor", () => {
  it("draws a new box of the chosen class by dragging on empty space", () => {
    const { surface, onChange, onSelect, at } = setup();
    fireEvent.pointerDown(surface, at(0.1, 0.1));
    fireEvent.pointerMove(surface, at(0.3, 0.2));
    fireEvent.pointerUp(surface, at(0.3, 0.2));
    expect(onChange).toHaveBeenCalledWith([
      { classId: 1, rect: { x1: 0.1, y1: 0.1, x2: 0.3, y2: 0.2 }, origin: "human", confidence: null },
    ]);
    expect(onSelect).toHaveBeenLastCalledWith(0);
  });

  it("read-only shows the boxes and ignores drawing, moving and selecting", () => {
    const onChange = vi.fn();
    const onSelect = vi.fn();
    render(
      <BoxEditor imageUrl="https://img/x.jpg" boxes={[existing]} selected={null} drawClass={1} onChange={onChange} onSelect={onSelect} readOnly />,
    );
    const surface = screen.getByTestId("box-surface");
    surface.getBoundingClientRect = () => ({ left: 0, top: 0, width: 1000, height: 500 }) as DOMRect;
    const at = (x: number, y: number) => ({ clientX: x * 1000, clientY: y * 500, pointerId: 1 });
    fireEvent.pointerDown(surface, at(0.3, 0.3));
    fireEvent.pointerMove(surface, at(0.4, 0.3));
    fireEvent.pointerUp(surface, at(0.4, 0.3));
    fireEvent.pointerDown(surface, at(0.6, 0.6));
    fireEvent.pointerMove(surface, at(0.9, 0.9));
    fireEvent.pointerUp(surface, at(0.9, 0.9));
    expect(onChange).not.toHaveBeenCalled();
    expect(onSelect).not.toHaveBeenCalled();
    expect(screen.getAllByTestId("box")).toHaveLength(1);
  });

  it("ignores a click that does not make a box", () => {
    const { surface, onChange, at } = setup();
    fireEvent.pointerDown(surface, at(0.5, 0.5));
    fireEvent.pointerUp(surface, at(0.5, 0.5));
    expect(onChange).not.toHaveBeenCalled();
  });

  it("selects a box when it is clicked", () => {
    const { surface, onSelect, at } = setup([existing]);
    fireEvent.pointerDown(surface, at(0.3, 0.3));
    expect(onSelect).toHaveBeenCalledWith(0);
  });

  it("moving an AI box turns it into a human edit", () => {
    const { surface, onChange, at } = setup([existing]);
    fireEvent.pointerDown(surface, at(0.3, 0.3));
    fireEvent.pointerMove(surface, at(0.4, 0.3));
    const moved = onChange.mock.calls[0]?.[0][0] as EditableBox;
    expect(moved.origin).toBe("human");
    expect(moved.rect.x1).toBeCloseTo(0.3);
    expect(moved.rect.x2).toBeCloseTo(0.5);
  });

  it("a bare click on an AI box leaves it the AI's", () => {
    const { surface, onChange, at } = setup([existing]);
    fireEvent.pointerDown(surface, at(0.3, 0.3));
    fireEvent.pointerUp(surface, at(0.3, 0.3));
    expect(onChange).not.toHaveBeenCalled();
  });

  it("a click on a corner of the selected box changes nothing", () => {
    const { surface, onChange, at } = setup([existing], 0);
    fireEvent.pointerDown(surface, at(0.4, 0.4));
    fireEvent.pointerUp(surface, at(0.4, 0.4));
    expect(onChange).not.toHaveBeenCalled();
  });

  it("shows a label under a rear or side box", () => {
    setup([{ ...existing, classId: 2 }]);
    expect(screen.getByTestId("rear-tag")).toHaveTextContent("Rear or side");
  });

  it("resizes the selected box from a corner", () => {
    const { surface, onChange, at } = setup([existing], 0);
    fireEvent.pointerDown(surface, at(0.4, 0.4));
    fireEvent.pointerMove(surface, at(0.6, 0.5));
    const resized = onChange.mock.calls[0]?.[0][0] as EditableBox;
    expect(resized.rect).toEqual({ x1: 0.2, y1: 0.2, x2: 0.6, y2: 0.5 });
  });

  it("deselects when empty space is clicked", () => {
    const { surface, onSelect, at } = setup([existing], 0);
    fireEvent.pointerDown(surface, at(0.8, 0.8));
    expect(onSelect).toHaveBeenCalledWith(null);
  });

  it("shows every box", () => {
    setup([existing, { ...existing, classId: 1 }]);
    expect(screen.getAllByTestId("box")).toHaveLength(2);
  });

  it("tells the page when the picture has loaded", () => {
    const onLoad = vi.fn();
    render(
      <BoxEditor imageUrl="https://img/x.jpg" boxes={[]} selected={null} drawClass={1} onChange={vi.fn()} onSelect={vi.fn()} onLoad={onLoad} />,
    );
    fireEvent.load(screen.getByAltText("vehicle frame"));
    expect(onLoad).toHaveBeenCalledTimes(1);
  });
});
