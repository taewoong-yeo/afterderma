export const won = (n: number | null | undefined) => (n == null ? '-' : `${n.toLocaleString('ko-KR')}원`)

/** 2026-12-29 -> 12월 29일 (화) */
export function shortDate(iso: string): string {
  const [y, m, d] = iso.slice(0, 10).split('-').map(Number)
  const day = new Date(y, m - 1, d)
  return new Intl.DateTimeFormat('ko-KR', { month: 'long', day: 'numeric', weekday: 'short' }).format(day)
}

export const dayLabel = (offset: number) => (offset === 0 ? 'D-0' : `D+${offset}`)

/** 한국 시간 기준 오늘 (YYYY-MM-DD) */
export function todayKst(): string {
  const now = new Date(Date.now() + 9 * 3600_000)
  return now.toISOString().slice(0, 10)
}
