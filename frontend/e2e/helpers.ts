import type { Page, Route } from '@playwright/test'

export const shot = (name: string, project: string) => `../docs/screenshots/${name}-${project}.png`

// .env.e2e 의 VITE_SUPABASE_URL(https://e2e-demo.supabase.co) 에 맞춘 supabase-js 저장 키
const STORAGE_KEY = 'sb-e2e-demo-auth-token'
export const USER_ID = '7c9e6679-7425-40de-944b-e07fc1f90ae7'

const b64url = (o: object) => Buffer.from(JSON.stringify(o)).toString('base64url')

/** 서명은 가짜인 JWT. 브라우저는 서명을 검사하지 않고, 서버 호출은 전부 가로채므로 충분하다. */
export function fakeJwt(anonymous: boolean) {
  const now = Math.floor(Date.now() / 1000)
  return `${b64url({ alg: 'ES256', typ: 'JWT' })}.${b64url({
    sub: USER_ID, aud: 'authenticated', role: 'authenticated', exp: now + 3600, iat: now, is_anonymous: anonymous,
  })}.c2ln`
}

export function fakeSession(anonymous: boolean) {
  const now = Math.floor(Date.now() / 1000)
  return {
    access_token: fakeJwt(anonymous),
    refresh_token: 'fake-refresh',
    token_type: 'bearer',
    expires_in: 3600,
    expires_at: now + 3600,
    user: {
      id: USER_ID,
      aud: 'authenticated',
      role: 'authenticated',
      email: anonymous ? '' : 'diary@example.com',
      is_anonymous: anonymous,
      app_metadata: anonymous ? {} : { provider: 'google' },
      user_metadata: anonymous ? {} : { name: '태웅' },
      identities: [],
      created_at: '2026-12-01T00:00:00Z',
    },
  }
}

/** 로그인된 상태로 시작한다 (supabase-js 가 localStorage 에서 세션을 읽음). */
export async function signInAs(page: Page, kind: 'member' | 'guest') {
  const value = JSON.stringify(fakeSession(kind === 'guest'))
  await page.addInitScript(([key, v]) => window.localStorage.setItem(key, v), [STORAGE_KEY, value])
}

/** 얼굴 자리표시 그림 (손그림 느낌의 선화). 실제 사람 사진 대신 쓴다. */
export function faceSvg(label: string, tone = '#e9e1d3') {
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 500" width="400" height="500">
  <rect width="400" height="500" fill="${tone}"/>
  <path d="M120 210c0-80 40-125 80-125s80 45 80 125c0 95-38 165-80 165s-80-70-80-165z" fill="#f4ede2" stroke="#1c1a17" stroke-width="4"/>
  <path d="M160 215c10-8 22-8 30 0M212 215c10-8 22-8 30 0" fill="none" stroke="#1c1a17" stroke-width="4" stroke-linecap="round"/>
  <path d="M200 235c-6 22-8 34 4 38" fill="none" stroke="#1c1a17" stroke-width="3"/>
  <path d="M176 305c16 10 34 10 48 0" fill="none" stroke="#1c1a17" stroke-width="4" stroke-linecap="round"/>
  <g fill="#c98b7a" opacity="${label === 'D-0' ? 0.15 : label === 'D+1' ? 0.75 : label === 'D+4' ? 0.4 : 0.1}">
    <circle cx="150" cy="270" r="22"/><circle cx="250" cy="270" r="22"/></g>
  <text x="20" y="480" font-family="sans-serif" font-size="28" fill="#5d5850">${label}</text>
</svg>`
}

export const photoUrl = (label: string) =>
  `https://e2e-demo.supabase.co/storage/v1/object/sign/face-photos/${USER_ID}/${encodeURIComponent(label)}.webp?token=t`

/** 서명 URL 이미지 요청에 얼굴 자리표시 그림을 돌려준다. */
export async function servePhotos(page: Page) {
  await page.route('**/storage/v1/object/sign/**', (route: Route) => {
    const name = decodeURIComponent(new URL(route.request().url()).pathname.split('/').pop()!.replace('.webp', ''))
    return route.fulfill({ contentType: 'image/svg+xml', body: faceSvg(name) })
  })
}

type Handler = (route: Route, body: unknown) => unknown
/** /api/v1 호출을 가로챈다. 키는 "METHOD 경로" (경로는 /api/v1 뒤, 쿼리 제외). */
export async function mockApi(page: Page, handlers: Record<string, Handler>) {
  await page.route('http://localhost:8000/api/v1/**', async (route) => {
    const req = route.request()
    const url = new URL(req.url())
    const key = `${req.method()} ${url.pathname.replace('/api/v1', '')}`
    const handler = handlers[key]
    if (!handler) {
      return route.fulfill({ status: 404, json: { error: { code: 'RESOURCE_NOT_FOUND', message: `mock 없음: ${key}` } } })
    }
    let body: unknown = null
    try {
      body = req.postDataJSON()
    } catch {
      body = req.postData()
    }
    const out = await handler(route, body)
    if (out !== undefined) return route.fulfill({ json: out })
  })
}

export async function settle(page: Page) {
  await page.evaluate(() => document.fonts.ready)
  await page.mouse.move(0, 0)
}

/** 좁은 화면에서 가로 스크롤이 생기지 않았는지 (넘친 요소가 버튼을 가리는 문제 방지) */
export async function noHorizontalOverflow(page: Page) {
  return page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1)
}
