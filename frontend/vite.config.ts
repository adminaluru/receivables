import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'
import type { Plugin } from 'vite'
import { APP_NAME } from './src/brand.ts'

/** Fills %APP_NAME% in index.html (the browser tab title) from the one name constant. */
function appName(): Plugin {
  return { name: 'app-name', transformIndexHtml: (html) => html.replaceAll('%APP_NAME%', APP_NAME) }
}

// In development, /api calls are proxied to FastAPI so the browser sees one origin.
export default defineConfig({
  plugins: [react(), appName()],
  server: {
    port: 5173,
    proxy: {
      '/api': { target: process.env.VITE_API_TARGET ?? 'http://localhost:8000', changeOrigin: true },
    },
  },
})
