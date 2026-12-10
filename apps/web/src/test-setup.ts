import "@testing-library/jest-dom/vitest";
import { afterEach } from "vitest";
import { clearCaches } from "./lib/cache";

afterEach(clearCaches);

// jsdom has no matchMedia, which the sidebar uses to tell phones from laptops.
if (!window.matchMedia) {
  window.matchMedia = (query: string) =>
    ({
      matches: false,
      media: query,
      onchange: null,
      addEventListener: () => {},
      removeEventListener: () => {},
      addListener: () => {},
      removeListener: () => {},
      dispatchEvent: () => false,
    }) as MediaQueryList;
}
