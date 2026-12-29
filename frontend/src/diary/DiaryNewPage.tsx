import { useState, type FormEvent } from 'react'
import { Icon } from '@iconify/react'
import { useAuth } from '../auth/context'
import { api, ApiError, type ProcedureInput } from '../lib/api'
import { todayKst } from '../lib/format'
import { navigate } from '../lib/router'
import { arrowLeft, plus, trash } from '../icons/doodle'

type Row = { name: string; shot_or_volume: string; shot_count: string; price: string }
const emptyRow = (): Row => ({ name: '', shot_or_volume: '', shot_count: '', price: '' })
const toInt = (v: string) => {
  const n = Number(v.replace(/[^\d]/g, ''))
  return v.trim() && Number.isFinite(n) ? n : undefined
}

export function DiaryNewPage() {
  const { accessToken } = useAuth()
  const [clinic, setClinic] = useState('')
  const [title, setTitle] = useState('')
  const [performedAt, setPerformedAt] = useState(todayKst())
  const [paid, setPaid] = useState('')
  const [rows, setRows] = useState<Row[]>([emptyRow()])
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const update = (i: number, patch: Partial<Row>) =>
    setRows((prev) => prev.map((r, j) => (j === i ? { ...r, ...patch } : r)))

  async function submit(e: FormEvent) {
    e.preventDefault()
    const procedures: ProcedureInput[] = rows
      .filter((r) => r.name.trim())
      .map((r) => ({
        name: r.name.trim(),
        ...(r.shot_or_volume.trim() && { shot_or_volume: r.shot_or_volume.trim() }),
        ...(toInt(r.shot_count) && { shot_count: toInt(r.shot_count) }),
        ...(toInt(r.price) !== undefined && { price: toInt(r.price) }),
      }))
    if (!clinic.trim()) return setError('병원 이름을 적어 주세요.')
    if (procedures.length === 0) return setError('받은 시술을 하나 이상 적어 주세요.')
    if (!accessToken) return
    setBusy(true)
    setError(null)
    try {
      const res = await api.createDiary(accessToken, {
        clinic_name: clinic.trim(),
        ...(title.trim() && { title: title.trim() }),
        performed_at: performedAt,
        ...(toInt(paid) !== undefined && { total_paid_cost: toInt(paid) }),
        procedures,
      })
      navigate(`/diary/${res.diary_id}`, { replace: true })
    } catch (err) {
      setError(err instanceof ApiError ? err.message : '저장하지 못했어요.')
      setBusy(false)
    }
  }

  return (
    <main className="page">
      <section className="sheet-page">
        <button type="button" className="text-btn back-link" onClick={() => navigate('/diary')}>
          <Icon icon={arrowLeft} width={18} aria-hidden="true" /> 목록
        </button>
        <h1 className="page-title">새 예후 다이어리</h1>
        <p className="muted">시술 날을 기준으로 D-0, D+1, D+4, D+28 촬영일이 자동으로 잡혀요.</p>

        <form className="form" onSubmit={submit} noValidate>
          <label className="row-field">
            <span>병원 이름</span>
            <input value={clinic} onChange={(e) => setClinic(e.target.value)} maxLength={60} placeholder="예: 강남 A의원" />
          </label>
          <label className="row-field">
            <span>시술일</span>
            <input type="date" value={performedAt} onChange={(e) => setPerformedAt(e.target.value)} />
          </label>
          <label className="row-field">
            <span>제목 (선택)</span>
            <input value={title} onChange={(e) => setTitle(e.target.value)} maxLength={80} placeholder="비우면 시술명으로 만들어요" />
          </label>
          <label className="row-field">
            <span>실제 결제액 (선택)</span>
            <input inputMode="numeric" value={paid} onChange={(e) => setPaid(e.target.value)} placeholder="원 단위, 예: 1200000" />
          </label>

          <fieldset className="procs">
            <legend>받은 시술</legend>
            {rows.map((r, i) => (
              <div className="proc-row" key={i}>
                <input aria-label={`시술 ${i + 1} 이름`} placeholder="시술명 (예: 울쎄라)" value={r.name} maxLength={50}
                  onChange={(e) => update(i, { name: e.target.value })} />
                <input aria-label={`시술 ${i + 1} 용량`} placeholder="용량 (300샷)" value={r.shot_or_volume} maxLength={30}
                  onChange={(e) => update(i, { shot_or_volume: e.target.value })} />
                <input aria-label={`시술 ${i + 1} 샷 수`} placeholder="샷 수" inputMode="numeric" value={r.shot_count}
                  onChange={(e) => update(i, { shot_count: e.target.value })} />
                <input aria-label={`시술 ${i + 1} 가격`} placeholder="가격(원)" inputMode="numeric" value={r.price}
                  onChange={(e) => update(i, { price: e.target.value })} />
                {rows.length > 1 && (
                  <button type="button" className="icon-inline" aria-label={`시술 ${i + 1} 지우기`}
                    onClick={() => setRows((prev) => prev.filter((_, j) => j !== i))}>
                    <Icon icon={trash} width={18} />
                  </button>
                )}
              </div>
            ))}
            {rows.length < 10 && (
              <button type="button" className="text-btn" onClick={() => setRows((prev) => [...prev, emptyRow()])}>
                <Icon icon={plus} width={16} aria-hidden="true" /> 시술 추가
              </button>
            )}
          </fieldset>

          {error && <p className="msg error" role="alert">{error}</p>}
          <button type="submit" className="primary" disabled={busy}>{busy ? '만드는 중…' : '다이어리 만들기'}</button>
        </form>
      </section>
    </main>
  )
}
