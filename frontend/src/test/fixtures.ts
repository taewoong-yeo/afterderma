import type { DiaryDetail, DiaryList } from '../lib/api'

export const DIARY_ID = '1b4e28ba-2fa1-11d2-883f-0016d3cca427'
export const photo = (name: string) => `data:image/svg+xml,${encodeURIComponent(`<svg xmlns="http://www.w3.org/2000/svg" width="40" height="50"><text y="20">${name}</text></svg>`)}`

export const diaryList: DiaryList = {
  counts: { ALL: 2, IN_RECOVERY: 1, SETTLED: 1 },
  next_cursor: null,
  items: [
    {
      diary_id: DIARY_ID, title: '울쎄라 300샷 + 쥬베룩 볼륨', clinic_name: '강남 A의원', performed_at: '2026-12-25',
      status: 'IN_RECOVERY', day_offset: 4, thumbnails: { d0_url: photo('d0'), latest_url: photo('d4') },
      latest_redness_relief_percent: 72, value_summary: null,
    },
    {
      diary_id: '2b4e28ba-2fa1-11d2-883f-0016d3cca427', title: '써마지 FLX 600샷', clinic_name: '청담 B클리닉',
      performed_at: '2026-10-02', status: 'SETTLED', day_offset: 88, thumbnails: { d0_url: null, latest_url: null },
      latest_redness_relief_percent: null, value_summary: '월 22만원',
    },
  ],
}

const checkup = (day: 0 | 1 | 4 | 28, relief: number | null) => ({
  checkup_id: `c${day}`, checkpoint_id: `cp${day}`, day_offset: day, captured_at: '2026-12-25T10:00:00+09:00',
  photo_purged: false,
  images: { d0_base_url: photo('d0'), current_url: photo(`d${day}`), ghost_contour_svg_url: null },
  vision_verdict: {
    confidence: 'HIGH' as const, match_rate_percent: day ? 90 : null, redness_relief_percent: relief,
    embossing_status: day ? '양 볼 주사 자국이 대부분 옅어졌어요.' : '시술 전 기준 사진으로 저장했어요.',
    care_precaution: '병원 안내에 따라 세안·메이크업을 하세요.', model_version: 'mock-v0',
  },
})

export const diaryDetail: DiaryDetail = {
  diary_id: DIARY_ID, title: '울쎄라 300샷 + 쥬베룩 볼륨', clinic_name: '강남 A의원', performed_at: '2026-12-25',
  status: 'IN_RECOVERY', day_offset: 4, total_paid_cost: 1_200_000, source_report_id: null,
  procedures: [
    { name: '울쎄라 300샷', catalog_name: '울쎄라', principle_code: 'HIFU', shot_or_volume: '300샷', price: 900000 },
    { name: '쥬베룩 볼륨', catalog_name: '쥬베룩', principle_code: 'PDLLA_BOOSTER', shot_or_volume: '2바이알', price: 300000 },
  ],
  checkpoints: [
    { checkpoint_id: 'cp0', day_offset: 0, due_date: '2026-12-25', label: 'D-0 시술 전 기준 촬영', completed: true, latest_checkup: checkup(0, null) },
    { checkpoint_id: 'cp1', day_offset: 1, due_date: '2026-12-26', label: 'D+1 붓기·붉은기 확인 촬영', completed: true, latest_checkup: checkup(1, 35) },
    { checkpoint_id: 'cp4', day_offset: 4, due_date: '2026-12-29', label: 'D+4 엠보싱 소실 확인 촬영일', completed: true, latest_checkup: checkup(4, 72) },
    { checkpoint_id: 'cp28', day_offset: 28, due_date: '2027-01-22', label: 'D+28 최종 경과 촬영 · 정산', completed: false, latest_checkup: null },
  ],
  settlement: null,
}

export const settlement = {
  diary_id: DIARY_ID, settled_at: '2027-01-22T10:00:00+09:00', monthly_cost: 200000, cost_per_shot: 3000,
  efficiency_summary: '지난 슈링크 대비 월 비용 25% 낮음', memory_synced: true,
  history_id: '3b4e28ba-2fa1-11d2-883f-0016d3cca427', personal_recovery_factor: 1.15,
}

export const REPORT_ID = '6fa459ea-ee8a-3ca4-894e-db77e160355e'
export const SESSION_ID = '5fa459ea-ee8a-3ca4-894e-db77e160355e'
export const quoteReport = {
  report_id: REPORT_ID,
  session_id: SESSION_ID,
  created_at: '2026-12-29T22:00:00+09:00',
  clinic_env: { clinic_name: '강남 A의원', tags: [], price_verdict_label: '시세 비교 미제공' },
  layer_distribution: {
    has_redundant_overlap: false,
    epidermis: [],
    dermis: [{ name: '쥬베룩 2바이알', depth_mm: 2, principle: 'PDLLA 콜라겐 부스터' }],
    smas: [{ name: '울쎄라 300샷', depth_mm: 4.5, principle: '고강도 집속 초음파(HIFU)' }],
  },
  price_analysis: { quoted_price: 1_800_000, regional_avg_sum: null, diff_rate_percent: null, verdict: 'UNKNOWN' as const },
  memory_warnings: [{ target_item: '울쎄라 300샷', matched_history_id: 'h1', matched_past_item: '슈링크 (2026-10)', shared_principle: '고강도 집속 초음파(HIFU)', past_tags: ['#볼패임느낌'] }],
  schedule_and_cooltime: {
    downtime_conflicts: [{ schedule_id: 's1', schedule_title: '친구 결혼식', schedule_date: '2027-01-02', causing_item: '울쎄라 300샷', expected_downtime: '평균 0~3일 (붓기·뻐근함)', risk_level: 'HIGH_RISK' as const }],
    cooltime_violations: [{ target_item: '울쎄라 300샷', elapsed_days: 63, recommended_min_days: 180, available_from: '2027-04-27' }],
  },
  disclaimer: '본 정보는 의학적 진단이나 처방이 아니며, 시술 결정은 반드시 의료진과 상담하세요.',
}

/** SSE 응답 본문을 몇 조각으로 나눠 흘려보낸다 (조각이 이벤트 중간에서 끊겨도 되는지 확인). */
export function sseResponse(events: [string, unknown][], chunkSize = 37): Response {
  const text = events.map(([e, d]) => `event: ${e}\ndata: ${JSON.stringify(d)}\n\n`).join('') + ': keep-alive\n\n'
  const bytes = new TextEncoder().encode(text)
  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      for (let i = 0; i < bytes.length; i += chunkSize) controller.enqueue(bytes.slice(i, i + chunkSize))
      controller.close()
    },
  })
  return new Response(stream, { status: 200, headers: { 'Content-Type': 'text/event-stream' } })
}
