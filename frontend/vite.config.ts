import react from '@vitejs/plugin-react'
import { resolve } from 'node:path'
import { defineConfig } from 'vite'
import type { Plugin } from 'vite'
import { APP_NAME } from './src/brand.ts'

/** Fills %APP_NAME% in index.html (the browser tab title) from the one name constant. */
function appName(): Plugin {
  return { name: 'app-name', transformIndexHtml: (html) => html.replaceAll('%APP_NAME%', APP_NAME) }
}

/** Development only: on the platform address (admin.localhost:5173) every page is platform.html, as
 *  the backend does in production (app/frontend.py). */
function platformPage(): Plugin {
  return {
    name: 'platform-page',
    configureServer(server) {
      server.middlewares.use((req, _res, next) => {
        const host = (req.headers.host ?? '').split(':')[0].toLowerCase()
        const url = req.url ?? '/'
        const isPage = !url.startsWith('/api') && !url.startsWith('/@') && !url.startsWith('/src')
          && !url.startsWith('/node_modules') && !/\.[a-z0-9]+(\?|$)/i.test(url.split('?')[0])
        if (host.startsWith('admin.') && isPage) req.url = '/platform.html'
        next()
      })
    },
  }
}

// In development, /api calls are proxied to FastAPI so the browser sees one origin. The Host header is
// passed through unchanged (changeOrigin: false): the backend tells the company app and the platform
// address apart by it (app/platform/hosts.py).
export default defineConfig({
  plugins: [react(), appName(), platformPage()],
  server: {
    port: 5173,
    proxy: {
      '/api': { target: process.env.VITE_API_TARGET ?? 'http://localhost:8000', changeOrigin: false },
    },
  },
  build: {
    rollupOptions: {
      input: { main: resolve(import.meta.dirname, 'index.html'), platform: resolve(import.meta.dirname, 'platform.html') },
    },
  },
})
