/** access token(JWT) 안의 is_anonymous 값. 서명 검증은 서버가 하므로 여기서는 읽기만 한다. */
export function tokenIsAnonymous(token: string | undefined): boolean | null {
  if (!token) return null
  try {
    const payload = token.split('.')[1].replace(/-/g, '+').replace(/_/g, '/')
    const json = JSON.parse(atob(payload.padEnd(payload.length + ((4 - (payload.length % 4)) % 4), '=')))
    return typeof json.is_anonymous === 'boolean' ? json.is_anonymous : null
  } catch {
    return null
  }
}
