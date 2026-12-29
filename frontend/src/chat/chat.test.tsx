import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { guestAuth, memberAuth, withAuth } from '../test/fakeAuth'
import { mockFetch } from '../test/mockFetch'
import { quoteReport, REPORT_ID, SESSION_ID, sseResponse } from '../test/fixtures'
import { ChatPage } from './ChatPage'
import { QuoteReportCard } from './QuoteReportCard'

beforeEach(() => {
  sessionStorage.clear()
  window.history.replaceState(null, '', '/')
})
afterEach(() => vi.unstubAllGlobals())

const reportTurn = () =>
  sseResponse([
    ['session_init', { session_id: SESSION_ID, turn_index: 1 }],
    ['agent_status', { step: 'MAPPING_PROCEDURES', display_text: '시술명을 표준 카탈로그와 맞춰 보는 중...' }],
    ['ui_quote_report', quoteReport],
    ['message_delta', { text: '강남 A의원의 시술 구성을 ' }],
    ['message_delta', { text: '피부 층별로 정리했어요.' }],
    ['done', { session_id: SESSION_ID, draft_report_id: REPORT_ID }],
  ])

describe('견적 리포트 카드', () => {
  it('층 분포, 기억 경고, 다운타임·쿨타임, 면책 문구를 보여 주고 "평균 대비" 는 없다', () => {
    render(<QuoteReportCard report={quoteReport} onStartDiary={vi.fn()} />)
    const card = screen.getByRole('article', { name: '견적 검증 리포트' })
    expect(within(card).getByText('1,800,000원')).toBeInTheDocument()
    const layers = within(card).getByRole('region', { name: '피부 층별 시술 분포' })
    expect(within(layers).getByText(/SMAS/)).toBeInTheDocument()
    expect(within(layers).getByText(/울쎄라 300샷/)).toBeInTheDocument()
    expect(within(card).getByText(/슈링크 \(2026-10\)/)).toBeInTheDocument()
    expect(within(card).getByText('겹침 위험')).toBeInTheDocument()
    expect(within(card).getByText(/권장 180일/)).toBeInTheDocument()
    expect(within(card).getByText(/의학적 진단이나 처방이 아니며/)).toBeInTheDocument()
    expect(card).not.toHaveTextContent('평균 대비')
  })
})

