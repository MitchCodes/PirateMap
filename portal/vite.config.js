import { defineConfig } from "vite";
import { readFileSync } from "node:fs";
export default defineConfig({
  define: { "process.env.NODE_ENV": '"production"' },
  build: {
    outDir: process.env.PIRATEMAP_PREVIEW ? "../test-results/preview" : "../piratemap/web",
    emptyOutDir: false,
    minify: true,
    lib: {
      entry: process.env.PIRATEMAP_PREVIEW ? "e2e/preview.tsx" : "src/main.tsx",
      formats: ["es"],
      fileName: () => "portal.js",
      cssFileName: "portal",
    },
    rollupOptions: {
      output: {
        codeSplitting: false,
        banner:
          "/*! Bundled React, React DOM and Scheduler\n" +
          readFileSync(
            new URL("./node_modules/react/LICENSE", import.meta.url),
            "utf8",
          ) +
          "\n*/",
      },
    },
  },
});
