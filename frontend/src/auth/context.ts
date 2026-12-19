import { createContext, useContext } from 'react'
import type { Session, User } from '@supabase/supabase-js'
import type { Me } from '../lib/api'

export type OAuthProvider = 'google' | 'apple'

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
  sendEmailCode: (email: string) => Result
  verifyEmailCode: (email: string, code: string) => Result
  sendPhoneCode: (phone: string) => Result
  verifyPhoneCode: (phone: string, code: string) => Result
  signOut: () => Promise<void>
}

export const AuthContext = createContext<AuthState | null>(null)

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext)
  if (!ctx) throw new Error('useAuth 는 AuthProvider 안에서만 쓸 수 있어요.')
  return ctx
}
