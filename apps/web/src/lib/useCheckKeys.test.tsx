import { render } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { useCheckKeys } from "./useCheckKeys";

function Keys({ keys, typing = [] }: { keys: Record<string, () => void>; typing?: string[] }) {
  useCheckKeys(keys, typing);
  return <input aria-label="plate" />;
}

describe("keys for answering", () => {
  it("runs the action for a key, upper case or lower", async () => {
    const skip = vi.fn();
    render(<Keys keys={{ s: skip, "1": vi.fn() }} />);
    await userEvent.keyboard("s");
    await userEvent.keyboard("S");
    expect(skip).toHaveBeenCalledTimes(2);
  });

  it("ignores keys typed into a field, so a plate is never answered", async () => {
    const skip = vi.fn();
    const one = vi.fn();
    const { getByLabelText } = render(<Keys keys={{ s: skip, "1": one }} />);
    await userEvent.type(getByLabelText("plate"), "s1");
    expect(skip).not.toHaveBeenCalled();
    expect(one).not.toHaveBeenCalled();
  });

  it("lets named keys work in a field", async () => {
    const enter = vi.fn();
    const { getByLabelText } = render(<Keys keys={{ Enter: enter }} typing={["Enter"]} />);
    await userEvent.type(getByLabelText("plate"), "{Enter}");
    expect(enter).toHaveBeenCalledTimes(1);
  });

  it("leaves Ctrl and Meta combinations to the browser", async () => {
    const undo = vi.fn();
    render(<Keys keys={{ z: undo }} />);
    await userEvent.keyboard("{Control>}z{/Control}");
    await userEvent.keyboard("{Meta>}z{/Meta}");
    expect(undo).not.toHaveBeenCalled();
  });

  it("stops listening when the page goes away", async () => {
    const skip = vi.fn();
    const { unmount } = render(<Keys keys={{ s: skip }} />);
    unmount();
    await userEvent.keyboard("s");
    expect(skip).not.toHaveBeenCalled();
  });
});
