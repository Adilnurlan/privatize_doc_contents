import Alert from "@mui/joy/Alert";
import Box from "@mui/joy/Box";
import Button from "@mui/joy/Button";
import Chip from "@mui/joy/Chip";
import CircularProgress from "@mui/joy/CircularProgress";
import Option from "@mui/joy/Option";
import Select from "@mui/joy/Select";
import Stack from "@mui/joy/Stack";
import Tab from "@mui/joy/Tab";
import TabList from "@mui/joy/TabList";
import Tabs from "@mui/joy/Tabs";
import Typography from "@mui/joy/Typography";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { errorBody } from "../../api/client";
import { useDocument } from "../../api/documents";
import { useBlocks, useDecide, useEntities } from "../../api/review";
import type { Decision, ReviewStatus } from "../../api/types";
import { counts, inDocumentOrder, matches, type Filter, type Tab as TabKey } from "../../review/model";
import { entityName, errorText, t } from "../../strings";
import type { Upload } from "../DocumentCard";
import { DocumentText } from "./DocumentText";
import { EntityDetails } from "./EntityDetails";
import { EntityList } from "./EntityList";
import { ManualEntity } from "./ManualEntity";

interface Props {
  uploads: Upload[];
  documentId: string | null;
  onDocument: (id: string) => void;
  types: string[]; // what can be marked by hand
}

export function ReviewScreen({ uploads, documentId, onDocument, types }: Props) {
  const choices = uploads.filter((u) => u.documentId !== null && u.error === null);
  return (
    <Stack spacing={1.5} sx={{ height: "100%", minHeight: 0 }}>
      <Stack direction="row" spacing={2} alignItems="center">
        <Typography level="h3" sx={{ flex: 1 }}>{t.review.title}</Typography>
        {choices.length > 0 && (
          <Select
            size="sm"
            placeholder={t.review.document}
            value={documentId}
            onChange={(_, id) => id !== null && onDocument(id)}
            sx={{ minWidth: 260 }}
            aria-label={t.review.document}
          >
            {choices.map((u) => (
              <Option key={u.key} value={u.documentId}>{u.name}</Option>
            ))}
          </Select>
        )}
      </Stack>
      {documentId === null ? (
        <Typography level="body-md">{t.review.noDocument}</Typography>
      ) : (
        <Review key={documentId} documentId={documentId} types={types} />
      )}
    </Stack>
  );
}

