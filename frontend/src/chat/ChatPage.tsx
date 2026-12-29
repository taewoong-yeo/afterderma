import { useEffect, useRef, useState, type FormEvent } from 'react'
import { Icon } from '@iconify/react'
import { useAuth } from '../auth/context'
import { api, ApiError, type ChatEvent, type QuoteReport, type SlotElicitation } from '../lib/api'
import { todayKst } from '../lib/format'
import { shrinkImage } from '../lib/image'
import { navigate } from '../lib/router'
import { readSse } from '../lib/sse'
import { paperclip, pencil, plus, send, x } from '../icons/doodle'
import { DIARY_LOGIN_REASON } from '../components/MemberOnly'
import { QuoteReportCard } from './QuoteReportCard'

const SESSION_KEY = 'afterderma:chat-session'
const EXAMPLE = '강남 A의원 울쎄라 300샷 + 쥬베룩 2바이알 180만원 견적 받았어요'

type UserItem = { kind: 'user'; id: string; text: string; attachmentUrl?: string | null }
type BotItem = {
  kind: 'bot'
  id: string
  text: string
  status: string | null
  slot: SlotElicitation | null
  report: QuoteReport | null
  error: string | null
  streaming: boolean
}
type Item = UserItem | BotItem

const today = new Intl.DateTimeFormat('ko-KR', { year: 'numeric', month: 'long', day: 'numeric', weekday: 'short' }).format(new Date())
let seq = 0
const nextId = () => `local-${++seq}`

