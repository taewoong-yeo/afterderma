import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import type { Session } from '@supabase/supabase-js'
import { supabase, fetchEnabledProviders } from '../lib/supabase'
import { api, type Me } from '../lib/api'
import { NOT_CONFIGURED, toKoreanAuthError } from '../lib/authErrors'
import { tokenIsAnonymous } from '../lib/jwt'
import { AuthContext, type AuthState, type OAuthProvider } from './context'

const PROVIDER_DISABLED = '이 로그인 방식은 아직 준비 중이에요. 다른 방법으로 계속해 주세요.'
// linkIdentity 로 떠났다가 "이미 다른 계정에 연결된 identity" 오류로 돌아오면, 그 계정으로 그냥 로그인시킨다.
const PENDING_LINK = 'afterderma:pending-link-provider'

type RedirectError = { code: string | null; message: string }

function readRedirectError(): RedirectError | null {
  const search = new URLSearchParams(window.location.search)
  const hash = new URLSearchParams(window.location.hash.replace(/^#/, ''))
  const code = search.get('error_code') ?? hash.get('error_code')
  const description = search.get('error_description') ?? hash.get('error_description')
  if (!code && !description && !search.get('error') && !hash.get('error')) return null
  window.history.replaceState(null, '', window.location.pathname)
  return { code, message: toKoreanAuthError({ code: code ?? undefined, message: description ?? undefined }) }
}

async function isEnabled(key: string): Promise<boolean> {
  const settings = await fetchEnabledProviders()
  // 설정을 못 읽으면 일단 시도하고, 실패하면 Supabase 의 오류로 안내한다.
  return settings ? Boolean(settings[key]) : true
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [session, setSession] = useState<Session | null>(null)
  const [loading, setLoading] = useState(Boolean(supabase))
  const [me, setMe] = useState<Me | null>(null)
  const [meError, setMeError] = useState<string | null>(null)
  const [meTick, setMeTick] = useState(0)
  const [guestError, setGuestError] = useState<string | null>(null)
  const [redirect] = useState(readRedirectError)
  const emailLinkMode = useRef(false)

  useEffect(() => {
    if (!supabase) return
    const client = supabase
    client.auth.getSession().then(({ data }) => {
      setSession(data.session)
      setLoading(false)
    })
    const { data } = client.auth.onAuthStateChange((event, next) => {
      setSession(next)
      // 메일 링크·OAuth 로 돌아오면 주소에 남은 ?code= 를 지운다 (교환은 Supabase JS 가 이미 끝냄).
      if (event === 'SIGNED_IN' && new URLSearchParams(window.location.search).has('code')) {
        window.history.replaceState(null, '', window.location.pathname)
      }
      // 게스트 → 회원 전환(linkIdentity, 이메일 확인) 직후에는 사용자 정보는 회원인데 토큰 안의
      // is_anonymous 는 아직 true 다. 그대로 두면 서버가 게스트로 보고 403 을 낸다 → 토큰을 새로 받는다.
      if (next && !next.user.is_anonymous && tokenIsAnonymous(next.access_token) === true) {
        setTimeout(() => void client.auth.refreshSession(), 0)
      }
      if (next && !next.user.is_anonymous) sessionStorage.removeItem(PENDING_LINK)
    })
    return () => data.subscription.unsubscribe()
  }, [])

  // linkIdentity 가 "이미 다른 계정에 연결됨" 으로 실패하면 그 계정으로 로그인한다.
  // (게스트 때의 채팅은 옮겨지지 않는다. 옮기는 API(merge-guest)는 MVP 범위 밖)
  useEffect(() => {
    const pending = sessionStorage.getItem(PENDING_LINK) as OAuthProvider | null
    if (!supabase || !pending || redirect?.code !== 'identity_already_exists') return
    sessionStorage.removeItem(PENDING_LINK)
    void supabase.auth.signInWithOAuth({ provider: pending, options: { redirectTo: window.location.origin } })
  }, [redirect])

  const accessToken = session?.access_token ?? null
  useEffect(() => {
    if (!accessToken) return
    let cancelled = false
    api
      .me(accessToken)
      .then((value) => {
        if (cancelled) return
        setMe(value)
        setMeError(null)
      })
      .catch(() => {
        if (!cancelled) setMeError('서버 확인(/auth/me)에 실패했어요.')
      })
    return () => {
      cancelled = true
    }
  }, [accessToken, meTick])

  const isGuest = Boolean(session?.user.is_anonymous)

  const signInWithProvider = useCallback(
    async (provider: OAuthProvider) => {
      if (!supabase) return NOT_CONFIGURED
      if (!(await isEnabled(provider))) return PROVIDER_DISABLED
      const redirectTo = window.location.origin
      if (isGuest) {
        // 게스트 → 회원: 같은 user id 에 카카오/구글 identity 를 붙인다. 게스트 때 채팅이 그대로 내 것이 된다.
        sessionStorage.setItem(PENDING_LINK, provider)
        const { error } = await supabase.auth.linkIdentity({ provider, options: { redirectTo } })
        if (!error) return null
        sessionStorage.removeItem(PENDING_LINK)
        // manual linking 이 꺼져 있는 등 연결이 안 되면 일반 로그인으로 넘어간다.
      }
      const { error } = await supabase.auth.signInWithOAuth({ provider, options: { redirectTo } })
      return error ? toKoreanAuthError(error) : null
    },
    [isGuest],
  )

  const sendEmailLink = useCallback(
    async (email: string) => {
      if (!supabase) return NOT_CONFIGURED
      const emailRedirectTo = window.location.origin
      if (isGuest) {
        // 게스트 → 회원: signUp 이 아니라 updateUser({ email }) 로 같은 id 에 이메일을 붙인다 (decisions D-3).
        const { error } = await supabase.auth.updateUser({ email }, { emailRedirectTo })
        if (!error) {
          emailLinkMode.current = true
          return null
        }
        if (error.code !== 'email_exists') return toKoreanAuthError(error)
        // 이미 가입된 이메일이면 그 계정으로 로그인 메일을 보낸다.
      }
      emailLinkMode.current = false
      const { error } = await supabase.auth.signInWithOtp({
        email,
        options: { shouldCreateUser: true, emailRedirectTo },
      })
      return error ? toKoreanAuthError(error) : null
    },
    [isGuest],
  )

  const verifyEmailCode = useCallback(async (email: string, token: string) => {
    if (!supabase) return NOT_CONFIGURED
    const type = emailLinkMode.current ? 'email_change' : 'email'
    const { error } = await supabase.auth.verifyOtp({ email, token, type })
    return error ? toKoreanAuthError(error) : null
  }, [])

  const signOut = useCallback(async () => {
    await supabase?.auth.signOut()
    setMe(null)
    setMeError(null)
  }, [])

  const enterGuest = useCallback(async () => {
    if (!supabase) {
      setGuestError(NOT_CONFIGURED)
      return
    }
    const { error } = await supabase.auth.signInAnonymously()
    setGuestError(error ? toKoreanAuthError(error) : null)
  }, [])

  const refreshMe = useCallback(() => setMeTick((n) => n + 1), [])

  const value = useMemo<AuthState>(
    () => ({
      status: loading ? 'loading' : session ? 'signedIn' : 'signedOut',
      session,
      user: session?.user ?? null,
      isGuest,
      accessToken,
      me: session ? me : null,
      meError: session ? meError : null,
      redirectError: redirect?.code === 'identity_already_exists' ? null : (redirect?.message ?? null),
      guestError,
      enterGuest,
      signInWithProvider,
      sendEmailLink,
      verifyEmailCode,
      signOut,
      refreshMe,
    }),
    [loading, session, isGuest, accessToken, me, meError, redirect, guestError, enterGuest,
      signInWithProvider, sendEmailLink, verifyEmailCode, signOut, refreshMe],
  )

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}
