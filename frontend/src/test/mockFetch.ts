import { vi } from 'vitest'

type Handler = (url: string, init: RequestInit) => unknown | Response | Promise<unknown | Response>

/** fetch 를 가로채 경로별로 JSON 을 돌려준다. 호출 기록은 calls 로 확인한다. */
export function mockFetch(routes: Record<string, Handler>) {
  const calls: { url: string; method: string; body: unknown }[] = []
  const fn = vi.fn(async (input: RequestInfo | URL, init: RequestInit = {}) => {
    const url = String(input)
    const method = init.method ?? 'GET'
    let body: unknown = init.body
    if (typeof body === 'string') body = JSON.parse(body)
    calls.push({ url, method, body })
    const key = Object.keys(routes).find((k) => {
      const [m, p] = k.includes(' ') ? k.split(' ') : ['GET', k]
      return m === method && url.includes(p)
    })
    if (!key) return new Response(JSON.stringify({ error: { code: 'RESOURCE_NOT_FOUND', message: `no mock for ${method} ${url}` } }), { status: 404 })
    const out = await routes[key](url, init)
    return out instanceof Response ? out : new Response(JSON.stringify(out), { status: 200, headers: { 'Content-Type': 'application/json' } })
  })
  vi.stubGlobal('fetch', fn)
  return calls
}

export function errorResponse(status: number, code: string, message: string, headers: Record<string, string> = {}) {
  return new Response(
    JSON.stringify({ error: { code, message, field: null, timestamp: '2026-12-29T22:00:00+09:00', request_id: 'abcd1234' } }),
    { status, headers: { 'Content-Type': 'application/json', ...headers } },
  )
}
