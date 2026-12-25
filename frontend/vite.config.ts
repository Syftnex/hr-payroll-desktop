import react from '@vitejs/plugin-react'
import { getThemeScript } from '@syftnex/ui/init'
import { defineConfig } from 'vite'
import type { Plugin } from 'vite'
import packageJson from './package.json' with { type: 'json' }

/**
 * Pre-paint theme bootstrap (docs/integration.md): prepend the synchronous
 * init script to <head> so the stored preference applies before first
 * paint. Options must match the ThemeProvider in src/main.tsx.
 */
function syftnexThemeInit(): Plugin {
  return {
    name: 'syftnex-theme-init',
    transformIndexHtml() {
      return [
        {
          tag: 'script',
          children: getThemeScript({
            storageKey: 'syftnex-hr-payroll-theme',
          }),
          injectTo: 'head-prepend',
        },
      ]
    },
  }
}

// Local desktop development only: loopback host, backend on 127.0.0.1:8765.
export default defineConfig({
  // Single source of truth for the displayed version: package.json.
  define: { __APP_VERSION__: JSON.stringify(packageJson.version) },
  plugins: [react(), syftnexThemeInit()],
  server: {
    host: '127.0.0.1',
    port: 5173,
    proxy: {
      '/api': 'http://127.0.0.1:8765',
      '/health': 'http://127.0.0.1:8765',
    },
  },
})
