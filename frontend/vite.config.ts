import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { fileURLToPath, URL } from "node:url";

export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: {
      "@frontend": fileURLToPath(new URL("./src", import.meta.url)),
      "@monitoring": fileURLToPath(new URL("../monitoring/src", import.meta.url)),
      "@security": fileURLToPath(new URL("../security/frontend", import.meta.url)),
    },
    dedupe: ["react", "react-dom", "react-router-dom", "lucide-react"],
  },
  server: {
    fs: { allow: [fileURLToPath(new URL("..", import.meta.url))] },
  },
});
