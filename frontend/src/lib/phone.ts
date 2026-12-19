// 010-1234-5678 같은 국내 번호를 Supabase 가 요구하는 E.164(+821012345678)로 바꾼다.
export function toE164(input: string): string | null {
  const trimmed = input.trim()
  const digits = trimmed.replace(/\D/g, '')
  if (trimmed.startsWith('+')) return digits.length >= 8 ? `+${digits}` : null
  if (digits.startsWith('0') && digits.length >= 9 && digits.length <= 11) return `+82${digits.slice(1)}`
  return null
}
