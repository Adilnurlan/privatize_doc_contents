import Button from "@mui/joy/Button";
import Chip from "@mui/joy/Chip";
import List from "@mui/joy/List";
import ListItem from "@mui/joy/ListItem";
import ListItemButton from "@mui/joy/ListItemButton";
import Stack from "@mui/joy/Stack";
import Typography from "@mui/joy/Typography";
import { memo, useEffect, useState } from "react";

import type { DetectedEntity } from "../../api/types";
import { entityName, t } from "../../strings";

const PAGE = 200;

interface Props {
  entities: DetectedEntity[]; // already filtered, in reading order
  selectedId: string | null;
  onSelect: (id: string) => void;
}

const STATUS_COLOR = { pending: "warning", approved: "success", rejected: "neutral" } as const;

export function EntityList({ entities, selectedId, onSelect }: Props) {
  const [limit, setLimit] = useState(PAGE);
  useEffect(() => setLimit(PAGE), [entities.length]);
  // Keep the selected detection in the list even past the limit.
  const index = entities.findIndex((e) => e.id === selectedId);
  const shown = entities.slice(0, Math.max(limit, index + 1));

  if (entities.length === 0) {
    return <Typography level="body-sm" color="neutral">{t.review.empty}</Typography>;
  }
  return (
    <Stack spacing={1}>
      <List size="sm" data-testid="entity-list" sx={{ "--ListItem-paddingY": "2px" }}>
        {shown.map((entity) => (
          <Row
            key={entity.id}
            entity={entity}
            selected={entity.id === selectedId}
            onSelect={onSelect}
          />
        ))}
      </List>
      {shown.length < entities.length && (
        <Stack direction="row" spacing={1} alignItems="center">
          <Typography level="body-xs">{t.review.shown(shown.length, entities.length)}</Typography>
          <Button size="sm" variant="plain" onClick={() => setLimit(shown.length + PAGE)}>
            {t.review.showMore}
          </Button>
        </Stack>
      )}
    </Stack>
  );
}

// Detections that did not change keep their objects across reloads (React Query's
// structural sharing), so their rows are not redrawn.
const Row = memo(function Row({
  entity,
  selected,
  onSelect,
}: {
  entity: DetectedEntity;
  selected: boolean;
  onSelect: (id: string) => void;
}) {
  return (
    <ListItem>
      <ListItemButton
        selected={selected}
        onClick={() => onSelect(entity.id)}
        data-entity-row={entity.id}
      >
        <Stack direction="row" spacing={1} alignItems="center" sx={{ width: "100%" }}>
          <Chip size="sm" variant="soft" color={STATUS_COLOR[entity.status]}>
            {entityName(entity.entity_type)}
          </Chip>
          <Typography
            level="body-sm"
            sx={{ flex: 1, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}
          >
            {entity.original_text}
          </Typography>
          <Typography level="body-xs">{Math.round(entity.score * 100)}%</Typography>
        </Stack>
      </ListItemButton>
    </ListItem>
  );
});
