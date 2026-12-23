import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwind from "@tailwindcss/vite";
export default defineConfig({
  build: {
    rolldownOptions: {
      output: {
        codeSplitting: {
          groups: [
            { name: "charts", test: /recharts|d3-|redux/ },
            { name: "motion", test: /framer-motion|motion-dom/ },
          ],
        },
      },
    },
  },
  plugins: [react(), tailwind()],
  server: { proxy: { "/api": "http://127.0.0.1:8100" } },
});
