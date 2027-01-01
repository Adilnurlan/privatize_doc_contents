// Where the window runs: in the application, or in a browser on this computer (ADR 0043).
// Decided when it is built (`npm run build:web`), and most of what the other one needs is
// left out of each.
// Outside Vite (the unit tests) there is no import.meta.env: that counts as the application.
export const inBrowser: boolean = import.meta.env?.MODE === "web";
