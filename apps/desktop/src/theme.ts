import { extendTheme } from "@mui/joy/styles";

// System fonts only: nothing is loaded from the network.
const system =
  '-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif';

export const theme = extendTheme({
  fontFamily: { body: system, display: system, code: 'ui-monospace, "SF Mono", Menlo, monospace' },
});
