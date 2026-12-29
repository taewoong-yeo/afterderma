import { useState, type FormEvent } from 'react'
import { Icon } from '@iconify/react'
import { useAuth } from '../auth/context'
import { pencil, send } from '../icons/doodle'

type Line = { id: number; who: 'me' | 'note'; text: string }

const today = new Intl.DateTimeFormat('ko-KR', {
  year: 'numeric',
  month: 'long',
  day: 'numeric',
  weekday: 'short',
}).format(new Date())

// 상담(채팅) 기능은 다음 단계. 지금은 입력을 메모리(React state)에만 남기는 자리표시.
// 새로고침하거나 페이지를 떠나면 사라진다 = 게스트 모드의 휘발성 기록.
export function ChatArea(_props: { onLoginRequest?: (reason?: string) => void }) {
  const { status, isGuest, me, meError, guestError } = useAuth()
  const [lines, setLines] = useState<Line[]>([])
  const [draft, setDraft] = useState('')

  function submit(e: FormEvent) {
    e.preventDefault()
    const text = draft.trim()
    if (!text) return
    setLines((prev) => [
      ...prev,
      { id: prev.length * 2, who: 'me', text },
      { id: prev.length * 2 + 1, who: 'note', text: '상담 기능은 곧 열려요. 적어 둔 내용은 이 페이지에만 남아요.' },
    ])
    setDraft('')
  }

  return (
    <main className="page">
      <section className="diary">
        <p className="date">{today}</p>
        {lines.length === 0 ? (
          <h1 className="prompt">채팅으로 피부고민 상담을<br />시작해주세요</h1>
        ) : (
          <ol className="lines">
            {lines.map((l) => (
              <li key={l.id} className={l.who}>{l.text}</li>
            ))}
          </ol>
        )}
        <p className="mode-note">
          {status === 'signedIn' && !isGuest && me && '로그인되었어요. 서버 확인 완료.'}
          {status === 'signedIn' && meError}
          {isGuest && '게스트 모드: 로그인하면 지금 기록이 내 계정으로 이어져요.'}
          {status === 'signedOut' && guestError}
        </p>
      </section>

      <form className="composer" onSubmit={submit}>
        <Icon icon={pencil} width={22} aria-hidden="true" className="composer-icon" />
        <input
          aria-label="상담 내용 입력"
          placeholder="오늘 피부 고민을 적어 보세요"
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
        />
        <button type="submit" className="send" disabled={!draft.trim()}>
          <Icon icon={send} width={18} aria-hidden="true" /> 입력
        </button>
      </form>
    </main>
  )
}
