import { useEffect, useId, useRef, useState, type FormEvent } from 'react'
import { Icon } from '@iconify/react'
import { useAuth, type OAuthProvider } from '../auth/context'
import { arrowLeft, mail, x } from '../icons/doodle'
import { GoogleG, KakaoSymbol } from './BrandIcons'

type Step = { kind: 'choose' } | { kind: 'email-sent'; email: string }

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/

export function LoginModal({ onClose, reason }: { onClose: () => void; reason?: string }) {
  const auth = useAuth()
  const titleId = useId()
  const [step, setStep] = useState<Step>({ kind: 'choose' })
  const [email, setEmail] = useState('')
  const [codeOpen, setCodeOpen] = useState(false)
  const [code, setCode] = useState('')
  const [error, setError] = useState<string | null>(auth.redirectError)
  const [notice, setNotice] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const codeRef = useRef<HTMLInputElement>(null)

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])

  useEffect(() => {
    if (codeOpen) codeRef.current?.focus()
  }, [codeOpen])

  async function run(task: () => Promise<string | null>, onOk?: () => void) {
    setBusy(true)
    setError(null)
    setNotice(null)
    const message = await task()
    setBusy(false)
    if (message) setError(message)
    else onOk?.()
  }

  const go = (next: Step) => {
    setError(null)
    setNotice(null)
    setCode('')
    setCodeOpen(false)
    setStep(next)
  }

  const oauth = (provider: OAuthProvider) => run(() => auth.signInWithProvider(provider))

  function submitEmail(e: FormEvent) {
    e.preventDefault()
    const value = email.trim()
    if (!EMAIL_RE.test(value)) return setError('이메일 주소를 다시 확인해 주세요.')
    run(() => auth.sendEmailLink(value), () => go({ kind: 'email-sent', email: value }))
  }

  function submitCode(e: FormEvent) {
    e.preventDefault()
    if (step.kind !== 'email-sent') return
    const token = code.replace(/\D/g, '')
    if (token.length < 6) return setError('메일로 받은 코드를 모두 입력해 주세요.')
    run(() => auth.verifyEmailCode(step.email, token))
  }

  function resend() {
    if (step.kind !== 'email-sent') return
    run(() => auth.sendEmailLink(step.email), () => setNotice('메일을 다시 보냈어요.'))
  }

  return (
    <div className="backdrop">
      <div className="sheet" role="dialog" aria-modal="true" aria-labelledby={titleId}>
        <span className="sheet-handle" aria-hidden="true" />
        <button type="button" className="icon-btn close" onClick={onClose} aria-label={auth.status === 'signedOut' ? '닫고 게스트로 둘러보기' : '닫기'}>
          <Icon icon={x} width={22} />
        </button>

        {step.kind === 'choose' ? (
          <>
            <h2 id={titleId} className="sheet-title">로그인 또는 회원가입</h2>
            <p className="sheet-sub">
              {reason ?? '상담 기록을 이어 보고, 예후 다이어리로 시술 후 경과를 남길 수 있어요.'}
            </p>
            <div className="options">
              <button type="button" className="option google" onClick={() => oauth('google')} disabled={busy}>
                <GoogleG /> <span>Google 계정으로 계속하기</span>
              </button>
              <button type="button" className="option kakao" onClick={() => oauth('kakao')} disabled={busy}>
                <KakaoSymbol /> <span>카카오 로그인</span>
              </button>
            </div>
            <div className="divider" role="separator"><span>또는</span></div>
            <form onSubmit={submitEmail} noValidate className="stack">
              <label className="field">
                <Icon icon={mail} width={20} aria-hidden="true" />
                <input
                  type="email"
                  inputMode="email"
                  autoComplete="email"
                  placeholder="이메일 주소"
                  aria-label="이메일 주소"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                />
              </label>
              <button type="submit" className="primary" disabled={busy}>
                {busy ? '잠시만요…' : '계속'}
              </button>
            </form>
          </>
        ) : (
          <>
            <button type="button" className="icon-btn back" onClick={() => go({ kind: 'choose' })} aria-label="이전으로">
              <Icon icon={arrowLeft} width={22} />
            </button>
            <h2 id={titleId} className="sheet-title">메일함에서 로그인 링크를 눌러 주세요</h2>
            <p className="sheet-sub">
              <strong>{step.email}</strong> 으로 로그인 링크를 보냈어요. 처음이면 가입도 함께 돼요.
            </p>
            <ul className="hints">
              <li>링크는 이 브라우저에서 열어 주세요. 누르면 이 화면으로 돌아와 로그인돼요.</li>
              <li>메일이 안 보이면 스팸함도 확인해 주세요.</li>
            </ul>
            <button type="button" className="secondary" onClick={resend} disabled={busy}>
              {busy && !codeOpen ? '보내는 중…' : '메일 다시 보내기'}
            </button>

            {codeOpen ? (
              <form onSubmit={submitCode} noValidate className="stack code-form">
                <input
                  ref={codeRef}
                  className="code-input"
                  type="text"
                  inputMode="numeric"
                  autoComplete="one-time-code"
                  maxLength={10}
                  placeholder="000000"
                  aria-label="인증 코드"
                  value={code}
                  onChange={(e) => setCode(e.target.value.replace(/\D/g, ''))}
                />
                <button type="submit" className="primary" disabled={busy}>
                  {busy ? '확인하는 중…' : '코드로 로그인'}
                </button>
              </form>
            ) : (
              <button type="button" className="text-btn" onClick={() => setCodeOpen(true)}>
                코드를 받으셨나요? 코드로 로그인하기
              </button>
            )}
          </>
        )}

        <p className="msg" role="status" aria-live="polite">{notice}</p>
        {error && <p className="msg error" role="alert">{error}</p>}
      </div>
    </div>
  )
}
