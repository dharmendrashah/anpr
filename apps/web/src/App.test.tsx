import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter } from "react-router";
import { App } from "./App";

beforeEach(() => sessionStorage.clear());

describe("App", () => {
  it("asks for the token first and does not show the dashboard without it", () => {
    render(
      <MemoryRouter>
        <App />
      </MemoryRouter>,
    );
    expect(screen.getByLabelText("Access token")).toBeInTheDocument();
    expect(screen.queryByText("Review")).not.toBeInTheDocument();
  });

  it("keeps the token for the tab only, not on disk", async () => {
    sessionStorage.setItem("anpr-hub-token", "abc");
    render(
      <MemoryRouter>
        <App />
      </MemoryRouter>,
    );
    expect(screen.getByRole("button", { name: "Sign out" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Sign out" }));
    expect(sessionStorage.getItem("anpr-hub-token")).toBeNull();
    expect(localStorage.getItem("anpr-hub-token")).toBeNull();
  });

  describe("signed in", () => {
    const at = (url: string) => {
      sessionStorage.setItem("anpr-hub-token", "abc");
      const empty = { items: [], total: 0, counts: { all: 0, needs_look: 0, checked: 0, wrong: 0, audit: 0, audit_checked: 0, audit_wrong: 0 }, devices: [], by_decision: {}, events: 0, hours: 24 };
      vi.stubGlobal("fetch", vi.fn(async (url: string) => (/\/api\/edge\/events\/[^?]+/.test(url) ? new Response(JSON.stringify({ error: "unknown capture 'evt-1'" }), { status: 404 }) : new Response(JSON.stringify(empty)))));
      return render(
        <MemoryRouter initialEntries={[url]}>
          <App />
        </MemoryRouter>,
      );
    };

    it("builds the sidebar from the route table, with every page linked", () => {
      at("/overview");
      for (const [name, href] of [["Overview", "/overview"], ["Captures", "/captures"], ["Gates", "/gates"], ["Review", "/review"], ["Training", "/training"], ["Releases", "/releases"]] as const) {
        expect(screen.getByRole("link", { name })).toHaveAttribute("href", href);
      }
    });

    it("titles the page from its address and marks the sidebar item", () => {
      at("/gates/gate-01/settings");
      expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Gate");
      expect(screen.getByRole("link", { name: "Gates" })).toHaveAttribute("aria-current", "page");
      expect(screen.getByRole("link", { name: "Captures" })).not.toHaveAttribute("aria-current");
    });

    it("sends the bare address to the overview", () => {
      at("/");
      expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Overview");
    });

    it("says there is no page at an address that is not one, and links home", () => {
      at("/nowhere/at/all");
      expect(screen.getByText(/There is no page here/)).toBeInTheDocument();
      expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Not found");
    });

    it("opens a link to a capture as a popup over the list, keeping its filters", async () => {
      at("/captures?open=evt-1&view=all");
      expect(screen.getByRole("heading", { level: 1, hidden: true })).toHaveTextContent("Captures");
      expect(await screen.findByText("unknown capture 'evt-1'")).toBeInTheDocument();
    });

    it("sends an old capture link to the popup", async () => {
      at("/captures/evt-1?view=all");
      expect(screen.getByRole("heading", { level: 1, hidden: true })).toHaveTextContent("Captures");
      expect(await screen.findByText("unknown capture 'evt-1'")).toBeInTheDocument();
    });
  });
});
