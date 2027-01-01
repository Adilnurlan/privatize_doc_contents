import Button from "@mui/joy/Button";
import Sheet from "@mui/joy/Sheet";
import Stack from "@mui/joy/Stack";
import Typography from "@mui/joy/Typography";
import { getCurrentWebview } from "@tauri-apps/api/webview";
import { open } from "@tauri-apps/plugin-dialog";
import { useEffect, useRef, useState } from "react";

import type { Source } from "../api/documents";
import { inBrowser } from "../platform";
import { t } from "../strings";

const EXTENSIONS = ["pdf", "docx", "xlsx", "csv", "txt", "png", "jpg", "jpeg"];

interface Props {
  disabled: boolean;
  onFiles: (files: Source[]) => void;
}

interface DropEvents {
  over: (over: boolean) => void;
  drop: (files: Source[]) => void;
}

/** Files dropped on the application's window, as Tauri reports them: their paths. */
function watchApplication({ over, drop }: DropEvents): () => void {
  let unlisten: (() => void) | null = null;
  let active = true;
  getCurrentWebview()
    .onDragDropEvent(({ payload }) => {
      // A listener whose effect was cleaned up while it was still being registered
      // (React mounts twice in development) must not handle a drop a second time.
      if (!active) return;
      if (payload.type === "enter" || payload.type === "over") over(true);
      else if (payload.type === "leave") over(false);
      else drop(payload.paths);
    })
    .then((stop) => {
      if (active) unlisten = stop;
      else stop();
    })
    .catch(() => undefined);
  return () => {
    active = false;
    unlisten?.();
  };
}

/** Files dropped on the page in a browser: the files themselves. */
function watchPage({ over, drop }: DropEvents): () => void {
  const stop = new AbortController();
  const listen = (type: "dragover" | "dragleave" | "drop", act: (event: DragEvent) => void) =>
    window.addEventListener(
      type,
      (event) => {
        if (!event.dataTransfer?.types.includes("Files")) return; // a dragged text
        event.preventDefault(); // or the browser opens the file in place of the page
        act(event);
      },
      { signal: stop.signal },
    );
  listen("dragover", () => over(true));
  listen("dragleave", (event) => {
    if (event.relatedTarget === null) over(false); // out of the page, not into a part of it
  });
  listen("drop", (event) => drop([...(event.dataTransfer?.files ?? [])]));
  return () => stop.abort();
}

/**
 * Files dropped anywhere on the window, or chosen in the system's dialog. The application's
 * window gets only their paths, and the engine reads them; a browser gives the files.
 */
export function DropZone({ disabled, onFiles }: Props) {
  const [over, setOver] = useState(false);
  const picker = useRef<HTMLInputElement>(null);
  // The listener is registered once; it reads the latest props through this ref.
  const latest = useRef({ disabled, onFiles });
  latest.current = { disabled, onFiles };

  useEffect(
    () =>
      (inBrowser ? watchPage : watchApplication)({
        over: (now) => setOver(now && !latest.current.disabled),
        drop: (files) => {
          setOver(false);
          if (!latest.current.disabled && files.length > 0) latest.current.onFiles(files);
        },
      }),
    [],
  );

  const choose = async () => {
    if (inBrowser) {
      picker.current?.click();
      return;
    }
    const paths = await open({
      title: t.upload.dialogTitle,
      multiple: true,
      directory: false,
      filters: [{ name: t.upload.filterName, extensions: EXTENSIONS }],
    });
    if (paths !== null && paths.length > 0) onFiles(paths);
  };

  return (
    <Sheet
      data-testid="drop-zone"
      data-over={over}
      variant={over ? "soft" : "outlined"}
      color={over ? "primary" : "neutral"}
      sx={{
        borderStyle: "dashed",
        borderWidth: 2,
        borderRadius: "md",
        p: 4,
        textAlign: "center",
        opacity: disabled ? 0.6 : 1,
      }}
    >
      <Stack spacing={1} alignItems="center">
        <Typography level="title-md">{over ? t.upload.dropActive : t.upload.drop}</Typography>
        <Typography level="body-sm">{t.upload.or}</Typography>
        {inBrowser && (
          <input
            ref={picker}
            type="file"
            multiple
            hidden
            accept={EXTENSIONS.map((name) => `.${name}`).join(",")}
            onChange={(event) => {
              const files = [...(event.target.files ?? [])];
              event.target.value = ""; // the same file may be chosen again
              if (files.length > 0) onFiles(files);
            }}
          />
        )}
        <Button onClick={() => void choose()} disabled={disabled}>
          {t.upload.choose}
        </Button>
        <Typography level="body-xs">
          {disabled ? t.upload.waitEngine : t.upload.formats}
        </Typography>
      </Stack>
    </Sheet>
  );
}
