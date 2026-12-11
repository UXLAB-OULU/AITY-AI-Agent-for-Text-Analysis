// Vite config: dev proxy to FastAPI, Report-Only CSP on `vite preview`, Vitest settings.
import { fileURLToPath, URL } from 'node:url'

import vue from '@vitejs/plugin-vue'
import { defineConfig } from 'vitest/config'

// FastAPI address for the dev and preview proxy (same origin in the browser, so the
// cookie and the Origin check work as in production).
const apiTarget = process.env.AITY_API_URL ?? 'http://127.0.0.1:8000'

// Content security policy; style-src allows inline styles because PrimeVue's styled mode adds <style> tags.
// Report-Only until Caddy enforces it (W8); not sent by the dev server (inline HMR code).
// Caddy adds upgrade-insecure-requests on HTTPS; the plain-HTTP preview leaves it out.
export const CONTENT_SECURITY_POLICY = [
  "default-src 'self'",
  "script-src 'self'",
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data:",
  "font-src 'self'",
  "connect-src 'self'",
  "object-src 'none'",
  "base-uri 'none'",
  "form-action 'self'",
  "frame-ancestors 'none'",
].join('; ')

// '/api/' with the slash: a bare '/api' prefix would also catch the /api-keys page
const proxy = { '/api/': { target: apiTarget, changeOrigin: false } }

export default defineConfig({
  plugins: [vue()],
  resolve: {
    alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) },
  },
  server: { port: 5173, strictPort: true, proxy },
  preview: {
    port: 4173,
    strictPort: true,
    proxy,
    headers: {
      'Content-Security-Policy-Report-Only': CONTENT_SECURITY_POLICY,
      'X-Content-Type-Options': 'nosniff',
      'Referrer-Policy': 'strict-origin-when-cross-origin',
    },
  },
  test: {
    environment: 'jsdom',
    include: ['src/**/*.test.ts'],
    restoreMocks: true,
  },
})
