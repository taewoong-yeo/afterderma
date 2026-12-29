// 백엔드 주소. 배포(Vercel)에서는 VITE_API_URL 을 반드시 넣어야 한다.
// 로컬 개발(npm run dev)에서만 값이 없을 때 http://localhost:8000 을 쓴다.
const API_URL = (
  import.meta.env.VITE_API_URL || (import.meta.env.DEV ? 'http://localhost:8000' : '')
).replace(/\/+$/, '')

export type Me = { id: string; email: string | null; provider: string | null }

export async function fetchMe(accessToken: string): Promise<Me> {
  if (!API_URL) throw new Error('VITE_API_URL 이 설정되지 않았습니다.')
  const res = await fetch(`${API_URL}/me`, {
    headers: { Authorization: `Bearer ${accessToken}` },
  })
  if (!res.ok) throw new Error(`/me ${res.status}`)
  return (await res.json()) as Me
}
