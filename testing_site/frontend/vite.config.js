import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The API port comes from ../run.sh (TESTING_SITE_PORT, default 8200); dev
// requests to /api go there.
const apiPort = process.env.TESTING_SITE_PORT || "8200";

export default defineConfig({
  plugins: [react()],
  server: { proxy: { "/api": `http://127.0.0.1:${apiPort}` } },
});
