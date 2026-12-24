import Button from "@mui/joy/Button";
import Sheet from "@mui/joy/Sheet";
import Stack from "@mui/joy/Stack";
import Typography from "@mui/joy/Typography";
import { getCurrentWebview } from "@tauri-apps/api/webview";
import { open } from "@tauri-apps/plugin-dialog";
import { useEffect, useRef, useState } from "react";

import { t } from "../strings";

const EXTENSIONS = ["pdf", "docx", "xlsx", "csv", "txt", "png", "jpg", "jpeg"];

interface Props {
  disabled: boolean;
  onFiles: (paths: string[]) => void;
}

/**
 * Files dropped anywhere on the window, or chosen in the system dialog. The window gets
 * only their paths; the engine reads the files.
 */
export function DropZone({ disabled, onFiles }: Props) {
  const [over, setOver] = useState(false);
  // The listener is registered once; it reads the latest props through this ref.
  const latest = useRef({ disabled, onFiles });
  latest.current = { disabled, onFiles };

  useEffect(() => {
    let unlisten: (() => void) | null = null;
    let active = true;
    getCurrentWebview()
      .onDragDropEvent(({ payload }) => {
        // A listener whose effect was cleaned up while it was still being registered
        // (React mounts twice in development) must not handle a drop a second time.
        if (!active) return;
        if (payload.type === "enter" || payload.type === "over") {
          setOver(!latest.current.disabled);
        } else if (payload.type === "leave") {
          setOver(false);
        } else {
          setOver(false);
          if (!latest.current.disabled && payload.paths.length > 0) {
            latest.current.onFiles(payload.paths);
          }
        }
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
  }, []);

  const choose = async () => {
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
