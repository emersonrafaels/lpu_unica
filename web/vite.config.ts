import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Em desenvolvimento, /api e /guia vão para o backend FastAPI (python -m comparador_inteligente.painel).
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: { "/api": "http://127.0.0.1:8000", "/guia": "http://127.0.0.1:8000" },
  },
});
