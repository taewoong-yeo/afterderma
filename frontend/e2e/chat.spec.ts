import { expect, test, type Page } from '@playwright/test'
import { faceSvg, mockApi, noHorizontalOverflow, settle, shot, signInAs } from './helpers'

// 견적 검증 채팅: 역질문 칩 → 리포트 카드 → "이 견적으로 예후 다이어리 시작하기" → 다이어리
// 백엔드는 가로채서(mock) SSE 본문을 돌려준다. 실제 스트림 동작은 backend/tests/test_chat.py 가 검증한다.

const SID = '5fa459ea-ee8a-3ca4-894e-db77e160355e'
const RID = '6fa459ea-ee8a-3ca4-894e-db77e160355e'
const DIARY = '1b4e28ba-2fa1-11d2-883f-0016d3cca427'
const sse = (events: [string, unknown][]) =>
  events.map(([e, d]) => `event: ${e}\ndata: ${JSON.stringify(d)}\n\n`).join('')

const REPORT = {
  report_id: RID, session_id: SID, created_at: '2026-12-29T22:00:00+09:00',
  clinic_env: { clinic_name: '강남 A의원', tags: [], price_verdict_label: '시세 비교 미제공' },
  layer_distribution: {
    has_redundant_overlap: false, epidermis: [],
    dermis: [{ name: '쥬베룩 2바이알', depth_mm: 2, principle: 'PDLLA 콜라겐 부스터' }],
    smas: [{ name: '울쎄라 300샷', depth_mm: 4.5, principle: '고강도 집속 초음파(HIFU)' }],
  },
  price_analysis: { quoted_price: 1800000, regional_avg_sum: null, diff_rate_percent: null, verdict: 'UNKNOWN' },
  memory_warnings: [{ target_item: '울쎄라 300샷', matched_history_id: 'h1', matched_past_item: '슈링크 (2026-10)', shared_principle: '고강도 집속 초음파(HIFU)', past_tags: ['#볼패임느낌'] }],
  schedule_and_cooltime: {
    downtime_conflicts: [{ schedule_id: 's1', schedule_title: '친구 결혼식', schedule_date: '2027-01-02', causing_item: '울쎄라 300샷', expected_downtime: '평균 0~3일 (붓기·뻐근함)', risk_level: 'HIGH_RISK' }],
    cooltime_violations: [{ target_item: '울쎄라 300샷', elapsed_days: 63, recommended_min_days: 180, available_from: '2027-04-27' }],
  },
  disclaimer: '본 정보는 의학적 진단이나 처방이 아니며, 시술 결정은 반드시 의료진과 상담하세요.',
}
const TEXT = [
  '강남 A의원의 시술 구성을 피부 층별로 정리했어요.\n- SMAS(근막): 울쎄라 300샷\n- 진피: 쥬베룩 2바이알\n',
  '울쎄라 300샷은(는) 예전에 받은 슈링크 (2026-10)와 같은 원리예요. 그때 남긴 반응: #볼패임느낌\n',
  '울쎄라 300샷: 지난 시술 후 63일째라 권장 간격(180일)보다 짧아요. 간격 기준으로는 2027-04-27 부터예요.\n',
  '가격은 지역 평균 자료가 없어 비교하지 않고 견적가 180만원으로 기록만 했어요.',
]
const ME = (type: 'MEMBER' | 'GUEST') => ({ user_id: 'u', user_type: type, nickname: null, profile_image_url: null,
  is_onboarded: false, unread_notification_count: 0, active_diary_banner: null, recent_quote_summary: null })

