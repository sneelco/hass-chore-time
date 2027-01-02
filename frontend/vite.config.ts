import { defineConfig } from "vite";

// One self-contained ES module, written into the integration so that Home
// Assistant can serve it. Lit is bundled in, because Home Assistant does not
// offer its own copy to custom elements.
export default defineConfig({
  build: {
    lib: {
      entry: "src/index.ts",
      formats: ["es"],
      fileName: () => "chore-time.js",
    },
    outDir: "../custom_components/chore_time/frontend",
    emptyOutDir: true,
    target: "es2022",
  },
});
