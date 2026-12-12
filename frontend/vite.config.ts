/// <reference types="vitest/config" />
import react from '@vitejs/plugin-react'
import { configDefaults, defineConfig } from 'vitest/config'

export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      '/api': 'http://localhost:8000',
      '/ws': { target: 'ws://localhost:8000', ws: true },
    },
  },
  test: {
    environment: 'jsdom',
    globals: true,
    setupFiles: ['./src/test/setup.ts'],
    // macOS resource-fork files (._foo.ts) break the test collector. Keep this.
    exclude: [...configDefaults.exclude, '**/._*'],
  },
})