async function setup(page: Page, kind: 'member' | 'guest') {
  const sent: Record<string, unknown>[] = []
  await signInAs(page, kind)
  await page.route('**/storage/v1/object/sign/chat-attachments/**', (route) =>
    route.fulfill({ contentType: 'image/svg+xml', body: faceSvg('견적서', '#ffffff') }))
  await mockApi(page, {
    'GET /auth/me': () => ME(kind === 'member' ? 'MEMBER' : 'GUEST'),
    'POST /chat/attachments': () => ({
      attachment_id: '7fa459ea-ee8a-3ca4-894e-db77e160355e',
      preview_url: 'https://e2e-demo.supabase.co/storage/v1/object/sign/chat-attachments/u/a.webp?token=t',
      expires_at: '2026-12-29T22:10:00+09:00',
    }),
    'POST /chat/stream': (route, body) => {
      const b = body as Record<string, unknown>
      sent.push(b)
      const turn = sent.length
      const events: [string, unknown][] = [['session_init', { session_id: SID, turn_index: turn }]]
      if (turn === 1) {
        events.push(
          ['agent_status', { step: 'MAPPING_PROCEDURES', display_text: '시술명을 표준 카탈로그와 맞춰 보는 중...' }],
          ['slot_elicitation', { slot: 'PLANNED_DATE', question: '언제 시술받을 예정인가요? 그날 기준으로 다운타임과 일정 겹침을 계산해요.', allow_free_text: true,
            options: [{ label: '이번 주 토요일', value: '2027-01-02' }, { label: '다음 주 토요일', value: '2027-01-09' }, { label: '2주 뒤', value: '2027-01-12' }, { label: '아직 미정 (오늘 기준)', value: '2026-12-29' }] }],
          ['done', { session_id: SID, draft_report_id: null }],
        )
      } else {
        events.push(
          ['agent_status', { step: 'CHECKING_MEMORY', display_text: '지난 시술 이력과 같은 원리인지 대조하는 중...' }],
          ['ui_quote_report', REPORT],
          ...TEXT.map((t): [string, unknown] => ['message_delta', { text: t }]),
          ['done', { session_id: SID, draft_report_id: RID }],
        )
      }
      return route.fulfill({ status: 200, headers: { 'Content-Type': 'text/event-stream', 'Cache-Control': 'no-cache' }, body: sse(events) }).then(() => undefined)
    },
    'POST /diaries': (_r, body) => {
      sent.push({ diary: body })
      return { diary_id: DIARY, checkpoints: [] }
    },
    [`GET /diaries/${DIARY}`]: () => ({ diary_id: DIARY, title: '울쎄라 300샷 + 쥬베룩 2바이알', clinic_name: '강남 A의원', performed_at: '2027-01-02',
      status: 'IN_RECOVERY', day_offset: 0, total_paid_cost: 1800000, source_report_id: RID, procedures: [], checkpoints: [], settlement: null }),
  })
  return sent
}

test('채팅 → 역질문 칩 → 리포트 → 예후 다이어리 시작 (회원)', async ({ page }, info) => {
  const sent = await setup(page, 'member')
  await page.goto('/')
  await page.getByRole('textbox', { name: '상담 내용 입력' }).fill('강남 A의원 울쎄라 300샷 + 쥬베룩 2바이알 180만원')
  await page.getByRole('button', { name: /입력/ }).click()
  const chip = page.getByRole('button', { name: '이번 주 토요일' })
  await expect(chip).toBeVisible()
  await settle(page)
  await page.screenshot({ path: shot('chat', info.project.name), animations: 'disabled' })

  await chip.click()
  const card = page.getByRole('article', { name: '견적 검증 리포트' })
  await expect(card).toBeVisible()
  await expect(page.getByText('견적가 180만원으로 기록만 했어요.', { exact: false })).toBeVisible()
  await expect(card).not.toContainText('평균 대비')
  expect(await noHorizontalOverflow(page)).toBe(true)
  expect(sent[1]).toMatchObject({ session_id: SID, message: '이번 주 토요일', quick_reply_value: '2027-01-02' })
  await card.scrollIntoViewIfNeeded()
  await settle(page)
  await card.screenshot({ path: shot('report-card', info.project.name), animations: 'disabled' })

  await page.getByRole('button', { name: '이 견적으로 예후 다이어리 시작하기' }).click()
  const form = page.getByRole('form', { name: '예후 다이어리 시작' })
  await form.getByLabel('시술일').fill('2027-01-02')
  await form.getByRole('button', { name: '다이어리 만들기' }).click()
  await expect(page).toHaveURL(new RegExp(`/diary/${DIARY}$`))
  expect(sent[2]).toEqual({ diary: { draft_report_id: RID, performed_at: '2027-01-02', total_paid_cost: 1800000 } })
})

test('게스트도 견적서 사진을 올려 상담하고, 다이어리 시작은 로그인 창으로', async ({ page }) => {
  const sent = await setup(page, 'guest')
  await page.goto('/')
  await expect(page.getByText(/게스트 모드/)).toBeVisible()
  await page.getByLabel('견적서 사진 고르기').setInputFiles({ name: 'quote.png', mimeType: 'image/png', buffer: Buffer.from(faceSvg('견적서')) })
  await expect(page.getByRole('img', { name: '올릴 견적서' })).toBeVisible()
  expect(await noHorizontalOverflow(page)).toBe(true)
  await page.getByRole('button', { name: /입력/ }).click()
  await page.getByRole('button', { name: '다음 주 토요일' }).click()
  expect(sent[0]).toMatchObject({ message: '견적서 사진을 올렸어요', attachment_id: '7fa459ea-ee8a-3ca4-894e-db77e160355e' })

  await page.getByRole('button', { name: '이 견적으로 예후 다이어리 시작하기' }).click()
  await expect(page.getByRole('dialog', { name: '로그인 또는 회원가입' })).toContainText('로그인한 회원만')
})
