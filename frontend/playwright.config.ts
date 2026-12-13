import { defineConfig, devices } from '@playwright/test'

/**
 * Backend sanal ortamındaki Python (Windows'ta `Scripts`, diğerlerinde `bin`). Windows'ta komut
 * `cmd` ile çalışır; göreli yolda `/` seçenek sanıldığı için `\` gerekir.
 */
const backendPython =
  process.platform === 'win32' ? '.venv\\Scripts\\python.exe' : '.venv/bin/python'

/**
 * Uçtan uca testler gerçek backend'e karşı çalışır (mock yok). Backend kurulu ve seed'lenmiş
 * olmalı (`backend/README.md`: `.venv`, `alembic upgrade head`, `python -m app.scripts.seed`).
 * Çalışan sunucular varsa onlar kullanılır, yoksa ikisi de burada başlatılır.
 * Tarayıcı olarak sistemdeki Chrome kullanılır (`channel: 'chrome'`), ayrı tarayıcı indirilmez.
 */
export default defineConfig({
  testDir: './e2e',
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: 'list',
  use: {
    baseURL: 'http://localhost:5173',
    trace: 'retain-on-failure',
  },
  projects: [
    {
      name: 'chrome',
      use: { ...devices['Desktop Chrome'], channel: 'chrome' },
    },
  ],
  webServer: [
    {
      command: `${backendPython} -m uvicorn app.main:app --host 127.0.0.1 --port 8000`,
      cwd: '../backend',
      url: 'http://127.0.0.1:8000/docs',
      reuseExistingServer: true,
    },
    {
      command: 'npx vite --port 5173 --strictPort',
      url: 'http://localhost:5173',
      reuseExistingServer: true,
      env: { VITE_USE_MOCK: 'false' },
    },
  ],
})
