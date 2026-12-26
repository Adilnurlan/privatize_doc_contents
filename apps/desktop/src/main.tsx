import CssBaseline from "@mui/joy/CssBaseline";
import { CssVarsProvider } from "@mui/joy/styles";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import React from "react";
import ReactDOM from "react-dom/client";

import App from "./App";
import { theme } from "./theme";

const queries = new QueryClient({
  defaultOptions: { queries: { refetchOnWindowFocus: false } },
});

ReactDOM.createRoot(document.getElementById("root") as HTMLElement).render(
  <React.StrictMode>
    <QueryClientProvider client={queries}>
      {/* Light until the person switches (ThemeToggle), whatever the system's theme. The key
          is our own: 0.1.0 followed the system and left "system" under Joy's default key,
          which would win over defaultMode. */}
      <CssVarsProvider theme={theme} defaultMode="light" modeStorageKey="privacy-engine-mode">
        <CssBaseline />
        <App />
      </CssVarsProvider>
    </QueryClientProvider>
  </React.StrictMode>,
);
