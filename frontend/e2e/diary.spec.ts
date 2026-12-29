import { expect, test, type Page } from '@playwright/test'
import { mockApi, noHorizontalOverflow, photoUrl, servePhotos, settle, shot, signInAs } from './helpers'

// 다이어리 화면 흐름: 목록 → 새 다이어리 → 상세(전/후 슬라이더) → 동의 → 카메라 촬영 → D+28 정산
// 백엔드는 전부 가로채서(mock) 서버 없이 화면만 시험한다. 실제 API 동작은 backend/tests 가 검증한다.

const ID = '1b4e28ba-2fa1-11d2-883f-0016d3cca427'
const today = new Date(Date.now() + 9 * 3600_000)
const ymd = (offset: number) => new Date(today.getTime() - offset * 86400_000).toISOString().slice(0, 10)

const verdict = (day: number, relief: number | null) => ({
  confidence: 'HIGH', match_rate_percent: day ? 91 : null, redness_relief_percent: relief,
  embossing_status: { 0: '시술 전 기준 사진으로 저장했어요.', 1: '주사 자국과 붓기가 보이는 시기예요.', 4: '양 볼 주사 자국이 대부분 옅어졌어요.', 28: 'D-0 사진과 비교해 표면 자국이 거의 보이지 않아요.' }[day],
  care_precaution: day === 28 ? '자외선 차단제를 꾸준히 바르고, 궁금한 점은 시술 병원에 문의하세요.' : '엠보싱 이 보일 수 있는 기간이에요. 병원 안내에 따라 세안·메이크업을 하고, 사우나·강한 마사지는 피하세요.',
  model_version: 'mock-v0',
})
const checkup = (day: 0 | 1 | 4 | 28, relief: number | null) => ({
  checkup_id: `c${day}`, checkpoint_id: `cp${day}`, day_offset: day, captured_at: `${ymd(28 - day)}T10:00:00+09:00`, photo_purged: false,
  images: { d0_base_url: photoUrl('D-0'), current_url: photoUrl(day === 0 ? 'D-0' : `D+${day}`), ghost_contour_svg_url: null },
  vision_verdict: verdict(day, relief),
})
const LABELS = { 0: 'D-0 시술 전 기준 촬영', 1: 'D+1 붓기·붉은기 확인 촬영', 4: 'D+4 엠보싱 소실 확인 촬영일', 28: 'D+28 최종 경과 촬영 · 정산' } as const

function detail(state: { d28: boolean; settled: boolean }) {
  return {
    diary_id: ID, title: '울쎄라 300샷 + 쥬베룩 볼륨', clinic_name: '강남 A의원', performed_at: ymd(28),
    status: state.settled ? 'SETTLED' : 'IN_RECOVERY', day_offset: 28, total_paid_cost: 1_200_000, source_report_id: null,
    procedures: [
      { name: '울쎄라 300샷', catalog_name: '울쎄라', principle_code: 'HIFU', shot_or_volume: '300샷', price: 900000 },
      { name: '쥬베룩 볼륨', catalog_name: '쥬베룩', principle_code: 'PDLLA_BOOSTER', shot_or_volume: '2바이알', price: 300000 },
    ],
    checkpoints: ([0, 1, 4, 28] as const).map((d) => ({
      checkpoint_id: `cp${d}`, day_offset: d, due_date: ymd(28 - d), label: LABELS[d],
      completed: d !== 28 || state.d28,
      latest_checkup: d === 28 ? (state.d28 ? checkup(28, 94) : null) : checkup(d, { 0: null, 1: 35, 4: 72 }[d]),
    })),
    settlement: state.settled ? SETTLEMENT : null,
  }
}
const SETTLEMENT = {
  diary_id: ID, settled_at: `${ymd(0)}T21:00:00+09:00`, monthly_cost: 133333, cost_per_shot: 3000,
  efficiency_summary: '지난 슈링크 대비 월 비용 25% 낮음', memory_synced: true,
  history_id: '3b4e28ba-2fa1-11d2-883f-0016d3cca427', personal_recovery_factor: 1.15,
}
const LIST = {
  counts: { ALL: 3, IN_RECOVERY: 2, SETTLED: 1 }, next_cursor: null,
  items: [
    { diary_id: ID, title: '울쎄라 300샷 + 쥬베룩 볼륨', clinic_name: '강남 A의원', performed_at: ymd(4), status: 'IN_RECOVERY',
      day_offset: 4, thumbnails: { d0_url: photoUrl('D-0'), latest_url: photoUrl('D+4') }, latest_redness_relief_percent: 72, value_summary: null },
    { diary_id: '4b4e28ba-2fa1-11d2-883f-0016d3cca427', title: '리쥬란 힐러 2cc', clinic_name: '신사 C피부과', performed_at: ymd(1), status: 'IN_RECOVERY',
      day_offset: 1, thumbnails: { d0_url: photoUrl('D-0'), latest_url: photoUrl('D+1') }, latest_redness_relief_percent: 35, value_summary: null },
    { diary_id: '2b4e28ba-2fa1-11d2-883f-0016d3cca427', title: '써마지 FLX 600샷', clinic_name: '청담 B클리닉', performed_at: ymd(90), status: 'SETTLED',
      day_offset: 90, thumbnails: { d0_url: photoUrl('D-0'), latest_url: photoUrl('D+28') }, latest_redness_relief_percent: 94, value_summary: '월 22만원' },
  ],
}
const CONSENTED = { items: [
  { consent_type: 'FACE_PHOTO', policy_version: '2026-12', granted: true, recorded_at: '2026-12-01T10:00:00+09:00' },
  { consent_type: 'SENSITIVE_HEALTH', policy_version: '2026-12', granted: true, recorded_at: '2026-12-01T10:00:00+09:00' },
] }
const ME = { user_id: 'u', user_type: 'MEMBER', nickname: '태웅', profile_image_url: null, is_onboarded: false,
  unread_notification_count: 0, active_diary_banner: null, recent_quote_summary: null }

