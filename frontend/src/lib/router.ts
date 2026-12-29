// 아주 작은 라우터. 화면이 몇 개뿐이라 라이브러리(react-router) 대신 history API 를 직접 쓴다.
// Vercel 의 rewrite(모든 주소 → index.html) 덕분에 /diary/123 을 새로고침해도 이 앱이 뜬다.
import { useSyncExternalStore } from 'react'

const EVENT = 'app:navigate'

export function navigate(to: string, { replace = false } = {}) {
  if (to === window.location.pathname + window.location.search) return
  if (replace) window.history.replaceState(null, '', to)
  else window.history.pushState(null, '', to)
  window.dispatchEvent(new Event(EVENT))
  window.scrollTo?.(0, 0)
}

function subscribe(cb: () => void) {
  window.addEventListener('popstate', cb)
  window.addEventListener(EVENT, cb)
  return () => {
    window.removeEventListener('popstate', cb)
    window.removeEventListener(EVENT, cb)
  }
}

const snapshot = () => window.location.pathname + window.location.search

export function useLocation(): { path: string; query: URLSearchParams } {
  const href = useSyncExternalStore(subscribe, snapshot, snapshot)
  const [path, search = ''] = href.split('?')
  return { path: path.replace(/\/+$/, '') || '/', query: new URLSearchParams(search) }
}

export type Route =
  | { name: 'chat' }
  | { name: 'diaries' }
  | { name: 'diary-new' }
  | { name: 'diary'; id: string }
  | { name: 'checkup'; id: string; day: number }
  | { name: 'not-found' }

export function matchRoute(path: string): Route {
  if (path === '/') return { name: 'chat' }
  if (path === '/diary') return { name: 'diaries' }
  if (path === '/diary/new') return { name: 'diary-new' }
  let m = path.match(/^\/diary\/([0-9a-f-]{36})$/i)
  if (m) return { name: 'diary', id: m[1] }
  m = path.match(/^\/diary\/([0-9a-f-]{36})\/checkup\/(0|1|4|28)$/i)
  if (m) return { name: 'checkup', id: m[1], day: Number(m[2]) }
  return { name: 'not-found' }
}
