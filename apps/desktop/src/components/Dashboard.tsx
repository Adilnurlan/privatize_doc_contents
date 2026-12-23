import Alert from "@mui/joy/Alert";
import Card from "@mui/joy/Card";
import Chip from "@mui/joy/Chip";
import Stack from "@mui/joy/Stack";
import Typography from "@mui/joy/Typography";

import type { EngineState } from "../api/engine";
import { t } from "../strings";

export function Dashboard({ state }: { state: EngineState }) {
  return (
    <Stack spacing={2} sx={{ maxWidth: 880 }}>
      <Typography level="h2">{t.dashboard.title}</Typography>
      <Typography level="body-md">{t.dashboard.lead}</Typography>
      {state.kind === "stopped" && <Alert color="danger">{t.dashboard.stoppedHint}</Alert>}
      {state.kind === "unavailable" && <Alert color="danger">{state.message}</Alert>}
      {state.kind === "ready" && (
        <Card variant="outlined">
          <Typography level="body-sm">{t.engine.version(state.health.version)}</Typography>
          <Typography level="title-sm">{t.dashboard.formats}</Typography>
          <Stack direction="row" spacing={1} flexWrap="wrap" useFlexGap>
            {state.health.formats.map((f) => (
              <Chip key={f} size="sm">{f.toUpperCase()}</Chip>
            ))}
          </Stack>
          <Typography level="title-sm">{t.dashboard.types}</Typography>
          <Stack direction="row" spacing={1} flexWrap="wrap" useFlexGap>
            {state.health.default_entity_types.map((type) => (
              <Chip key={type} size="sm" variant="outlined">{type}</Chip>
            ))}
          </Stack>
        </Card>
      )}
      <Typography level="body-sm" color="neutral">{t.dashboard.uploadSoon}</Typography>
    </Stack>
  );
}
