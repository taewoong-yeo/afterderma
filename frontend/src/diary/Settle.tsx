import { useState, type FormEvent } from 'react'
import { Icon } from '@iconify/react'
import { useAuth } from '../auth/context'
import { api, ApiError, type Settlement } from '../lib/api'
import { won } from '../lib/format'
import { plus, receipt, x } from '../icons/doodle'

const SUGGESTED_TAGS = ['#볼패임없음', '#속건조개선', '#탄력개선', '#붓기오래감', '#통증심했음', '#효과미미']
const TAG_RE = /^#.{1,20}$/

/** D+28 정산 입력. 계산(월 비용, 샷당 단가)은 서버가 산수로 한다. */
export function SettleForm({
  diaryId,
  dayOffset,
  onSettled,
}: {
  diaryId: string
  dayOffset: number
  onSettled: (s: Settlement) => void
}) {
  const { accessToken } = useAuth()
  const [score, setScore] = useState(0)
  const [months, setMonths] = useState('6')
  const [downtime, setDowntime] = useState('')
  const [tags, setTags] = useState<string[]>([])
  const [draftTag, setDraftTag] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const toggle = (t: string) => setTags((prev) => (prev.includes(t) ? prev.filter((x) => x !== t) : [...prev, t].slice(0, 10)))

  function addTag() {
    const raw = draftTag.trim().replace(/\s+/g, '')
    if (!raw) return
    const tag = raw.startsWith('#') ? raw : `#${raw}`
    if (!TAG_RE.test(tag)) return setError('태그는 # 포함 21자 이내로 적어 주세요.')
    if (!tags.includes(tag)) toggle(tag)
    setDraftTag('')
    setError(null)
  }

  async function submit(e: FormEvent) {
    e.preventDefault()
    if (score < 1) return setError('만족도를 골라 주세요.')
    const m = Number(months)
    if (!Number.isInteger(m) || m < 1 || m > 24) return setError('기대 유지 기간은 1~24개월로 적어 주세요.')
    const d = downtime.trim() === '' ? undefined : Number(downtime)
    if (d !== undefined && (!Number.isInteger(d) || d < 0 || d > 60)) return setError('다운타임은 0~60일로 적어 주세요.')
    if (!accessToken) return
    setBusy(true)
    setError(null)
    try {
      const res = await api.settle(accessToken, diaryId, {
        satisfaction_score: score,
        expected_duration_months: m,
        ...(d !== undefined && { actual_downtime_days: d }),
        reaction_tags: tags,
      })
      onSettled(res)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : '정산하지 못했어요.')
      setBusy(false)
    }
  }

  return (
    <form className="form settle" onSubmit={submit} noValidate aria-labelledby="settle-title">
      <h2 id="settle-title" className="section-title">
        <Icon icon={receipt} width={22} aria-hidden="true" /> D+28 정산
      </h2>
      {dayOffset < 28 && (
        <p className="muted small">D+28 이 되면 정산하는 것을 권해요. (지금은 {dayOffset}일째)</p>
      )}

      <fieldset className="stars">
        <legend>만족도</legend>
        {[1, 2, 3, 4, 5].map((n) => (
          <label key={n} className={`star ${score >= n ? 'on' : ''}`}>
            <input type="radio" name="score" value={n} checked={score === n} onChange={() => setScore(n)} />
            <span aria-hidden="true">{score >= n ? '★' : '☆'}</span>
            <span className="sr-only">{n}점</span>
          </label>
        ))}
      </fieldset>

      <label className="row-field">
        <span>기대 유지 기간 (개월)</span>
        <input inputMode="numeric" value={months} onChange={(e) => setMonths(e.target.value)} aria-label="기대 유지 기간 (개월)" />
      </label>
      <label className="row-field">
        <span>실제 다운타임 (일, 선택)</span>
        <input inputMode="numeric" value={downtime} onChange={(e) => setDowntime(e.target.value)} aria-label="실제 다운타임 (일)" />
      </label>

      <fieldset className="tags">
        <legend>반응 태그</legend>
        <div className="chips wrap">
          {[...new Set([...SUGGESTED_TAGS, ...tags])].map((t) => (
            <button key={t} type="button" className="chip" aria-pressed={tags.includes(t)} onClick={() => toggle(t)}>
              {t}
              {tags.includes(t) && <Icon icon={x} width={14} aria-hidden="true" />}
            </button>
          ))}
        </div>
        <div className="inline-add">
          <input aria-label="태그 직접 입력" placeholder="#직접입력" value={draftTag} onChange={(e) => setDraftTag(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter') {
                e.preventDefault()
                addTag()
              }
            }} />
          <button type="button" className="pill" onClick={addTag}><Icon icon={plus} width={14} aria-hidden="true" /> 추가</button>
        </div>
      </fieldset>

      {error && <p className="msg error" role="alert">{error}</p>}
      <button type="submit" className="primary" disabled={busy}>{busy ? '계산하는 중…' : '정산하고 장기 기억에 남기기'}</button>
    </form>
  )
}

export function SettlementCard({ s }: { s: Settlement }) {
  return (
    <section className="receipt" aria-label="정산 결과">
      <h2 className="section-title"><Icon icon={receipt} width={22} aria-hidden="true" /> 정산 결과</h2>
      <dl>
        <div><dt>월 비용</dt><dd>{s.monthly_cost == null ? '결제액 미입력' : won(s.monthly_cost)}</dd></div>
        <div><dt>샷당 단가</dt><dd>{s.cost_per_shot == null ? '샷 수 미입력' : won(s.cost_per_shot)}</dd></div>
        <div><dt>개인 회복 계수</dt><dd>{s.personal_recovery_factor.toFixed(2)}</dd></div>
      </dl>
      <p className="hand verdict">{s.efficiency_summary}</p>
      <p className="muted small">
        {s.memory_synced ? '장기 기억(시술 이력)에 저장했어요. 다음 견적 상담 때 참고해요.' : '장기 기억 반영에 실패했어요.'}
      </p>
    </section>
  )
}
