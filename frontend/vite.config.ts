import { defineConfig } from "vite";
import react from "@vitejs/plugin-react-swc";
import path from "path";

// In development the API runs separately (uvicorn on :8000); in production the same container
// serves API and UI (D-030), so the client always calls relative URLs.
export default defineConfig({
  server: {
    port: 8080,
    proxy: {
      "/v1": "http://localhost:8000",
      "/health": "http://localhost:8000",
      "/generate-mal": "http://localhost:8000",
    },
  },
  plugins: [react()],
  resolve: { alias: { "@": path.resolve(__dirname, "./src") } },
  build: {
    chunkSizeWarningLimit: 1500,
    rollupOptions: {
      output: {
        manualChunks: {
          codemirror: ["@uiw/react-codemirror", "react-codemirror-merge", "@codemirror/lang-json", "@codemirror/lang-yaml"],
          graph: ["cytoscape"],
          charts: ["recharts"],
        },
      },
    },
  },
  test: { environment: "node", include: ["src/**/*.test.ts"] },
} as never);
