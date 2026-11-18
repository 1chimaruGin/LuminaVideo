import { defineConfig } from 'vite'

// pnpm --filter @lumina/previs preview → http://localhost:5181 (scrub any example shot)
export default defineConfig({
  root: __dirname,
  server: { port: 5181, strictPort: true, fs: { allow: ['..'] } },
})
