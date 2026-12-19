import { describe, expect, it } from 'vitest'
import { toE164 } from './phone'

describe('toE164', () => {
  it.each([
    ['010-1234-5678', '+821012345678'],
    ['01012345678', '+821012345678'],
    ['+82 10 1234 5678', '+821012345678'],
    ['1234', null],
    ['', null],
  ])('%s → %s', (input, expected) => {
    expect(toE164(input)).toBe(expected)
  })
})
