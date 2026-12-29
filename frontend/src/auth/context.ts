import { createContext, useContext } from 'react'
import type { Session, User } from '@supabase/supabase-js'
import type { Me } from '../lib/api'

export type OAuthProvider = 'google' | 'kakao'

/** 실패하면 한국어 오류 문구, 성공하면 null 을 돌려준다. */
type Result = Promise<string | null>

export type AuthState = {
  /** signedIn = Supabase 세션이 있음 (게스트 = 익명 로그인 세션도 포함) */
  status: 'loading' | 'signedOut' | 'signedIn'
  session: Session | null
  user: User | null
  /** 게스트 = Supabase 익명 로그인 사용자 (user.is_anonymous) */
  isGuest: boolean
  /** 서버 호출용 access token. 세션이 없으면 null */
  accessToken: string | null
  me: Me | null
  meError: string | null
  redirectError: string | null
  /** 게스트 시작이 실패했을 때의 안내 (예: 대시보드에서 익명 로그인이 꺼져 있음) */
  guestError: string | null
  /** 로그인 없이 둘러보기 = signInAnonymously() */
  enterGuest: () => Promise<void>
  /** 게스트면 linkIdentity(같은 user id 유지), 아니면 signInWithOAuth */
  signInWithProvider: (provider: OAuthProvider) => Result
  /** 로그인 링크(사용자 지정 템플릿이면 코드도)가 담긴 메일을 보낸다. 게스트면 updateUser({email}) */
  sendEmailLink: (email: string) => Result
  /** 메일에 코드가 들어 있을 때(사용자 SMTP + {{ .Token }} 템플릿)만 쓰는 보조 경로. */
  verifyEmailCode: (email: string, code: string) => Result
  signOut: () => Promise<void>
  refreshMe: () => void
}

export const AuthContext = createContext<AuthState | null>(null)

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext)
  if (!ctx) throw new Error('useAuth 는 AuthProvider 안에서만 쓸 수 있어요.')
  return ctx
}
