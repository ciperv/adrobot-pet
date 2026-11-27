import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The dev server proxies `/api` to the backend.
// Docker serves the built app via nginx (which proxies /api to backend:8000),
// so the Vite dev server is only used for local non-Docker runs where the
// backend is reachable at http://localhost:8000 (override with VITE_API_URL).
const apiProxyTarget = process.env.VITE_API_URL || "http://localhost:8000";

export default defineConfig({
  plugins: [react()],
  server: {
    host: true,
    port: 5173,
    proxy: {
      "/api": {
        target: apiProxyTarget,
        changeOrigin: true,
      },
    },
  },
});