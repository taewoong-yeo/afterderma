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
    const { data } = supabase.auth.onAuthStateChange((_event, next) => setSession(next))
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

  const sendEmailCode = useCallback(async (email: string) => {
    if (!supabase) return NOT_CONFIGURED
    const { error } = await supabase.auth.signInWithOtp({
      email,
      options: { shouldCreateUser: true },
    })
    return error ? toKoreanAuthError(error) : null
  }, [])

  const verifyEmailCode = useCallback(async (email: string, token: string) => {
    if (!supabase) return NOT_CONFIGURED
    const { error } = await supabase.auth.verifyOtp({ email, token, type: 'email' })
    return error ? toKoreanAuthError(error) : null
  }, [])

  const sendPhoneCode = useCallback(async (phone: string) => {
    if (!supabase) return NOT_CONFIGURED
    if (!(await isEnabled('phone'))) return '휴대 전화 로그인은 아직 준비 중이에요. 다른 방법으로 계속해 주세요.'
    const { error } = await supabase.auth.signInWithOtp({ phone })
    return error ? toKoreanAuthError(error) : null
  }, [])

  const verifyPhoneCode = useCallback(async (phone: string, token: string) => {
    if (!supabase) return NOT_CONFIGURED
    const { error } = await supabase.auth.verifyOtp({ phone, token, type: 'sms' })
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
      sendEmailCode,
      verifyEmailCode,
      sendPhoneCode,
      verifyPhoneCode,
      signOut,
    }),
    [loading, session, isGuest, me, meError, redirectError, enterGuest, signInWithProvider,
      sendEmailCode, verifyEmailCode, sendPhoneCode, verifyPhoneCode, signOut],
  )

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}
