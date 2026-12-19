// Windows + 한글 경로에서 Node 24 의 fs.rmSync 가 비정상 종료되는 문제가 있어
// (Vite 의 emptyOutDir, Playwright 의 캐시 정리가 rmSync 를 쓴다) 비동기 rm 으로 직접 지운다.
// 사용: node scripts/clean.mjs dist test-results --playwright-cache
import { rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'

const targets = process.argv
  .slice(2)
  .map((t) => (t === '--playwright-cache' ? join(tmpdir(), 'playwright-transform-cache') : t))
await Promise.all(targets.map((t) => rm(t, { recursive: true, force: true })))
