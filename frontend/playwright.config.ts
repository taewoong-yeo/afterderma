import { defineConfig, devices } from '@playwright/test'

export default defineConfig({
  testDir: './e2e',
  // CI(공용 러너)는 느려서 넉넉하게. 실패하면 한 번 더 돌리고, 원인을 볼 수 있게 trace 를 남긴다.
  timeout: 60_000,
  retries: process.env.CI ? 1 : 0,
  use: {
    baseURL: 'http://localhost:4173',
    // 가짜 카메라(크롬 내장 테스트 영상)와 권한 자동 허용 → getUserMedia 를 사람 없이 시험한다
    permissions: ['camera'],
    trace: 'retain-on-failure',
    launchOptions: { args: ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream'] },
  },
  webServer: {
    command: 'npm run build:e2e && npx vite preview --port 4173 --strictPort',
    url: 'http://localhost:4173',
    reuseExistingServer: !process.env.CI,
    timeout: 120_000,
  },
  projects: [
    { name: 'desktop', use: { ...devices['Desktop Chrome'], viewport: { width: 1440, height: 900 } } },
    { name: 'mobile', use: { ...devices['Pixel 7'] } },
  ],
})
