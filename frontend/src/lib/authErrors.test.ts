import { describe, expect, it } from 'vitest'
import { GENERIC, toKoreanAuthError } from './authErrors'

describe('toKoreanAuthError', () => {
  it('오류 코드로 문구를 고른다', () => {
    expect(toKoreanAuthError({ code: 'phone_provider_disabled' })).toContain('휴대 전화')
  })
  it('코드가 없으면 메시지로 추정한다', () => {
    expect(toKoreanAuthError({ message: 'Unsupported provider: provider is not enabled' })).toContain('준비 중')
  })
  it('알 수 없으면 일반 문구', () => {
    expect(toKoreanAuthError({ message: '???' })).toBe(GENERIC)
  })
})
