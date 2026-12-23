import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  define: { "process.env.NODE_ENV": JSON.stringify("production") },
  build: {
    outDir: "../.runtime/stage-build",
    emptyOutDir: true,
    lib: {
      entry: "src/battle/ReplayBoard.tsx",
      name: "TheaterBoard",
      formats: ["iife"],
      fileName: () => "board.js",
      cssFileName: "board",
    },
  },
});