async function setup(page: Page, opts: { consented?: boolean } = {}) {
  const state = { d28: false, settled: false, consented: opts.consented ?? true }
  await signInAs(page, 'member')
  await servePhotos(page)
  const posted: Record<string, unknown[]> = { consent: [], checkup: [], settle: [], create: [] }
  await mockApi(page, {
    'GET /auth/me': () => ME,
    'GET /diaries': (route) => {
      const status = new URL(route.request().url()).searchParams.get('status')
      return status === 'ALL' ? LIST : { ...LIST, items: LIST.items.filter((i) => i.status === status) }
    },
    'POST /diaries': (_r, body) => {
      posted.create.push(body)
      return { diary_id: ID, checkpoints: [] }
    },
    [`GET /diaries/${ID}`]: () => detail(state),
    'GET /users/me/consents': () => (state.consented ? CONSENTED : { items: [] }),
    'POST /users/me/consents': (_r, body) => {
      posted.consent.push(body)
      if (posted.consent.length >= 2) state.consented = true
      return { ...(body as object), recorded_at: '2026-12-29T22:00:00+09:00' }
    },
    [`POST /diaries/${ID}/checkups`]: (route) => {
      posted.checkup.push(route.request().postData()?.length ?? 0)
      state.d28 = true
      return checkup(28, 94)
    },
    [`POST /diaries/${ID}/settle`]: (_r, body) => {
      posted.settle.push(body)
      state.settled = true
      return SETTLEMENT
    },
  })
  return { state, posted }
}

test('다이어리 목록: 상태 칩 필터', async ({ page }, info) => {
  await setup(page)
  await page.goto('/diary')
  await expect(page.getByRole('heading', { name: '예후 다이어리' })).toBeVisible()
  await expect(page.getByRole('tab', { name: /전체 3/ })).toBeVisible()
  await expect(page.getByText('붉은기 완화 기록 72%')).toBeVisible()
  expect(await noHorizontalOverflow(page)).toBe(true)
  await settle(page)
  await page.screenshot({ path: shot('diary-list', info.project.name), fullPage: true, animations: 'disabled' })

  await page.getByRole('tab', { name: /정산완료/ }).click()
  await expect(page.getByText('월 22만원')).toBeVisible()
  await expect(page.getByText('리쥬란 힐러 2cc')).toBeHidden()
})

test('새 다이어리 직접 입력', async ({ page }) => {
  const { posted } = await setup(page)
  await page.goto('/diary/new')
  await page.getByLabel('병원 이름').fill('강남 A의원')
  await page.getByLabel('시술 1 이름').fill('울쎄라')
  await page.getByLabel('시술 1 용량').fill('300샷')
  await page.getByLabel('시술 1 샷 수').fill('300')
  await page.getByLabel('시술 1 가격').fill('900000')
  await page.getByRole('button', { name: '다이어리 만들기' }).click()
  await expect(page).toHaveURL(new RegExp(`/diary/${ID}$`))
  expect(posted.create[0]).toMatchObject({
    clinic_name: '강남 A의원', procedures: [{ name: '울쎄라', shot_or_volume: '300샷', shot_count: 300, price: 900000 }],
  })
})