export function ChatPage({ onLoginRequest }: { onLoginRequest: (reason?: string) => void }) {
  const { status, isGuest, accessToken, guestError } = useAuth()
  const [items, setItems] = useState<Item[]>([])
  const [sessionId, setSessionId] = useState<string | null>(() => sessionStorage.getItem(SESSION_KEY))
  const [draft, setDraft] = useState('')
  const [busy, setBusy] = useState(false)
  const [attachment, setAttachment] = useState<{ id: string; url: string } | null>(null)
  const [uploading, setUploading] = useState(false)
  const [notice, setNotice] = useState<string | null>(null)
  const [diaryFor, setDiaryFor] = useState<QuoteReport | null>(null)
  const fileRef = useRef<HTMLInputElement>(null)
  const endRef = useRef<HTMLDivElement>(null)
  const abortRef = useRef<AbortController | null>(null)

  useEffect(() => () => abortRef.current?.abort(), [])
  useEffect(() => {
    // 중괄호로 감싸 반환값을 버린다. 최신 브라우저의 scrollIntoView 는 Promise 를 돌려주는데,
    // effect 가 함수가 아닌 값을 돌려주면 React 가 정리(cleanup) 때 오류를 낸다.
    endRef.current?.scrollIntoView?.({ block: 'end' })
  }, [items])

  // 새로고침 / 로그인 전환 후 돌아오면 지난 대화를 다시 불러온다 (같은 user id 라서 그대로 보임)
  // 처음 화면을 열 때 저장돼 있던 세션만 복원한다 (대화 중에 새로 생긴 세션은 이미 화면에 있음)
  const toRestore = useRef(sessionId)
  useEffect(() => {
    const sid = toRestore.current
    if (!accessToken || !sid) return
    toRestore.current = null
    let cancelled = false
    let finished = false
    ;(async () => {
      try {
        const { messages } = await api.chatMessages(accessToken, sid)
        const loaded: Item[] = []
        for (const m of messages) {
          if (m.role === 'USER') loaded.push({ kind: 'user', id: m.message_id, text: m.content, attachmentUrl: m.attachment_preview_url })
          else {
            const report = m.report_id ? await api.quoteReport(accessToken, m.report_id).catch(() => null) : null
            loaded.push({ kind: 'bot', id: m.message_id, text: m.content, status: null, slot: null, report, error: null, streaming: false })
          }
        }
        if (!cancelled) setItems(loaded)
      } catch {
        sessionStorage.removeItem(SESSION_KEY)
        if (!cancelled) setSessionId(null)
      } finally {
        finished = !cancelled
      }
    })()
    return () => {
      cancelled = true
      if (!finished) toRestore.current = sid // StrictMode 처럼 effect 가 다시 돌면 한 번 더 시도
    }
  }, [accessToken])

  const updateBot = (id: string, patch: (b: BotItem) => Partial<BotItem>) =>
    setItems((prev) => prev.map((it) => (it.id === id && it.kind === 'bot' ? { ...it, ...patch(it) } : it)))

  async function sendMessage(text: string, quickReplyValue?: string) {
    const message = text.trim() || (attachment ? '견적서 사진을 올렸어요' : '')
    if (!message || busy) return
    if (!accessToken) {
      setNotice(guestError ?? '잠시 후 다시 시도해 주세요. (로그인 준비 중)')
      return
    }
    const botId = nextId()
    setItems((prev) => [
      ...prev.map((it) => (it.kind === 'bot' ? { ...it, slot: null } : it)),
      { kind: 'user', id: nextId(), text: message, attachmentUrl: attachment?.url },
      { kind: 'bot', id: botId, text: '', status: '읽는 중...', slot: null, report: null, error: null, streaming: true },
    ])
    const attachmentId = attachment?.id ?? null
    setDraft('')
    setAttachment(null)
    setNotice(null)
    setBusy(true)
    const controller = new AbortController()
    abortRef.current = controller
    try {
      const res = await api.chatStream(
        accessToken,
        { session_id: sessionId, message, attachment_id: attachmentId, quick_reply_value: quickReplyValue ?? null },
        controller.signal,
      )
      for await (const raw of readSse(res)) {
        const ev = raw as ChatEvent
        if (ev.event === 'session_init') {
          setSessionId(ev.data.session_id)
          sessionStorage.setItem(SESSION_KEY, ev.data.session_id)
        } else if (ev.event === 'agent_status') updateBot(botId, () => ({ status: ev.data.display_text }))
        else if (ev.event === 'slot_elicitation') updateBot(botId, () => ({ slot: ev.data, text: ev.data.question }))
        else if (ev.event === 'ui_quote_report') updateBot(botId, () => ({ report: ev.data }))
        else if (ev.event === 'message_delta') updateBot(botId, (b) => ({ text: b.text + ev.data.text, status: null }))
        else if (ev.event === 'error') updateBot(botId, () => ({ error: ev.data.message }))
      }
    } catch (e) {
      if ((e as Error).name !== 'AbortError') {
        const msg = e instanceof ApiError ? e.message : '답변을 받지 못했어요. 다시 시도해 주세요.'
        updateBot(botId, () => ({ error: msg }))
      }
    } finally {
      updateBot(botId, () => ({ streaming: false, status: null }))
      setBusy(false)
    }
  }

  async function attach(file: File | undefined) {
    if (!file || !accessToken) return
    setUploading(true)
    setNotice(null)
    try {
      const res = await api.uploadAttachment(accessToken, await shrinkImage(file))
      setAttachment({ id: res.attachment_id, url: res.preview_url })
    } catch (e) {
      setNotice(e instanceof ApiError ? e.message : '사진을 올리지 못했어요.')
    } finally {
      setUploading(false)
      if (fileRef.current) fileRef.current.value = ''
    }
  }

  function startDiary(report: QuoteReport) {
    if (isGuest || status !== 'signedIn') return onLoginRequest(DIARY_LOGIN_REASON)
    setDiaryFor(report)
  }

  function reset() {
    abortRef.current?.abort()
    sessionStorage.removeItem(SESSION_KEY)
    setSessionId(null)
    setItems([])
    setDiaryFor(null)
  }

  function submit(e: FormEvent) {
    e.preventDefault()
    void sendMessage(draft)
  }

  const last = items[items.length - 1]
  const chips = last?.kind === 'bot' && !last.streaming ? last.slot : null

  return (
    <main className="page">
      <section className="diary chat">
        <div className="chat-head">
          <p className="date">{today}</p>
          {items.length > 0 && (
            <button type="button" className="pill" onClick={reset}><Icon icon={plus} width={14} aria-hidden="true" /> 새 상담</button>
          )}
        </div>
        {items.length === 0 ? (
          <div className="chat-empty">
            <h1 className="prompt">받은 시술 견적을<br />같이 따져 볼게요</h1>
            <p className="muted">견적서 사진을 올리거나, 병원·시술·금액을 적어 주세요. 시술이 피부 어느 층에 닿는지, 지난 시술·일정과 겹치는지 정리해 드려요.</p>
            <button type="button" className="chip example" onClick={() => void sendMessage(EXAMPLE)} disabled={busy}>예: {EXAMPLE}</button>
          </div>
        ) : (
          <ol className="thread" aria-live="polite">
            {items.map((it) =>
              it.kind === 'user' ? (
                <li key={it.id} className="msg-user">
                  {it.attachmentUrl && <img className="attach-thumb" src={it.attachmentUrl} alt="첨부한 견적서" referrerPolicy="no-referrer" />}
                  <p>{it.text}</p>
                </li>
              ) : (
                <li key={it.id} className="msg-bot">
                  {it.status && <p className="agent-status" role="status"><Icon icon={pencil} width={16} aria-hidden="true" /> {it.status}</p>}
                  {it.report && (
                    <QuoteReportCard report={it.report} onStartDiary={() => startDiary(it.report!)} />
                  )}
                  {it.text && <p className="bot-text">{it.text}</p>}
                  {it.error && <p className="msg error" role="alert">{it.error}</p>}
                </li>
              ),
            )}
          </ol>
        )}
        {diaryFor && <StartDiaryForm report={diaryFor} onCancel={() => setDiaryFor(null)} />}
        <div ref={endRef} />
        <p className="mode-note">
          {isGuest && '게스트 모드: 로그인하면 지금 상담이 내 계정으로 이어져요.'}
          {status === 'signedOut' && guestError}
        </p>
      </section>

      {chips && (
        <div className="quick-replies" role="group" aria-label="빠른 답변">
          {chips.options.map((o) => (
            <button key={o.value} type="button" className="chip" onClick={() => void sendMessage(o.label, o.value)} disabled={busy}>
              {o.label}
            </button>
          ))}
        </div>
      )}

      <form className="composer" onSubmit={submit}>
        {attachment && (
          <div className="pending-attach">
            <img src={attachment.url} alt="올릴 견적서" referrerPolicy="no-referrer" />
            <button type="button" className="icon-inline" aria-label="첨부 취소" onClick={() => setAttachment(null)}><Icon icon={x} width={16} /></button>
          </div>
        )}
        <button type="button" className="icon-inline attach" aria-label="견적서 사진 첨부" onClick={() => fileRef.current?.click()} disabled={uploading || busy}>
          <Icon icon={paperclip} width={22} aria-hidden="true" />
        </button>
        <input ref={fileRef} type="file" accept="image/jpeg,image/png,image/webp" hidden aria-label="견적서 사진 고르기"
          onChange={(e) => void attach(e.target.files?.[0])} />
        <input
          aria-label="상담 내용 입력"
          placeholder={chips?.allow_free_text === false ? '위에서 골라 주세요' : uploading ? '사진 올리는 중…' : '받은 견적을 적어 보세요'}
          value={draft}
          maxLength={2000}
          onChange={(e) => setDraft(e.target.value)}
        />
        <button type="submit" className="send" disabled={busy || (!draft.trim() && !attachment)}>
          <Icon icon={send} width={18} aria-hidden="true" /> 입력
        </button>
      </form>
      {notice && <p className="msg error composer-notice" role="alert">{notice}</p>}
    </main>
  )
}

