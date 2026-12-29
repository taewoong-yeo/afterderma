import { Icon } from '@iconify/react'
import { api, type DiaryDetail } from '../lib/api'
import { dayLabel, shortDate, todayKst, won } from '../lib/format'
import { navigate } from '../lib/router'
import { useResource } from '../lib/useResource'
import { arrowLeft, camera, check, info } from '../icons/doodle'
import { BeforeAfterSlider, type Shot } from './BeforeAfterSlider'
import { SettleForm, SettlementCard } from './Settle'

export function DiaryDetailPage({ id }: { id: string }) {
  const { data, error, loading, setData } = useResource((t) => api.diary(t, id), id)

  return (
    <main className="page">
      <section className="sheet-page">
        <button type="button" className="text-btn back-link" onClick={() => navigate('/diary')}>
          <Icon icon={arrowLeft} width={18} aria-hidden="true" /> 목록
        </button>
        {loading && <p className="muted hand">불러오는 중…</p>}
        {error && <p className="msg error" role="alert">{error.message}</p>}
        {data && <Detail d={data} onChange={setData} />}
      </section>
    </main>
  )
}

function Detail({ d, onChange }: { d: DiaryDetail; onChange: (d: DiaryDetail) => void }) {
  const shots: Shot[] = d.checkpoints
    .filter((c) => c.latest_checkup?.images.current_url)
    .map((c) => ({ dayOffset: c.day_offset, label: c.label, url: c.latest_checkup!.images.current_url! }))
  const today = todayKst()
  const settled = d.status === 'SETTLED'

  return (
    <>
      <p className="date">{shortDate(d.performed_at)} 시술 · {settled ? '정산완료' : `${dayLabel(d.day_offset)}일째`}</p>
      <h1 className="page-title">{d.title}</h1>
      <p className="muted">{d.clinic_name}{d.total_paid_cost != null && ` · 결제 ${won(d.total_paid_cost)}`}</p>

      <ul className="proc-tags" aria-label="시술 항목">
        {d.procedures.map((p, i) => (
          <li key={i}>
            {p.name}
            {p.shot_or_volume && ` ${p.shot_or_volume}`}
            {p.catalog_name && p.catalog_name !== p.name && <span className="muted small"> ({p.catalog_name})</span>}
          </li>
        ))}
      </ul>

      <h2 className="section-title">전/후 비교</h2>
      <BeforeAfterSlider shots={shots} />

      <h2 className="section-title">촬영 체크포인트</h2>
      <ol className="timeline">
        {d.checkpoints.map((c) => {
          const v = c.latest_checkup?.vision_verdict
          const due = c.due_date <= today
          return (
            <li key={c.checkpoint_id} className={c.completed ? 'done' : due ? 'due' : ''}>
              <span className="tl-mark" aria-hidden="true">{c.completed ? <Icon icon={check} width={16} /> : dayLabel(c.day_offset)}</span>
              <div className="tl-body">
                <div className="tl-head">
                  <strong>{c.label}</strong>
                  <span className="muted small">{shortDate(c.due_date)}</span>
                </div>
                {c.latest_checkup?.images.current_url && (
                  <img className="tl-photo" src={c.latest_checkup.images.current_url} alt={`${dayLabel(c.day_offset)} 사진`} referrerPolicy="no-referrer" />
                )}
                {v && (
                  <p className="hand verdict">
                    {v.embossing_status}
                    {v.redness_relief_percent != null && ` · 붉은기 완화 기록 ${v.redness_relief_percent}%`}
                    {v.match_rate_percent != null && ` · 구도 일치 ${v.match_rate_percent}%`}
                  </p>
                )}
                {v?.care_precaution && <p className="muted small">{v.care_precaution}</p>}
                {!settled && (
                  <button type="button" className="pill" onClick={() => navigate(`/diary/${d.diary_id}/checkup/${c.day_offset}`)}>
                    <Icon icon={camera} width={16} aria-hidden="true" /> {c.completed ? '다시 찍기' : '촬영하기'}
                  </button>
                )}
              </div>
            </li>
          )
        })}
      </ol>
      <p className="muted small disclaimer">
        <Icon icon={info} width={14} aria-hidden="true" /> 사진 판독은 기록을 돕는 참고 정보(현재 모의 판독)이며 의학적 진단이 아니에요.
        이상 증상이 있으면 시술 병원에 문의하세요.
      </p>

      {d.settlement ? (
        <SettlementCard s={d.settlement} />
      ) : (
        <SettleForm
          diaryId={d.diary_id}
          dayOffset={d.day_offset}
          onSettled={(s) => onChange({ ...d, status: 'SETTLED', settlement: s })}
        />
      )}
    </>
  )
}
