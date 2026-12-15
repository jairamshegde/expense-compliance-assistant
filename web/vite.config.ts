import path from 'node:path'
import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// In development the API runs on uvicorn (port 8000). In production FastAPI serves dist/ itself.
const api = 'http://localhost:8000'

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: { alias: { '@': path.resolve(import.meta.dirname, './src') } },
  server: {
    proxy: {
      '/chat': api,
      '/resume': api,
      '/threads': api,
      '/me': api,
      '/health': api,
    },
  },
})
