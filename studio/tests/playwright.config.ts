import {defineConfig} from '@playwright/test'

export default defineConfig({
  testDir: '.',
  testMatch: '*.spec.ts',
  outputDir: '/proof/results',
  timeout: 85000,
  expect: {timeout: 10000},
  workers: 1,
  use: {
    baseURL: process.env.UMP_STUDIO_TEST_URL ?? 'http://studio-web:8080',
    browserName: 'chromium',
    viewport: {width: 1440, height: 960},
    colorScheme: 'dark',
    screenshot: 'only-on-failure',
    trace: 'off',
  },
  reporter: 'line',
})
