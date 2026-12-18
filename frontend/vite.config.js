import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// In dev, the API runs on :8080 (uvicorn). In production FastAPI serves the built files itself.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/api": "http://localhost:8080",
      "/media": "http://localhost:8080",
    },
  },
});
