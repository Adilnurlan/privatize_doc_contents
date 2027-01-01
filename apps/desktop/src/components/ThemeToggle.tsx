import IconButton from "@mui/joy/IconButton";
import { useColorScheme } from "@mui/joy/styles";
import { getCurrentWindow } from "@tauri-apps/api/window";
import { useEffect } from "react";

import { inBrowser } from "../platform";
import { t } from "../strings";

const SUN =
  "M12 7a5 5 0 1 0 0 10 5 5 0 0 0 0-10ZM11 1h2v3h-2V1Zm0 19h2v3h-2v-3ZM1 11h3v2H1v-2Zm19 0h3v2h-3v-2Z" +
  "M4.93 3.52l2.12 2.12-1.41 1.41-2.12-2.12 1.41-1.41Zm13.43 13.43 2.12 2.12-1.41 1.41-2.12-2.12 1.41-1.41Z" +
  "M19.07 3.52l1.41 1.41-2.12 2.12-1.41-1.41 2.12-2.12ZM5.64 16.95l1.41 1.41-2.12 2.12-1.41-1.41 2.12-2.12Z";
const MOON = "M20.5 14.6A9 9 0 0 1 9.4 3.5a9 9 0 1 0 11.1 11.1Z";

/** Switches between the light and the dark theme. Joy keeps the choice in the window's storage. */
export function ThemeToggle() {
  const { mode, setMode } = useColorScheme();
  const dark = mode === "dark";

  // The frame is the system's, not the page's: it is told separately. If it refuses,
  // only the title bar keeps its colour.
  useEffect(() => {
    if (inBrowser) return;
    getCurrentWindow().setTheme(dark ? "dark" : "light").catch(() => undefined);
  }, [dark]);

  const label = dark ? t.theme.toLight : t.theme.toDark;
  return (
    <IconButton
      size="sm"
      variant="outlined"
      aria-label={label}
      title={label}
      onClick={() => setMode(dark ? "light" : "dark")}
    >
      <svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
        <path d={dark ? SUN : MOON} />
      </svg>
    </IconButton>
  );
}
