import { describe, expect, it } from "vitest";
import script from "../public/theme-init.js?raw";
import { nextTheme, readStoredTheme, resolveTheme, storeTheme, THEME_STORAGE_KEY } from "./theme";

describe("resolveTheme", () => {
  it("is dark unless the viewer chose light", () => {
    expect(resolveTheme(null)).toBe("dark");
    expect(resolveTheme("dark")).toBe("dark");
    expect(resolveTheme("light")).toBe("light");
    expect(resolveTheme("sepia")).toBe("dark");
    expect(resolveTheme("")).toBe("dark");
  });

  it("toggles between the two themes", () => {
    expect(nextTheme("light")).toBe("dark");
    expect(nextTheme("dark")).toBe("light");
  });
});

describe("theme storage", () => {
  it("reads and writes under one key", () => {
    const data = new Map<string, string>();
    const storage = {
      getItem: (key: string) => data.get(key) ?? null,
      setItem: (key: string, value: string) => void data.set(key, value),
    };

    expect(readStoredTheme(storage)).toBeNull();
    storeTheme("light", storage);

    expect(data.get(THEME_STORAGE_KEY)).toBe("light");
    expect(readStoredTheme(storage)).toBe("light");
  });

  it("survives blocked storage instead of throwing", () => {
    const blocked = {
      getItem: () => {
        throw new Error("blocked");
      },
      setItem: () => {
        throw new Error("blocked");
      },
    };

    expect(readStoredTheme(blocked)).toBeNull();
    expect(() => storeTheme("light", blocked)).not.toThrow();
    expect(readStoredTheme(null)).toBeNull();
  });
});

// public/theme-init.js runs before the page paints and cannot import resolveTheme, so this runs
// the real file (imported as raw text) against fake browser globals to keep the two in agreement.
describe("public/theme-init.js", () => {
  function themeSetBy(stored: string | null, storageThrows = false): string | null {
    let applied: string | null = null;
    const fakeWindow = {
      localStorage: {
        getItem: (key: string) => {
          if (storageThrows) throw new Error("blocked");
          return key === THEME_STORAGE_KEY ? stored : null;
        },
      },
    };
    const fakeDocument = {
      documentElement: { setAttribute: (_name: string, value: string) => (applied = value) },
    };
    // The script only touches `window` and `document`, so a function with those two parameters
    // runs it exactly as the browser would.
    new Function("window", "document", script)(fakeWindow, fakeDocument);
    return applied;
  }

  it("agrees with resolveTheme", () => {
    for (const stored of [null, "light", "dark", "junk", ""]) {
      expect(themeSetBy(stored), `stored ${stored}`).toBe(resolveTheme(stored));
    }
  });

  it("is dark when storage is blocked", () => {
    expect(themeSetBy("light", true)).toBe("dark");
  });
});
