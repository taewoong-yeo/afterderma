import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react'
import type { Session } from '@supabase/supabase-js'
import { supabase, fetchEnabledProviders } from '../lib/supabase'
import { fetchMe, type Me } from '../lib/api'
import { NOT_CONFIGURED, toKoreanAuthError } from '../lib/authErrors'
import { AuthContext, type AuthState, type OAuthProvider } from './context'

const PROVIDER_DISABLED = '이 로그인 방식은 아직 준비 중이에요. 다른 방법으로 계속해 주세요.'

function readRedirectError(): string | null {
  const search = new URLSearchParams(window.location.search)
  const hash = new URLSearchParams(window.location.hash.replace(/^#/, ''))
  const code = search.get('error_code') ?? hash.get('error_code')
  const description = search.get('error_description') ?? hash.get('error_description')
  if (!code && !description && !search.get('error') && !hash.get('error')) return null
  window.history.replaceState(null, '', window.location.pathname)
  return toKoreanAuthError({ code: code ?? undefined, message: description ?? undefined })
}

async function isEnabled(key: string): Promise<boolean> {
  const settings = await fetchEnabledProviders()
  // 설정을 못 읽으면 일단 시도하고, 실패하면 Supabase 의 오류로 안내한다.
  return settings ? Boolean(settings[key]) : true
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [session, setSession] = useState<Session | null>(null)
  const [loading, setLoading] = useState(Boolean(supabase))
  const [isGuest, setIsGuest] = useState(false)
  const [me, setMe] = useState<Me | null>(null)
  const [meError, setMeError] = useState<string | null>(null)
  const [redirectError] = useState(readRedirectError)

  useEffect(() => {
    if (!supabase) return
    supabase.auth.getSession().then(({ data }) => {
      setSession(data.session)
      setLoading(false)
    })
    const { data } = supabase.auth.onAuthStateChange((event, next) => {
      setSession(next)
      // 메일 링크·OAuth 로 돌아오면 주소에 남은 ?code= 를 지운다 (교환은 Supabase JS 가 이미 끝냄).
      if (event === 'SIGNED_IN' && new URLSearchParams(window.location.search).has('code')) {
        window.history.replaceState(null, '', window.location.pathname)
      }
    })
    return () => data.subscription.unsubscribe()
  }, [])

  const accessToken = session?.access_token
  useEffect(() => {
    if (!accessToken) return
    let cancelled = false
    fetchMe(accessToken)
      .then((value) => {
        if (cancelled) return
        setMe(value)
        setMeError(null)
      })
      .catch(() => {
        if (!cancelled) setMeError('서버(/me) 확인에 실패했어요.')
      })
    return () => {
      cancelled = true
    }
  }, [accessToken])

  const signInWithProvider = useCallback(async (provider: OAuthProvider) => {
    if (!supabase) return NOT_CONFIGURED
    if (!(await isEnabled(provider))) return PROVIDER_DISABLED
    const { error } = await supabase.auth.signInWithOAuth({
      provider,
      options: { redirectTo: window.location.origin },
    })
    return error ? toKoreanAuthError(error) : null
  }, [])

  const sendEmailLink = useCallback(async (email: string) => {
    if (!supabase) return NOT_CONFIGURED
    const { error } = await supabase.auth.signInWithOtp({
      email,
      options: { shouldCreateUser: true, emailRedirectTo: window.location.origin },
    })
    return error ? toKoreanAuthError(error) : null
  }, [])

  const verifyEmailCode = useCallback(async (email: string, token: string) => {
    if (!supabase) return NOT_CONFIGURED
    const { error } = await supabase.auth.verifyOtp({ email, token, type: 'email' })
    return error ? toKoreanAuthError(error) : null
  }, [])

  const signOut = useCallback(async () => {
    await supabase?.auth.signOut()
    setMe(null)
    setMeError(null)
  }, [])

  const enterGuest = useCallback(() => setIsGuest(true), [])

  const value = useMemo<AuthState>(
    () => ({
      status: loading ? 'loading' : session ? 'signedIn' : 'signedOut',
      session,
      user: session?.user ?? null,
      isGuest: !session && isGuest,
      me: session ? me : null,
      meError: session ? meError : null,
      redirectError,
      enterGuest,
      signInWithProvider,
      sendEmailLink,
      verifyEmailCode,
      signOut,
    }),
    [loading, session, isGuest, me, meError, redirectError, enterGuest, signInWithProvider,
      sendEmailLink, verifyEmailCode, signOut],
  )

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}
