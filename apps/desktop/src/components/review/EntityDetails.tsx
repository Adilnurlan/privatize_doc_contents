import Alert from "@mui/joy/Alert";
import Button from "@mui/joy/Button";
import Card from "@mui/joy/Card";
import Checkbox from "@mui/joy/Checkbox";
import Chip from "@mui/joy/Chip";
import FormControl from "@mui/joy/FormControl";
import FormHelperText from "@mui/joy/FormHelperText";
import FormLabel from "@mui/joy/FormLabel";
import Input from "@mui/joy/Input";
import Stack from "@mui/joy/Stack";
import Tooltip from "@mui/joy/Tooltip";
import Typography from "@mui/joy/Typography";
import { useEffect, useState } from "react";

import type { Decision, DetectedEntity, ReviewStatus } from "../../api/types";
import { MAX_REPLACEMENT, replacementOf, replacementProblem, samePlaceholder } from "../../review/model";
import { entityName, t } from "../../strings";

interface Props {
  entity: DetectedEntity;
  entities: DetectedEntity[];
  busy: boolean;
  onDecide: (decisions: Decision[], advance: boolean) => void;
}

function where(entity: DetectedEntity): string {
  const l = entity.location;
  return [
    l.page !== null ? t.review.page(l.page) : null,
    l.sheet !== null || l.cell !== null ? [l.sheet, l.cell].filter(Boolean).join("!") : null,
    l.line !== null ? t.review.line(l.line) : null,
  ]
    .filter(Boolean)
    .join(", ");
}

/** One detection: what and where it is, the decision on it, its replacement. */
export function EntityDetails({ entity, entities, busy, onDecide }: Props) {
  const [everywhere, setEverywhere] = useState(true);
  const [editing, setEditing] = useState(false);
  const group = samePlaceholder(entities, entity);
  const [replacement, setReplacement] = useState(replacementOf(entity));
  useEffect(() => {
    setReplacement(replacementOf(entity));
    setEditing(false);
  }, [entity]);
  const problem = replacementProblem(replacement, group);

  const decide = (status: ReviewStatus) =>
    onDecide(
      [
        {
          entity_id: entity.id,
          status,
          scope: everywhere && status !== "pending" ? "everywhere" : "one",
        },
      ],
      status !== "pending",
    );

  // One value, one replacement: every detection with this placeholder gets it, each
  // keeping its own decision.
  const saveReplacement = (value: string) =>
    onDecide(
      group.map((e) => ({ entity_id: e.id, status: e.status, replacement: value, scope: "one" })),
      false,
    );

  const location = where(entity);
  return (
    <Card variant="soft" size="sm" data-testid="entity-details">
      <Stack direction="row" spacing={1} alignItems="center" flexWrap="wrap" useFlexGap>
        <Chip size="sm" color="primary">{entityName(entity.entity_type)}</Chip>
        <Chip size="sm" variant="outlined">{t.review.status[entity.status]}</Chip>
      </Stack>
      <Typography level="title-md" sx={{ wordBreak: "break-word" }} data-testid="entity-value">
        {entity.original_text}
      </Typography>
      <Typography level="body-xs">
        {t.review.confidence}: {Math.round(entity.score * 100)}% · {t.review.method}:{" "}
        {t.review.methods[entity.detection_method] ?? entity.detection_method}
        {location !== "" && ` · ${t.review.location}: ${location}`}
      </Typography>
      {entity.conflict && <Alert size="sm" color="warning">{t.review.conflict}</Alert>}
      {entity.suggestion && <Alert size="sm" color="primary">{t.review.suggestionsHint}</Alert>}

      <Stack direction="row" spacing={1} alignItems="center">
        <Tooltip title={t.review.approveHint} describeChild>
          <Button size="sm" color="success" disabled={busy} onClick={() => decide("approved")}>
            {t.review.approve}
          </Button>
        </Tooltip>
        <Tooltip title={t.review.rejectHint} describeChild>
          <Button
            size="sm"
            color="neutral"
            variant="outlined"
            disabled={busy}
            onClick={() => decide("rejected")}
          >
            {t.review.reject}
          </Button>
        </Tooltip>
        {entity.status !== "pending" && (
          <Tooltip title={t.review.undoHint} describeChild>
            <Button size="sm" variant="plain" disabled={busy} onClick={() => decide("pending")}>
              {t.review.undo}
            </Button>
          </Tooltip>
        )}
      </Stack>
      <Checkbox
        size="sm"
        label={t.review.everywhere}
        checked={everywhere}
        onChange={(event) => setEverywhere(event.target.checked)}
      />

      {editing ? (
        <FormControl error={problem !== null}>
          <FormLabel>{t.review.replacement}</FormLabel>
          <Stack direction="row" spacing={1}>
            <Input
              size="sm"
              value={replacement}
              autoFocus
              sx={{ flex: 1 }}
              slotProps={{
                input: { maxLength: MAX_REPLACEMENT + 1, "aria-label": t.review.replacement },
              }}
              onChange={(event) => setReplacement(event.target.value)}
            />
            <Button
              size="sm"
              disabled={busy || problem !== null || replacement === replacementOf(entity)}
              onClick={() => saveReplacement(replacement)}
            >
              {t.review.saveReplacement}
            </Button>
            <Button
              size="sm"
              variant="plain"
              color="neutral"
              onClick={() => {
                setReplacement(replacementOf(entity));
                setEditing(false);
              }}
            >
              {t.review.cancel}
            </Button>
          </Stack>
          <FormHelperText>
            {problem !== null ? t.review.problem[problem] : t.review.replacementHint(group.length)}
          </FormHelperText>
        </FormControl>
      ) : (
        <Stack direction="row" spacing={1} alignItems="center">
          <Typography level="body-sm" sx={{ flex: 1, wordBreak: "break-word" }}>
            {t.review.replacement}: <b data-testid="entity-replacement">{replacementOf(entity)}</b>
          </Typography>
          <Button size="sm" variant="plain" disabled={busy} onClick={() => setEditing(true)}>
            {t.review.editReplacement}
          </Button>
          {entity.replacement_override !== null && (
            <Button
              size="sm"
              variant="plain"
              color="neutral"
              disabled={busy}
              onClick={() => saveReplacement("")}
            >
              {t.review.resetReplacement}
            </Button>
          )}
        </Stack>
      )}
    </Card>
  );
}
