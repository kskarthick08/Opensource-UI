import { fileURLToPath } from 'node:url'
import { defineConfig, loadEnv } from 'vite'
import { API_BASE_PATH, DEFAULT_DEV_API_ORIGIN } from './src/config/api'

export default defineConfig(({ mode }) => {
  const root = fileURLToPath(new URL('.', import.meta.url))
  const env = loadEnv(mode, root, 'DEV_API_')
  const target = new URL(env.DEV_API_PROXY_TARGET || DEFAULT_DEV_API_ORIGIN)
  if (!['http:', 'https:'].includes(target.protocol) || target.username || target.password ||
      target.pathname !== '/' || target.search || target.hash) {
    throw new Error('DEV_API_PROXY_TARGET must be an HTTP(S) origin without credentials or a path')
  }
  return {
    server: {
      port: 5173,
      proxy: { [API_BASE_PATH]: { target: target.origin, changeOrigin: true } },
    },
  }
})
