import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react()],
  build: {
    rollupOptions: {
      output: {
        // Keep shared CommonJS helpers and React/Ant Design in one dependency chunk.
        manualChunks: (id) => id.includes("node_modules") ? "vendor" : undefined,
      },
    },
  },
  server: {
    proxy: {
      "/api": "http://127.0.0.1:8000",
    },
  },
});
