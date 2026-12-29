import { beforeEach, describe, expect, it, vi } from 'vitest'
import { useEffect } from 'react'
import { act, render, waitFor } from '@testing-library/react'
import { useAuth, type AuthState } from './context'

// supabase 클라이언트를 가짜로 바꿔, 게스트 → 회원 전환 때 어떤 함수를 부르는지 본다.
const auth = vi.hoisted(() => ({
  getSession: vi.fn(),
  onAuthStateChange: vi.fn(),
  signInAnonymously: vi.fn(),
  linkIdentity: vi.fn(),
  signInWithOAuth: vi.fn(),
  updateUser: vi.fn(),
  signInWithOtp: vi.fn(),
  refreshSession: vi.fn(),
}))
vi.mock('../lib/supabase', () => ({
  supabase: { auth },
  fetchEnabledProviders: async () => ({ google: true, kakao: true }),
}))
vi.mock('../lib/api', async (orig) => ({
  ...(await orig<typeof import('../lib/api')>()),
  api: { me: vi.fn(async () => ({ user_type: 'GUEST' })) },
}))

const { AuthProvider } = await import('./AuthProvider')

const b64 = (o: object) => btoa(JSON.stringify(o)).replace(/=+$/, '')
const session = (anonymous: boolean, tokenAnonymous = anonymous) => ({
  access_token: `h.${b64({ sub: 'u1', is_anonymous: tokenAnonymous })}.s`,
  user: { id: 'u1', is_anonymous: anonymous },
})

const box = { state: null as unknown as AuthState }
function Probe() {
  const value = useAuth()
  useEffect(() => {
    box.state = value
  })
  return null
}

let emit: (event: string, s: unknown) => void
beforeEach(() => {
  vi.clearAllMocks()
  sessionStorage.clear()
  auth.onAuthStateChange.mockImplementation((cb) => {
    emit = cb
    return { data: { subscription: { unsubscribe: vi.fn() } } }
  })
  auth.refreshSession.mockResolvedValue({ data: {}, error: null })
})

async function mount(initial: unknown) {
  auth.getSession.mockResolvedValue({ data: { session: initial } })
  render(<AuthProvider><Probe /></AuthProvider>)
  await waitFor(() => expect(box.state.status).not.toBe('loading'))
}

describe('AuthProvider (게스트 = 익명 로그인)', () => {
  it('둘러보기는 signInAnonymously 를 부른다', async () => {
    auth.signInAnonymously.mockResolvedValue({ data: {}, error: null })
    await mount(null)
    await act(() => box.state.enterGuest())
    expect(auth.signInAnonymously).toHaveBeenCalled()
    expect(box.state.guestError).toBeNull()
  })

  it('익명 로그인이 꺼져 있으면 안내 문구를 남긴다', async () => {
    auth.signInAnonymously.mockResolvedValue({ data: {}, error: { code: 'anonymous_provider_disabled', message: 'Anonymous sign-ins are disabled' } })
    await mount(null)
    await act(() => box.state.enterGuest())
    expect(box.state.guestError).toContain('게스트 둘러보기')
  })

  it('게스트가 카카오를 누르면 linkIdentity (같은 user id 유지)', async () => {
    auth.linkIdentity.mockResolvedValue({ data: { url: 'https://kakao' }, error: null })
    await mount(session(true))
    expect(box.state.isGuest).toBe(true)
    await act(async () => expect(await box.state.signInWithProvider('kakao')).toBeNull())
    expect(auth.linkIdentity).toHaveBeenCalledWith({ provider: 'kakao', options: { redirectTo: window.location.origin } })
    expect(auth.signInWithOAuth).not.toHaveBeenCalled()
  })

  it('연결이 안 되면(manual linking 꺼짐 등) 일반 OAuth 로그인으로 넘어간다', async () => {
    auth.linkIdentity.mockResolvedValue({ data: { url: null }, error: { code: 'manual_linking_disabled', message: 'Manual linking is disabled' } })
    auth.signInWithOAuth.mockResolvedValue({ data: {}, error: null })
    await mount(session(true))
    await act(() => box.state.signInWithProvider('google'))
    expect(auth.signInWithOAuth).toHaveBeenCalledWith({ provider: 'google', options: { redirectTo: window.location.origin } })
  })

  it('회원은 바로 signInWithOAuth', async () => {
    auth.signInWithOAuth.mockResolvedValue({ data: {}, error: null })
    await mount(null)
    await act(() => box.state.signInWithProvider('google'))
    expect(auth.linkIdentity).not.toHaveBeenCalled()
    expect(auth.signInWithOAuth).toHaveBeenCalled()
  })

  it('게스트의 이메일 전환은 updateUser({ email }), 이미 가입된 이메일이면 로그인 메일로', async () => {
    auth.updateUser.mockResolvedValueOnce({ data: {}, error: null })
    await mount(session(true))
    await act(() => box.state.sendEmailLink('me@example.com'))
    expect(auth.updateUser).toHaveBeenCalledWith({ email: 'me@example.com' }, { emailRedirectTo: window.location.origin })
    expect(auth.signInWithOtp).not.toHaveBeenCalled()

    auth.updateUser.mockResolvedValueOnce({ data: {}, error: { code: 'email_exists', message: 'exists' } })
    auth.signInWithOtp.mockResolvedValue({ data: {}, error: null })
    await act(() => box.state.sendEmailLink('old@example.com'))
    expect(auth.signInWithOtp).toHaveBeenCalled()
  })

  it('전환 직후 토큰에 is_anonymous=true 가 남아 있으면 refreshSession 을 부른다', async () => {
    await mount(session(true))
    act(() => emit('USER_UPDATED', session(false, true)))
    await waitFor(() => expect(auth.refreshSession).toHaveBeenCalled())
    expect(box.state.isGuest).toBe(false)
  })
})
