import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// In dev, /api goes to Django (python backend/manage.py runserver). On Vercel, vercel.json routes it.
export default defineConfig({
  plugins: [react()],
  server: { proxy: { "/api": "http://127.0.0.1:8000" } },
});