function Review({ documentId, types }: { documentId: string; types: string[] }) {
  const document = useDocument(documentId, true);
  const ready = document.data?.status === "ready";
  const blocks = useBlocks(ready ? documentId : null);
  const entities = useEntities(ready ? documentId : null);
  const decide = useDecide(documentId);

  const [filter, setFilter] = useState<Filter>({ tab: "found", type: null, status: null });
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [manualValue, setManualValue] = useState("");

  const ordered = useMemo(
    () => inDocumentOrder(entities.data ?? [], blocks.data ?? []),
    [entities.data, blocks.data],
  );
  const shown = useMemo(() => ordered.filter((e) => matches(e, filter)), [ordered, filter]);
  const selected = ordered.find((e) => e.id === selectedId) ?? null;
  const tally = counts(ordered);
  const typesFound = [...new Set(ordered.map((e) => e.entity_type))].sort();

  // Stable, so that the document's blocks (memoized) do not redraw on every change.
  const latest = useRef({ ordered, filter });
  latest.current = { ordered, filter };
  const select = useCallback((id: string) => {
    setSelectedId(id);
    const entity = latest.current.ordered.find((e) => e.id === id);
    if (entity !== undefined && !matches(entity, latest.current.filter)) {
      setFilter({ tab: entity.suggestion ? "suggestions" : "found", type: null, status: null });
    }
  }, []);

  // Bring the selected detection into view, in the text and in the list.
  useEffect(() => {
    if (selectedId === null) return;
    const frame = requestAnimationFrame(() => {
      for (const selector of [`[data-entity="${selectedId}"]`, `[data-entity-row="${selectedId}"]`]) {
        window.document.querySelector(selector)?.scrollIntoView({ block: "nearest" });
      }
    });
    return () => cancelAnimationFrame(frame);
  }, [selectedId]);

  const onDecide = (decisions: Decision[], advance: boolean) => {
    const current = selected;
    decide.mutate(decisions, {
      onSuccess: () => {
        if (!advance || current === null) return;
        // On to the next detection still to decide, past this value's other occurrences.
        const from = shown.findIndex((e) => e.id === current.id);
        const next = [...shown.slice(from + 1), ...shown.slice(0, Math.max(from, 0))].find(
          (e) => e.status === "pending" && e.original_text !== current.original_text,
        );
        if (next !== undefined) setSelectedId(next.id);
      },
    });
  };

  const pendingShown = shown.filter((e) => e.status === "pending");
  const approveShown = () =>
    onDecide(
      pendingShown.map((e) => ({ entity_id: e.id, status: "approved" as ReviewStatus, scope: "one" })),
      false,
    );

  const failure = document.error ?? blocks.error ?? entities.error;
  if (failure) {
    const { code, message } = errorBody(failure);
    return <Alert color="danger">{errorText(code, message)}</Alert>;
  }
  if (document.data !== undefined && !ready) {
    return <Alert color="neutral">{t.review.notReady}</Alert>;
  }
  if (blocks.data === undefined || entities.data === undefined) {
    return <CircularProgress size="sm" />;
  }

  return (
    <Stack spacing={1.5} sx={{ flex: 1, minHeight: 0 }}>
      <Alert color="warning" variant="soft" size="sm">{t.review.notice}</Alert>
      <Stack direction="row" spacing={1} flexWrap="wrap" useFlexGap data-testid="review-counts">
        {(["pending", "approved", "rejected", "suggestions"] as const).map((key) => (
          <Chip key={key} size="sm" variant="outlined">
            {t.review.counts[key]}: {tally[key]}
          </Chip>
        ))}
      </Stack>
      {decide.isError && (
        <Alert color="danger" size="sm">
          {errorText(errorBody(decide.error).code, errorBody(decide.error).message)}
        </Alert>
      )}
      <Box
        sx={{
          display: "grid",
          gridTemplateColumns: "minmax(0, 1fr) 380px",
          gridTemplateRows: "minmax(0, 1fr)",
          gap: 2,
          flex: 1,
          minHeight: 0,
        }}
      >
        <Stack spacing={1} sx={{ minHeight: 0 }}>
          <DocumentText
            blocks={blocks.data}
            entities={ordered}
            selectedId={selectedId}
            onSelect={select}
            onTextSelected={setManualValue}
          />
          <ManualEntity
            documentId={documentId}
            types={types}
            value={manualValue}
            onValue={setManualValue}
          />
        </Stack>
        <Stack spacing={1} sx={{ minHeight: 0 }}>
          {selected !== null ? (
            <EntityDetails
              entity={selected}
              entities={ordered}
              busy={decide.isPending}
              onDecide={onDecide}
            />
          ) : (
            <Typography level="body-sm">{t.review.selectHint}</Typography>
          )}
          <Tabs
            size="sm"
            value={filter.tab}
            onChange={(_, tab) =>
              tab !== null && setFilter({ tab: tab as TabKey, type: null, status: null })
            }
          >
            <TabList>
              <Tab value="found">{t.review.tabs.found}</Tab>
              <Tab value="suggestions">
                {t.review.tabs.suggestions} ({ordered.filter((e) => e.suggestion).length})
              </Tab>
            </TabList>
          </Tabs>
          {filter.tab === "suggestions" && (
            <Typography level="body-xs">{t.review.suggestionsHint}</Typography>
          )}
          <Stack direction="row" spacing={1}>
            <Select
              size="sm"
              value={filter.type ?? ""}
              onChange={(_, type) => setFilter({ ...filter, type: type || null })}
              sx={{ flex: 1 }}
              aria-label={t.review.type}
            >
              <Option value="">{t.review.allTypes}</Option>
              {typesFound.map((type) => (
                <Option key={type} value={type}>{entityName(type)}</Option>
              ))}
            </Select>
            <Select
              size="sm"
              value={filter.status ?? ""}
              onChange={(_, status) =>
                setFilter({ ...filter, status: (status || null) as ReviewStatus | null })
              }
              sx={{ flex: 1 }}
              aria-label={t.review.allStatuses}
            >
              <Option value="">{t.review.allStatuses}</Option>
              {(["pending", "approved", "rejected"] as const).map((status) => (
                <Option key={status} value={status}>{t.review.status[status]}</Option>
              ))}
            </Select>
          </Stack>
          {pendingShown.length > 0 && (
            <Button
              size="sm"
              variant="soft"
              color="success"
              disabled={decide.isPending}
              onClick={approveShown}
            >
              {t.review.approveShown(pendingShown.length)}
            </Button>
          )}
          <Box sx={{ overflow: "auto", minHeight: 0, flex: 1 }}>
            <EntityList entities={shown} selectedId={selectedId} onSelect={select} />
          </Box>
        </Stack>
      </Box>
    </Stack>
  );
}
