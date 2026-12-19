const API_URL = (import.meta.env.VITE_API_URL as string | undefined) ?? 'http://localhost:8000'

export type Me = { id: string; email: string | null; phone: string | null; provider: string | null }

export async function fetchMe(accessToken: string): Promise<Me> {
  const res = await fetch(`${API_URL}/me`, {
    headers: { Authorization: `Bearer ${accessToken}` },
  })
  if (!res.ok) throw new Error(`/me ${res.status}`)
  return (await res.json()) as Me
}
