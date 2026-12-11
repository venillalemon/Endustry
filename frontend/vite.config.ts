import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// The game API (cd game && uv run ark-web) serves /api and /icons.
const api = process.env.ARK_API ?? 'http://127.0.0.1:8000'

export default defineConfig({
  plugins: [react()],
  server: { proxy: { '/api': api, '/icons': api } },
})
