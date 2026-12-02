import { defineConfig } from 'vite';

export default defineConfig({
  build: { outDir: '../src/personal_workbench/static', emptyOutDir: true },
  server: { proxy: { '/api': 'http://127.0.0.1:8765' } }
});
