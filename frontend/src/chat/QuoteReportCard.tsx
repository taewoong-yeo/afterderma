import { Icon } from '@iconify/react'
import type { LayerItem, QuoteReport } from '../lib/api'
import { won } from '../lib/format'
import { calendar, info, layers, notebook, warning } from '../icons/doodle'

const LAYERS: { key: 'epidermis' | 'dermis' | 'smas'; label: string; hint: string }[] = [
  { key: 'epidermis', label: '표피', hint: '0~0.5mm' },
  { key: 'dermis', label: '진피', hint: '0.5~3mm' },
  { key: 'smas', label: 'SMAS(근막)', hint: '4.5mm 안팎' },
]

const RISK_LABEL = { SAFE: '여유', CAUTION: '주의', HIGH_RISK: '겹침 위험' } as const

/**
 * 견적 검증 리포트 카드. 가격은 "견적가" 만 보여 준다 (MVP: 지역 평균 시세 비교 없음).
 * 맨 아래 면책 문구는 항상 보인다 (의료법 가드레일).
 */
export function QuoteReportCard({
  report,
  onStartDiary,
  starting = false,
}: {
  report: QuoteReport
  onStartDiary?: (reportId: string) => void
  starting?: boolean
}) {
  const { clinic_env: clinic, layer_distribution: dist, price_analysis: price } = report
  const { downtime_conflicts: conflicts, cooltime_violations: cooltimes } = report.schedule_and_cooltime

  return (
    <article className="report" aria-label="견적 검증 리포트">
      <header className="report-head">
        <span className="stamp">견적 검증</span>
        <h3 className="report-title">{clinic.clinic_name ?? '병원 미입력'}</h3>
        <p className="report-price">
          견적가 <strong>{price.quoted_price == null ? '미입력' : won(price.quoted_price)}</strong>
        </p>
        {clinic.tags.length > 0 && (
          <ul className="proc-tags">{clinic.tags.map((t) => <li key={t}>{t}</li>)}</ul>
        )}
      </header>

      <section aria-label="피부 층별 시술 분포">
        <h4 className="report-sub"><Icon icon={layers} width={18} aria-hidden="true" /> 층별 분포</h4>
        <ol className="layers">
          {LAYERS.map((l) => (
            <li key={l.key} className={dist[l.key].length ? 'has' : ''}>
              <span className="layer-name">{l.label}<span className="muted small"> {l.hint}</span></span>
              <span className="layer-items">
                {dist[l.key].length === 0 ? <span className="muted small">-</span> : dist[l.key].map((i: LayerItem) => (
                  <span key={i.name} className="layer-chip" title={i.principle}>
                    {i.name} <span className="muted small">{i.depth_mm}mm · {i.principle}</span>
                  </span>
                ))}
              </span>
            </li>
          ))}
        </ol>
        {dist.has_redundant_overlap && (
          <p className="report-flag"><Icon icon={warning} width={16} aria-hidden="true" /> 같은 원리의 시술이 겹쳐 있어요. 상담 때 구성을 확인해 보세요.</p>
        )}
      </section>

      {report.memory_warnings.length > 0 && (
        <section aria-label="장기 기억 경고">
          <h4 className="report-sub"><Icon icon={notebook} width={18} aria-hidden="true" /> 지난 시술 기억</h4>
          <ul className="report-list">
            {report.memory_warnings.map((w) => (
              <li key={w.target_item + w.matched_history_id}>
                <strong>{w.target_item}</strong> ↔ {w.matched_past_item} · {w.shared_principle}
                {w.past_tags.length > 0 && <span className="hand"> {w.past_tags.join(' ')}</span>}
              </li>
            ))}
          </ul>
        </section>
      )}

      {(conflicts.length > 0 || cooltimes.length > 0) && (
        <section aria-label="일정과 시술 간격">
          <h4 className="report-sub"><Icon icon={calendar} width={18} aria-hidden="true" /> 다운타임 · 쿨타임</h4>
          <ul className="report-list">
            {conflicts.map((c) => (
              <li key={c.schedule_id}>
                <span className={`risk ${c.risk_level}`}>{RISK_LABEL[c.risk_level]}</span>{' '}
                {c.schedule_date} {c.schedule_title} - {c.causing_item} {c.expected_downtime}
              </li>
            ))}
            {cooltimes.map((v) => (
              <li key={v.target_item}>
                <span className="risk CAUTION">간격</span>{' '}
                {v.target_item}: 지난 시술 후 {v.elapsed_days}일 (권장 {v.recommended_min_days}일, {v.available_from}부터)
              </li>
            ))}
          </ul>
        </section>
      )}

      <p className="report-disclaimer"><Icon icon={info} width={14} aria-hidden="true" /> {report.disclaimer}</p>

      {onStartDiary && (
        <button type="button" className="primary wide" onClick={() => onStartDiary(report.report_id)} disabled={starting}>
          이 견적으로 예후 다이어리 시작하기
        </button>
      )}
    </article>
  )
}
