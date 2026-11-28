import { useCallback, useEffect, useState } from "react";
import { nextTheme, readStoredTheme, resolveTheme, storeTheme, type Theme } from "../theme";

/** The theme in effect and a toggle that remembers the choice in this browser. */
export function useTheme(): [Theme, () => void] {
  const [theme, setTheme] = useState<Theme>(() => resolveTheme(readStoredTheme()));

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
  }, [theme]);

  const toggle = useCallback(() => {
    setTheme((current) => {
      const next = nextTheme(current);
      storeTheme(next);
      return next;
    });
  }, []);

  return [theme, toggle];
}