describe('채팅 화면', () => {
  it('보낸 문장을 스트리밍으로 받아 상태 줄 → 리포트 → 글자 순서로 그린다', async () => {
    const calls = mockFetch({ 'POST /chat/stream': () => reportTurn() })
    render(<ChatPage onLoginRequest={vi.fn()} />, { wrapper: withAuth(memberAuth()) })
    await userEvent.type(screen.getByRole('textbox', { name: '상담 내용 입력' }), '강남 A의원 울쎄라 300샷 180만원')
    await userEvent.click(screen.getByRole('button', { name: /입력/ }))

    expect(await screen.findByText('강남 A의원의 시술 구성을 피부 층별로 정리했어요.')).toBeInTheDocument()
    expect(screen.getByRole('article', { name: '견적 검증 리포트' })).toBeInTheDocument()
    expect(calls[0].body).toEqual({
      session_id: null, message: '강남 A의원 울쎄라 300샷 180만원', attachment_id: null, quick_reply_value: null,
    })
    expect(sessionStorage.getItem('afterderma:chat-session')).toBe(SESSION_ID)
  })

  it('역질문 칩을 누르면 라벨은 message, 값은 quick_reply_value 로 같은 세션에 보낸다', async () => {
    const calls = mockFetch({
      'POST /chat/stream': (_u, init) => {
        const body = JSON.parse(String(init.body))
        if (!body.quick_reply_value) {
          return sseResponse([
            ['session_init', { session_id: SESSION_ID, turn_index: 1 }],
            ['slot_elicitation', { slot: 'CLINIC_NAME', question: '어느 병원 견적인가요?', options: [{ label: '병원 이름은 건너뛸게요', value: '__SKIP__' }], allow_free_text: true }],
            ['done', { session_id: SESSION_ID, draft_report_id: null }],
          ])
        }
        return reportTurn()
      },
    })
    render(<ChatPage onLoginRequest={vi.fn()} />, { wrapper: withAuth(memberAuth()) })
    await userEvent.type(screen.getByRole('textbox', { name: '상담 내용 입력' }), '울쎄라')
    await userEvent.click(screen.getByRole('button', { name: /입력/ }))
    const chip = await screen.findByRole('button', { name: '병원 이름은 건너뛸게요' })
    expect(screen.getByText('어느 병원 견적인가요?')).toBeInTheDocument()
    await userEvent.click(chip)
    await screen.findByRole('article', { name: '견적 검증 리포트' })
    expect(calls[1].body).toMatchObject({ session_id: SESSION_ID, message: '병원 이름은 건너뛸게요', quick_reply_value: '__SKIP__' })
    expect(screen.queryByRole('group', { name: '빠른 답변' })).not.toBeInTheDocument()
  })

  it('게스트가 "이 견적으로 예후 다이어리 시작하기" 를 누르면 로그인 창을 연다', async () => {
    mockFetch({ 'POST /chat/stream': () => reportTurn() })
    const onLogin = vi.fn()
    render(<ChatPage onLoginRequest={onLogin} />, { wrapper: withAuth(guestAuth()) })
    await userEvent.type(screen.getByRole('textbox', { name: '상담 내용 입력' }), '견적')
    await userEvent.click(screen.getByRole('button', { name: /입력/ }))
    await userEvent.click(await screen.findByRole('button', { name: '이 견적으로 예후 다이어리 시작하기' }))
    expect(onLogin).toHaveBeenCalledWith(expect.stringContaining('로그인한 회원만'))
  })

  it('회원은 시술일·결제액을 확인하고 리포트로 다이어리를 만든다', async () => {
    const calls = mockFetch({
      'POST /chat/stream': () => reportTurn(),
      'POST /diaries': () => ({ diary_id: '1b4e28ba-2fa1-11d2-883f-0016d3cca427', checkpoints: [] }),
    })
    render(<ChatPage onLoginRequest={vi.fn()} />, { wrapper: withAuth(memberAuth()) })
    await userEvent.type(screen.getByRole('textbox', { name: '상담 내용 입력' }), '견적')
    await userEvent.click(screen.getByRole('button', { name: /입력/ }))
    await userEvent.click(await screen.findByRole('button', { name: '이 견적으로 예후 다이어리 시작하기' }))
    const form = screen.getByRole('form', { name: '예후 다이어리 시작' })
    expect(within(form).getByLabelText(/실제 결제액/)).toHaveValue('1800000')
    await userEvent.click(within(form).getByRole('button', { name: '다이어리 만들기' }))
    await waitFor(() => expect(window.location.pathname).toBe('/diary/1b4e28ba-2fa1-11d2-883f-0016d3cca427'))
    expect(calls.find((c) => c.url.endsWith('/diaries'))?.body).toMatchObject({ draft_report_id: REPORT_ID, total_paid_cost: 1_800_000 })
  })

  it('스트림 중 error 이벤트가 오면 그 문구를 보여 준다', async () => {
    mockFetch({
      'POST /chat/stream': () => sseResponse([
        ['session_init', { session_id: SESSION_ID, turn_index: 1 }],
        ['error', { code: 'INTERNAL_ERROR', message: '답변을 만드는 중 문제가 생겼어요. 다시 시도해 주세요.' }],
      ]),
    })
    render(<ChatPage onLoginRequest={vi.fn()} />, { wrapper: withAuth(memberAuth()) })
    await userEvent.type(screen.getByRole('textbox', { name: '상담 내용 입력' }), '견적')
    await userEvent.click(screen.getByRole('button', { name: /입력/ }))
    expect(await screen.findByRole('alert')).toHaveTextContent('답변을 만드는 중 문제가 생겼어요')
  })

  it('새로고침하면 저장된 세션의 메시지와 리포트를 다시 불러온다', async () => {
    sessionStorage.setItem('afterderma:chat-session', SESSION_ID)
    mockFetch({
      [`/chat/sessions/${SESSION_ID}/messages`]: () => ({
        session_id: SESSION_ID,
        messages: [
          { message_id: 'm1', turn_index: 1, role: 'USER', content: '지난번 견적', attachment_preview_url: null, report_id: null, created_at: '' },
          { message_id: 'm2', turn_index: 1, role: 'ASSISTANT', content: '정리했어요.', attachment_preview_url: null, report_id: REPORT_ID, created_at: '' },
        ],
      }),
      [`/quote-reports/${REPORT_ID}`]: () => quoteReport,
    })
    render(<ChatPage onLoginRequest={vi.fn()} />, { wrapper: withAuth(memberAuth()) })
    expect(await screen.findByText('지난번 견적')).toBeInTheDocument()
    expect(await screen.findByRole('article', { name: '견적 검증 리포트' })).toBeInTheDocument()
  })
})
