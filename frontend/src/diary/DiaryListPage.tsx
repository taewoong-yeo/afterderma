import { useState } from 'react'
import { Icon } from '@iconify/react'
import { api, type DiaryListItem, type DiaryStatus } from '../lib/api'
import { dayLabel, shortDate } from '../lib/format'
import { navigate } from '../lib/router'
import { useResource } from '../lib/useResource'
import { camera, chevronRight, plus } from '../icons/doodle'

type Filter = 'ALL' | DiaryStatus
const FILTERS: { key: Filter; label: string }[] = [
  { key: 'ALL', label: '전체' },
  { key: 'IN_RECOVERY', label: '회복중' },
  { key: 'SETTLED', label: '정산완료' },
]

export function DiaryListPage() {
  const [filter, setFilter] = useState<Filter>('ALL')
  const { data, error, loading } = useResource((t) => api.diaries(t, filter), filter)

  return (
    <main className="page">
      <section className="sheet-page">
        <div className="page-head">
          <h1 className="page-title">예후 다이어리</h1>
          <button type="button" className="pill strong" onClick={() => navigate('/diary/new')}>
            <Icon icon={plus} width={18} aria-hidden="true" /> 새 다이어리
          </button>
        </div>

        <div className="chips" role="tablist" aria-label="다이어리 상태">
          {FILTERS.map((f) => (
            <button
              key={f.key}
              type="button"
              role="tab"
              aria-selected={filter === f.key}
              className="chip"
              onClick={() => setFilter(f.key)}
            >
              {f.label} <span className="count">{data?.counts[f.key] ?? '·'}</span>
            </button>
          ))}
        </div>

        {error && <p className="msg error" role="alert">{error.message}</p>}
        {loading && <p className="muted hand">불러오는 중…</p>}
        {data && data.items.length === 0 && (
          <div className="empty">
            <p className="hand">
              {filter === 'ALL' ? '아직 다이어리가 없어요. 시술 날 D-0 사진부터 남겨 보세요.' : '이 상태의 다이어리가 없어요.'}
            </p>
          </div>
        )}
        <ul className="diary-list">
          {data?.items.map((d) => <DiaryCard key={d.diary_id} item={d} />)}
        </ul>
      </section>
    </main>
  )
}

function DiaryCard({ item }: { item: DiaryListItem }) {
  const thumb = item.thumbnails.latest_url ?? item.thumbnails.d0_url
  return (
    <li>
      <a
        href={`/diary/${item.diary_id}`}
        className="diary-card"
        onClick={(e) => {
          e.preventDefault()
          navigate(`/diary/${item.diary_id}`)
        }}
      >
        <span className="thumb" aria-hidden="true">
          {thumb ? <img src={thumb} alt="" referrerPolicy="no-referrer" /> : <Icon icon={camera} width={28} />}
        </span>
        <span className="card-body">
          <span className="card-top">
            <span className={`stamp ${item.status === 'SETTLED' ? 'done' : ''}`}>
              {item.status === 'SETTLED' ? '정산완료' : `회복중 · ${dayLabel(item.day_offset)}`}
            </span>
            <span className="muted small">{shortDate(item.performed_at)}</span>
          </span>
          <strong className="card-title">{item.title}</strong>
          <span className="muted small">{item.clinic_name}</span>
          {item.value_summary && <span className="hand value">{item.value_summary}</span>}
          {item.status === 'IN_RECOVERY' && item.latest_redness_relief_percent != null && (
            <span className="hand value">붉은기 완화 기록 {item.latest_redness_relief_percent}%</span>
          )}
        </span>
        <Icon icon={chevronRight} width={20} aria-hidden="true" className="chev" />
      </a>
    </li>
  )
}