test('상세: 두 체크포인트를 골라 전/후 슬라이더로 비교', async ({ page }, info) => {
  await setup(page)
  await page.goto(`/diary/${ID}`)
  await expect(page.getByRole('heading', { name: '울쎄라 300샷 + 쥬베룩 볼륨' })).toBeVisible()
  await page.getByRole('combobox', { name: '비교할 뒤 사진' }).selectOption('1')
  const slider = page.getByRole('slider', { name: '전/후 비교 위치' })
  const box = (await slider.boundingBox())!
  // 손잡이를 마우스로 끌어 오른쪽 35% 지점에 둔다
  await page.mouse.move(box.x + box.width * 0.5, box.y + box.height / 2)
  await page.mouse.down()
  await page.mouse.move(box.x + box.width * 0.35, box.y + box.height / 2, { steps: 5 })
  await page.mouse.up()
  await expect(slider).toHaveValue(/^3[3-7]$/)
  await settle(page)
  await page.locator('.compare').scrollIntoViewIfNeeded()
  await page.screenshot({ path: shot('diary-detail-slider', info.project.name), animations: 'disabled' })
})

test('첫 촬영 전 별도 동의 → 고스트 카메라로 D+28 촬영 → 업로드', async ({ page }, info) => {
  const { posted } = await setup(page, { consented: false })
  await page.goto(`/diary/${ID}/checkup/28`)
  const agree = page.getByRole('button', { name: '동의하고 계속' })
  await expect(agree).toBeDisabled()
  await settle(page)
  await page.screenshot({ path: shot('consent', info.project.name), fullPage: true, animations: 'disabled' })
  await page.getByRole('checkbox', { name: /민감정보/ }).check()
  await page.getByRole('checkbox', { name: /얼굴 경과 사진/ }).check()
  await agree.click()
  await expect(page.getByRole('button', { name: /카메라로 찍기/ })).toBeVisible()
  expect(posted.consent).toEqual([
    { consent_type: 'SENSITIVE_HEALTH', policy_version: '2026-12', granted: true },
    { consent_type: 'FACE_PHOTO', policy_version: '2026-12', granted: true },
  ])

  await page.getByRole('button', { name: /카메라로 찍기/ }).click()
  await expect(page.getByLabel('카메라 미리보기')).toBeVisible()
  await expect(page.locator('img.ghost')).toBeVisible()
  await page.waitForFunction(() => (document.querySelector('video') as HTMLVideoElement)?.videoWidth > 0)
  await settle(page)
  await page.screenshot({ path: shot('camera', info.project.name), animations: 'disabled' })

  await page.getByRole('button', { name: /찍기/ }).click()
  await page.getByRole('button', { name: '이 사진 올리기' }).click()
  await expect(page.getByText('D+28 사진을 저장했어요')).toBeVisible()
  expect(posted.checkup).toHaveLength(1)
})

test('D+28 정산 → ROI 결과', async ({ page }, info) => {
  const { posted, state } = await setup(page)
  state.d28 = true
  await page.goto(`/diary/${ID}`)
  // 숨긴 radio 대신 화면에 보이는 별(label)을 누른다
  await page.getByRole('radio', { name: '5점' }).locator('..').click()
  await expect(page.getByRole('radio', { name: '5점' })).toBeChecked()
  await page.getByLabel('기대 유지 기간 (개월)').fill('9')
  await page.getByLabel('실제 다운타임 (일)').fill('3')
  await page.getByRole('button', { name: '#볼패임없음' }).click()
  await page.getByRole('button', { name: '#속건조개선' }).click()
  expect(await noHorizontalOverflow(page)).toBe(true)
  await page.getByRole('form', { name: 'D+28 정산' }).scrollIntoViewIfNeeded()
  await settle(page)
  await page.screenshot({ path: shot('settle-form', info.project.name), animations: 'disabled' })

  await page.getByRole('button', { name: /정산하고/ }).click()
  const receipt = page.getByRole('region', { name: '정산 결과' })
  await expect(receipt).toContainText('133,333원')
  await expect(receipt).toContainText('지난 슈링크 대비 월 비용 25% 낮음')
  expect(posted.settle[0]).toEqual({
    satisfaction_score: 5, expected_duration_months: 9, actual_downtime_days: 3, reaction_tags: ['#볼패임없음', '#속건조개선'],
  })
  await receipt.scrollIntoViewIfNeeded()
  await settle(page)
  await page.screenshot({ path: shot('settle-result', info.project.name), animations: 'disabled' })
})

test('게스트는 다이어리 대신 로그인 안내', async ({ page }) => {
  await signInAs(page, 'guest')
  await mockApi(page, { 'GET /auth/me': () => ({ ...ME, user_type: 'GUEST' }) })
  await page.goto('/diary')
  await expect(page.getByRole('heading', { name: '예후 다이어리는 로그인 후 쓸 수 있어요' })).toBeVisible()
  await page.getByRole('button', { name: '로그인하고 다이어리 쓰기' }).click()
  await expect(page.getByRole('dialog', { name: '로그인 또는 회원가입' })).toContainText('로그인한 회원만')
})
