import { vi } from 'vitest'
import type { ReactNode } from 'react'
import { AuthContext, type AuthState } from '../auth/context'

export function fakeAuth(overrides: Partial<AuthState> = {}): AuthState {
  return {
    status: 'signedOut',
    session: null,
    user: null,
    isGuest: false,
    accessToken: null,
    me: null,
    meError: null,
    redirectError: null,
    guestError: null,
    enterGuest: vi.fn().mockResolvedValue(undefined),
    signInWithProvider: vi.fn().mockResolvedValue(null),
    sendEmailLink: vi.fn().mockResolvedValue(null),
    verifyEmailCode: vi.fn().mockResolvedValue(null),
    signOut: vi.fn().mockResolvedValue(undefined),
    refreshMe: vi.fn(),
    ...overrides,
  }
}

/** 로그인한 회원 (서버 호출이 가능한 토큰 포함) */
export function memberAuth(overrides: Partial<AuthState> = {}): AuthState {
  return fakeAuth({ status: 'signedIn', accessToken: 'member-token', ...overrides })
}

/** 익명 로그인한 게스트 */
export function guestAuth(overrides: Partial<AuthState> = {}): AuthState {
  return fakeAuth({ status: 'signedIn', isGuest: true, accessToken: 'guest-token', ...overrides })
}

export function withAuth(value: AuthState) {
  return ({ children }: { children: ReactNode }) => (
    <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
  )
}
