import { vi } from 'vitest'
import type { ReactNode } from 'react'
import { AuthContext, type AuthState } from '../auth/context'

export function fakeAuth(overrides: Partial<AuthState> = {}): AuthState {
  return {
    status: 'signedOut',
    session: null,
    user: null,
    isGuest: false,
    me: null,
    meError: null,
    redirectError: null,
    enterGuest: vi.fn(),
    signInWithProvider: vi.fn().mockResolvedValue(null),
    sendEmailCode: vi.fn().mockResolvedValue(null),
    verifyEmailCode: vi.fn().mockResolvedValue(null),
    sendPhoneCode: vi.fn().mockResolvedValue(null),
    verifyPhoneCode: vi.fn().mockResolvedValue(null),
    signOut: vi.fn().mockResolvedValue(undefined),
    ...overrides,
  }
}

export function withAuth(value: AuthState) {
  return ({ children }: { children: ReactNode }) => (
    <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
  )
}
