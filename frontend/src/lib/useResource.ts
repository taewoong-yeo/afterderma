import { useCallback, useEffect, useState } from 'react'
import { useAuth } from '../auth/context'
import { ApiError } from './api'

/** 토큰으로 서버에서 값을 읽어 오는 작은 훅. 토큰이 바뀌거나 reload() 하면 다시 읽는다. */
export function useResource<T>(load: (token: string) => Promise<T>, key: string) {
  const { accessToken } = useAuth()
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState<ApiError | null>(null)
  const [tick, setTick] = useState(0)
  const [loadedKey, setLoadedKey] = useState<string | null>(null)

  useEffect(() => {
    if (!accessToken) return
    let cancelled = false
    load(accessToken)
      .then((value) => {
        if (cancelled) return
        setData(value)
        setError(null)
        setLoadedKey(key)
      })
      .catch((e: unknown) => {
        if (cancelled) return
        setError(e instanceof ApiError ? e : new ApiError(0, 'UNKNOWN', '불러오지 못했어요.'))
        setLoadedKey(key)
      })
    return () => {
      cancelled = true
    }
    // load 는 매 렌더 새 함수라 key 로 다시 읽을 시점을 정한다
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [accessToken, key, tick])

  const reload = useCallback(() => setTick((n) => n + 1), [])
  return { data: loadedKey === key ? data : null, error: loadedKey === key ? error : null, loading: loadedKey !== key, reload, setData }
}
