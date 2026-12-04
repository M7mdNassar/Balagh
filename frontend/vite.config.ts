import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig, loadEnv } from 'vite'

export default defineConfig(({ mode }) => {
  const { VITE_API_BASE_URL } = loadEnv(mode, '.', 'VITE_API_BASE_URL')
  return {
    plugins: [react(), tailwindcss()],
    envPrefix: [],
    define: { 'import.meta.env.VITE_API_BASE_URL': JSON.stringify(VITE_API_BASE_URL ?? '') },
  }
})
