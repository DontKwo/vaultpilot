import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  base: "./",
  plugins: [react()],
  build: {
    outDir: "../src/vaultpilot/gui/dist",
    emptyOutDir: true,
    sourcemap: false
  }
});
