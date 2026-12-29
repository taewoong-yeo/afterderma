import { expect, test } from '@playwright/test'
import { fakeSession, mockApi, shot } from './helpers'

test('첫 진입 시 로그인 모달이 뜨고, 닫으면 익명 로그인(게스트)', async ({ page }, info) => {
  let anonymousSignups = 0
  // signInAnonymously() = POST /auth/v1/signup (이메일 없이). 세션을 돌려준다.
  await page.route('**/auth/v1/signup**', (route) => {
    anonymousSignups += 1
    return route.fulfill({ json: fakeSession(true) })
  })
  await mockApi(page, {
    'GET /auth/me': () => ({ user_id: 'u', user_type: 'GUEST', nickname: null, profile_image_url: null, is_onboarded: false,
      unread_notification_count: 0, active_diary_banner: null, recent_quote_summary: null }),
  })
  await page.goto('/')
  await page.evaluate(() => document.fonts.ready)
  const dialog = page.getByRole('dialog', { name: '로그인 또는 회원가입' })
  await expect(dialog).toBeVisible()
  await expect(page.getByRole('button', { name: /Google 계정으로 계속하기/ })).toBeVisible()
  await page.screenshot({ path: shot('login-modal', info.project.name), animations: 'disabled' })

  await page.getByRole('button', { name: '닫고 게스트로 둘러보기' }).click()
  await expect(dialog).toBeHidden()
  await expect(page.getByText(/게스트 모드/)).toBeVisible()
  expect(anonymousSignups).toBe(1)
  await page.screenshot({ path: shot('guest-mode', info.project.name), animations: 'disabled' })

  // 익명 세션은 브라우저에 남으므로 새로고침해도 같은 게스트로 이어진다 (모달이 다시 뜨지 않음)
  await page.reload()
  await expect(page.getByText('게스트', { exact: true })).toBeVisible()
  await expect(dialog).toBeHidden()
  expect(anonymousSignups).toBe(1)
})

test.beforeEach(async ({ page }) => {
  await page.route('**/auth/v1/settings', (route) =>
    route.fulfill({ json: { external: { google: true, email: true, kakao: false } } }),
  )
  await page.route('**/auth/v1/otp**', (route) => route.fulfill({ json: {} }))
})

test('이메일 → 로그인 링크 안내 단계 (+ 코드 보조 입력)', async ({ page }, info) => {
  await page.goto('/')
  await page.getByRole('textbox', { name: '이메일 주소' }).fill('me@example.com')
  await page.getByRole('button', { name: '계속', exact: true }).click()
  await expect(page.getByRole('heading', { name: '메일함에서 로그인 링크를 눌러 주세요' })).toBeVisible()
  await page.evaluate(() => document.fonts.ready)
  await page.screenshot({ path: shot('email-link', info.project.name), animations: 'disabled' })

  await page.getByRole('button', { name: /코드를 받으셨나요/ }).click()
  await page.getByRole('textbox', { name: '인증 코드' }).fill('123456')
  await page.mouse.move(0, 0)
  await page.getByRole('textbox', { name: '인증 코드' }).blur()
  await page.screenshot({ path: shot('email-code', info.project.name), animations: 'disabled' })
})

test('켜지지 않은 로그인 방식은 안내 문구를 보여준다', async ({ page }, info) => {
  await page.goto('/')
  await page.getByRole('button', { name: '카카오 로그인' }).click()
  await expect(page.getByRole('alert')).toContainText('아직 준비 중')
  await page.evaluate(() => document.fonts.ready)
  await page.screenshot({ path: shot('provider-disabled', info.project.name), animations: 'disabled' })
})
