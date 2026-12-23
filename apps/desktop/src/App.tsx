import Box from "@mui/joy/Box";
import List from "@mui/joy/List";
import ListItem from "@mui/joy/ListItem";
import ListItemButton from "@mui/joy/ListItemButton";
import Sheet from "@mui/joy/Sheet";
import Typography from "@mui/joy/Typography";

import { useEngine } from "./api/engine";
import { Dashboard } from "./components/Dashboard";
import { EngineStatus } from "./components/EngineStatus";
import { t } from "./strings";

const SCREENS = [
  { key: "dashboard", label: t.nav.dashboard, ready: true },
  { key: "review", label: t.nav.review, ready: false },
  { key: "export", label: t.nav.export, ready: false },
  { key: "settings", label: t.nav.settings, ready: false },
] as const;

export default function App() {
  const engine = useEngine();
  return (
    <Box sx={{ display: "grid", gridTemplateColumns: "220px 1fr", minHeight: "100vh" }}>
      <Sheet variant="soft" sx={{ p: 2, borderRight: "1px solid", borderColor: "divider" }}>
        <Typography level="title-lg" sx={{ mb: 2 }}>{t.appName}</Typography>
        <List size="sm">
          {SCREENS.map((screen) => (
            <ListItem key={screen.key}>
              <ListItemButton selected={screen.key === "dashboard"} disabled={!screen.ready}>
                {screen.label}
                {!screen.ready && (
                  <Typography level="body-xs" sx={{ ml: "auto" }}>{t.nav.soon}</Typography>
                )}
              </ListItemButton>
            </ListItem>
          ))}
        </List>
      </Sheet>
      <Box sx={{ display: "flex", flexDirection: "column" }}>
        <Box
          component="header"
          sx={{
            display: "flex",
            justifyContent: "flex-end",
            p: 1.5,
            borderBottom: "1px solid",
            borderColor: "divider",
          }}
        >
          <EngineStatus state={engine} />
        </Box>
        <Box component="main" sx={{ p: 3 }}>
          <Dashboard state={engine} />
        </Box>
      </Box>
    </Box>
  );
}
