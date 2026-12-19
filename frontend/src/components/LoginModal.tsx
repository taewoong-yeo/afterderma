import { useEffect, useId, useRef, useState, type FormEvent } from 'react'
import { Icon } from '@iconify/react'
import { useAuth, type OAuthProvider } from '../auth/context'
import { toE164 } from '../lib/phone'
import { arrowLeft, call, mail, x } from '../icons/doodle'
import { AppleLogo, GoogleG } from './BrandIcons'

type Step =
  | { kind: 'choose' }
  | { kind: 'email-code'; email: string }
  | { kind: 'phone' }
  | { kind: 'phone-code'; phone: string }

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/

export function LoginModal({ onClose }: { onClose: () => void }) {
  const auth = useAuth()
  const titleId = useId()
  const [step, setStep] = useState<Step>({ kind: 'choose' })
  const [email, setEmail] = useState('')
  const [phone, setPhone] = useState('')
  const [code, setCode] = useState('')
  const [error, setError] = useState<string | null>(auth.redirectError)
  const [notice, setNotice] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const firstFieldRef = useRef<HTMLInputElement>(null)

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])

  useEffect(() => {
    if (step.kind !== 'choose') firstFieldRef.current?.focus()
  }, [step.kind])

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
    setStep(next)
  }

  const oauth = (provider: OAuthProvider) => run(() => auth.signInWithProvider(provider))

  function submitEmail(e: FormEvent) {
    e.preventDefault()
    const value = email.trim()
    if (!EMAIL_RE.test(value)) return setError('이메일 주소를 다시 확인해 주세요.')
    run(() => auth.sendEmailCode(value), () => go({ kind: 'email-code', email: value }))
  }

  function submitPhone(e: FormEvent) {
    e.preventDefault()
    const value = toE164(phone)
    if (!value) return setError('휴대 전화 번호를 다시 확인해 주세요. 예: 010-1234-5678')
    run(() => auth.sendPhoneCode(value), () => go({ kind: 'phone-code', phone: value }))
  }

  function submitCode(e: FormEvent) {
    e.preventDefault()
    const token = code.replace(/\D/g, '')
    if (step.kind === 'email-code') {
      if (token.length < 6) return setError('메일로 받은 코드를 모두 입력해 주세요.')
      run(() => auth.verifyEmailCode(step.email, token))
    } else if (step.kind === 'phone-code') {
      if (token.length !== 6) return setError('문자로 받은 6자리 코드를 입력해 주세요.')
      run(() => auth.verifyPhoneCode(step.phone, token))
    }
  }

  function resend() {
    if (step.kind === 'email-code')
      run(() => auth.sendEmailCode(step.email), () => setNotice('코드를 다시 보냈어요.'))
    if (step.kind === 'phone-code')
      run(() => auth.sendPhoneCode(step.phone), () => setNotice('코드를 다시 보냈어요.'))
  }

  return (
    <div className="backdrop">
      <div className="sheet" role="dialog" aria-modal="true" aria-labelledby={titleId}>
        <span className="sheet-handle" aria-hidden="true" />
        <button type="button" className="icon-btn close" onClick={onClose} aria-label="닫고 게스트로 둘러보기">
          <Icon icon={x} width={22} />
        </button>

        {step.kind !== 'choose' && (
          <button type="button" className="icon-btn back" onClick={() => go({ kind: 'choose' })} aria-label="이전으로">
            <Icon icon={arrowLeft} width={22} />
          </button>
        )}

        <h2 id={titleId} className="sheet-title">
          {step.kind === 'choose' && '로그인 또는 회원가입'}
          {step.kind === 'email-code' && '메일함을 확인해 주세요'}
          {step.kind === 'phone' && '휴대 전화 번호로 계속하기'}
          {step.kind === 'phone-code' && '문자를 확인해 주세요'}
        </h2>

        {step.kind === 'choose' && (
          <>
            <p className="sheet-sub">더 스마트한 응답, 파일 및 이미지 업로드 등을 이용할 수 있습니다.</p>
            <div className="options">
              <button type="button" className="option google" onClick={() => oauth('google')} disabled={busy}>
                <GoogleG /> <span>Google 계정으로 계속하기</span>
              </button>
              <button type="button" className="option apple" onClick={() => oauth('apple')} disabled={busy}>
                <AppleLogo /> <span>Apple로 계속하기</span>
              </button>
              <button type="button" className="option" onClick={() => go({ kind: 'phone' })} disabled={busy}>
                <Icon icon={call} width={20} /> <span>휴대 전화 번호로 계속하기</span>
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
        )}

        {step.kind === 'phone' && (
          <form onSubmit={submitPhone} noValidate className="stack">
            <p className="sheet-sub">입력한 번호로 6자리 인증 코드를 보내 드려요.</p>
            <label className="field">
              <Icon icon={call} width={20} aria-hidden="true" />
              <input
                ref={firstFieldRef}
                type="tel"
                inputMode="tel"
                autoComplete="tel"
                placeholder="010-1234-5678"
                aria-label="휴대 전화 번호"
                value={phone}
                onChange={(e) => setPhone(e.target.value)}
              />
            </label>
            <button type="submit" className="primary" disabled={busy}>
              {busy ? '보내는 중…' : '인증 코드 받기'}
            </button>
          </form>
        )}

        {(step.kind === 'email-code' || step.kind === 'phone-code') && (
          <form onSubmit={submitCode} noValidate className="stack">
            <p className="sheet-sub">
              <strong>{step.kind === 'email-code' ? step.email : step.phone}</strong>
              {step.kind === 'email-code' ? ' 으로 보낸 인증 코드를 적어 주세요.' : ' 으로 보낸 6자리 코드를 적어 주세요.'}
            </p>
            <input
              ref={firstFieldRef}
              className="code-input"
              type="text"
              inputMode="numeric"
              autoComplete="one-time-code"
              maxLength={step.kind === 'phone-code' ? 6 : 10}
              placeholder="000000"
              aria-label="인증 코드"
              value={code}
              onChange={(e) => setCode(e.target.value.replace(/\D/g, ''))}
            />
            <button type="submit" className="primary" disabled={busy}>
              {busy ? '확인하는 중…' : '확인'}
            </button>
            <button type="button" className="text-btn" onClick={resend} disabled={busy}>
              코드를 받지 못했나요? 다시 보내기
            </button>
          </form>
        )}

        <p className="msg" role="status" aria-live="polite">{notice}</p>
        {error && <p className="msg error" role="alert">{error}</p>}
      </div>
    </div>
  )
}
