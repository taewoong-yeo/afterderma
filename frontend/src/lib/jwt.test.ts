import { describe, expect, it } from 'vitest'
import { tokenIsAnonymous } from './jwt'

const token = (payload: object) => `h.${btoa(JSON.stringify(payload)).replace(/=+$/, '').replace(/\+/g, '-').replace(/\//g, '_')}.s`

describe('tokenIsAnonymous', () => {
  it('JWT 안의 is_anonymous 값을 읽는다 (연결 직후 refreshSession 이 필요한지 판단용)', () => {
    expect(tokenIsAnonymous(token({ sub: 'u', is_anonymous: true }))).toBe(true)
    expect(tokenIsAnonymous(token({ sub: 'u', is_anonymous: false }))).toBe(false)
    expect(tokenIsAnonymous(token({ sub: 'u' }))).toBeNull()
    expect(tokenIsAnonymous('garbage')).toBeNull()
    expect(tokenIsAnonymous(undefined)).toBeNull()
  })
})
