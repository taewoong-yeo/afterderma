import { createClient, type SupabaseClient } from '@supabase/supabase-js'

const url = import.meta.env.VITE_SUPABASE_URL as string | undefined
const key = import.meta.env.VITE_SUPABASE_PUBLISHABLE_KEY as string | undefined

export const supabaseConfigured = Boolean(url && key)

// 환경 변수가 없으면 null: 화면은 뜨고, 로그인 시도 시 안내 문구를 보여준다.
export const supabase: SupabaseClient | null = supabaseConfigured
  ? createClient(url!, key!, {
      auth: { flowType: 'pkce', detectSessionInUrl: true, persistSession: true },
    })
  : null

export type ProviderSettings = Record<string, boolean>

// Supabase Auth 의 공개 설정(어떤 로그인 방식이 켜져 있는지)을 조회한다.
export async function fetchEnabledProviders(): Promise<ProviderSettings | null> {
  if (!url || !key) return null
  try {
    const res = await fetch(`${url}/auth/v1/settings`, { headers: { apikey: key } })
    if (!res.ok) return null
    const body = (await res.json()) as { external?: ProviderSettings }
    return body.external ?? null
  } catch {
    return null
  }
}