/** 리포트 → 다이어리. 시술일과 실제 결제액만 물어보고, 나머지(병원, 시술 항목)는 리포트에서 가져온다. */
function StartDiaryForm({ report, onCancel }: { report: QuoteReport; onCancel: () => void }) {
  const { accessToken } = useAuth()
  const [performedAt, setPerformedAt] = useState(todayKst())
  const [paid, setPaid] = useState(report.price_analysis.quoted_price?.toString() ?? '')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function create(e: FormEvent) {
    e.preventDefault()
    if (!accessToken) return
    setBusy(true)
    setError(null)
    const amount = Number(paid.replace(/[^\d]/g, ''))
    try {
      const res = await api.createDiary(accessToken, {
        draft_report_id: report.report_id,
        performed_at: performedAt,
        ...(paid.trim() && Number.isFinite(amount) && { total_paid_cost: amount }),
      })
      navigate(`/diary/${res.diary_id}`)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : '다이어리를 만들지 못했어요.')
      setBusy(false)
    }
  }

  return (
    <form className="form start-diary" onSubmit={create} aria-label="예후 다이어리 시작">
      <p className="hand">{report.clinic_env.clinic_name ?? '이 견적'}으로 다이어리를 만들어요. D-0 · D+1 · D+4 · D+28 촬영일이 잡혀요.</p>
      <label className="row-field">
        <span>시술일</span>
        <input type="date" value={performedAt} onChange={(e) => setPerformedAt(e.target.value)} />
      </label>
      <label className="row-field">
        <span>실제 결제액 (견적과 다르면 고쳐 주세요)</span>
        <input inputMode="numeric" value={paid} onChange={(e) => setPaid(e.target.value)} />
      </label>
      {error && <p className="msg error" role="alert">{error}</p>}
      <div className="row-buttons">
        <button type="button" className="secondary" onClick={onCancel}>취소</button>
        <button type="submit" className="primary" disabled={busy}>{busy ? '만드는 중…' : '다이어리 만들기'}</button>
      </div>
    </form>
  )
}
