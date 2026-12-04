import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";
import { App } from "./App";

beforeEach(() => sessionStorage.clear());

describe("App", () => {
  it("asks for the token first and does not show the dashboard without it", () => {
    render(<App />);
    expect(screen.getByLabelText("Access token")).toBeInTheDocument();
    expect(screen.queryByText("Review")).not.toBeInTheDocument();
  });

  it("keeps the token for the tab only, not on disk", async () => {
    sessionStorage.setItem("anpr-hub-token", "abc");
    render(<App />);
    expect(screen.getByRole("button", { name: "Sign out" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Sign out" }));
    expect(sessionStorage.getItem("anpr-hub-token")).toBeNull();
    expect(localStorage.getItem("anpr-hub-token")).toBeNull();
  });
});
