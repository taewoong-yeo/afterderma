import { createContext, useContext } from 'react'
import type { Session, User } from '@supabase/supabase-js'
import type { Me } from '../lib/api'

export type OAuthProvider = 'google' | 'kakao'

/** 실패하면 한국어 오류 문구, 성공하면 null 을 돌려준다. */
type Result = Promise<string | null>

export type AuthState = {
  status: 'loading' | 'signedOut' | 'signedIn'
  session: Session | null
  user: User | null
  isGuest: boolean
  me: Me | null
  meError: string | null
  redirectError: string | null
  enterGuest: () => void
  signInWithProvider: (provider: OAuthProvider) => Result
  /** 로그인 링크(사용자 지정 템플릿이면 코드도)가 담긴 메일을 보낸다. */
  sendEmailLink: (email: string) => Result
  /** 메일에 코드가 들어 있을 때(사용자 SMTP + {{ .Token }} 템플릿)만 쓰는 보조 경로. */
  verifyEmailCode: (email: string, code: string) => Result
  signOut: () => Promise<void>
}

export const AuthContext = createContext<AuthState | null>(null)

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext)
  if (!ctx) throw new Error('useAuth 는 AuthProvider 안에서만 쓸 수 있어요.')
  return ctx
}
