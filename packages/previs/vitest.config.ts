import { defineConfig } from 'vitest/config'

export default defineConfig({
  test: {
    include: ['test/**/*.test.ts'],
    testTimeout: 120_000,
    // one browser at a time: the render test drives headless Chromium
    fileParallelism: false,
  },
})
