import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

// Plugins: react = JSX support, tailwindcss = utility classes (Tailwind v4 needs no config file).
export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: { port: 5177 },   // must match API_CORS_ORIGINS in settings (http://localhost:5177)
});
