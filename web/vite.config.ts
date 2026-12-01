import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Em desenvolvimento, /api e /guide vão para o backend FastAPI (python -m smart_budget_comparator.panel).
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: { "/api": "http://127.0.0.1:8000", "/guide": "http://127.0.0.1:8000" },
  },
});
