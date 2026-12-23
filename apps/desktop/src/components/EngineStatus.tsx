import Chip from "@mui/joy/Chip";
import Stack from "@mui/joy/Stack";
import Tooltip from "@mui/joy/Tooltip";

import type { EngineState } from "../api/engine";
import { t } from "../strings";

export function EngineStatus({ state }: { state: EngineState }) {
  const engine = (() => {
    switch (state.kind) {
      case "ready":
        return <Chip color="success" variant="soft">{t.engine.ready}</Chip>;
      case "starting":
        return <Chip color="neutral" variant="soft">{t.engine.starting}</Chip>;
      case "stopped":
        return <Chip color="danger" variant="soft">{t.engine.stopped(state.exitCode)}</Chip>;
      case "unavailable":
        return (
          <Tooltip title={state.message}>
            <Chip color="danger" variant="soft">{t.engine.unavailable}</Chip>
          </Tooltip>
        );
    }
  })();
  return (
    <Stack direction="row" spacing={1} alignItems="center">
      {state.kind === "ready" && (
        <Chip
          color={state.health.offline ? "success" : "warning"}
          variant="outlined"
          data-testid="offline-status"
        >
          {state.health.offline ? t.engine.offline : t.engine.online}
        </Chip>
      )}
      {engine}
    </Stack>
  );
}
