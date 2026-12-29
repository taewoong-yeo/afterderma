// 백엔드(FastAPI) 호출 모음. 모든 경로는 /api/v1 아래에 있다 (docs/api/openapi.yaml).
// 배포(Vercel)에서는 VITE_API_URL 을 반드시 넣어야 한다.
// 로컬 개발(npm run dev)에서만 값이 없을 때 http://localhost:8000 을 쓴다.
export const API_URL = (
  import.meta.env.VITE_API_URL || (import.meta.env.DEV ? 'http://localhost:8000' : '')
).replace(/\/+$/, '')

const BASE = `${API_URL}/api/v1`

/** 서버 공통 오류 형식({ error: { code, message, ... } })을 그대로 들고 다니는 오류. */
export class ApiError extends Error {
  status: number
  code: string
  field: string | null
  requestId: string | null
  retryAfter: number | null

  constructor(status: number, code: string, message: string, field: string | null = null,
    requestId: string | null = null, retryAfter: number | null = null) {
    super(message)
    this.status = status
    this.code = code
    this.field = field
    this.requestId = requestId
    this.retryAfter = retryAfter
  }
}

type Init = { method?: string; json?: unknown; form?: FormData; signal?: AbortSignal }

export async function request(token: string, path: string, init: Init = {}): Promise<Response> {
  if (!API_URL) throw new ApiError(0, 'NOT_CONFIGURED', 'VITE_API_URL 이 설정되지 않았어요.')
  const headers: Record<string, string> = { Authorization: `Bearer ${token}` }
  let body: BodyInit | undefined
  if (init.json !== undefined) {
    headers['Content-Type'] = 'application/json'
    body = JSON.stringify(init.json)
  } else if (init.form) {
    body = init.form // Content-Type(boundary 포함)은 브라우저가 붙인다
  }
  let res: Response
  try {
    res = await fetch(`${BASE}${path}`, { method: init.method ?? (body ? 'POST' : 'GET'), headers, body, signal: init.signal })
  } catch (e) {
    if ((e as Error).name === 'AbortError') throw e
    throw new ApiError(0, 'NETWORK', '서버에 연결할 수 없어요. 인터넷 연결을 확인해 주세요.')
  }
  if (!res.ok) throw await toApiError(res)
  return res
}

async function toApiError(res: Response): Promise<ApiError> {
  let code = 'INTERNAL_ERROR'
  let message = '문제가 생겼어요. 잠시 후 다시 시도해 주세요.'
  let field: string | null = null
  let requestId = res.headers.get('X-Request-ID')
  try {
    const body = (await res.json()) as { error?: { code?: string; message?: string; field?: string | null; request_id?: string } }
    if (body.error) {
      code = body.error.code ?? code
      message = body.error.message ?? message
      field = body.error.field ?? null
      requestId = body.error.request_id ?? requestId
    }
  } catch {
    if (res.status === 413) {
      code = 'PAYLOAD_TOO_LARGE'
      message = '파일이 너무 커요. 더 작은 사진으로 다시 시도해 주세요.'
    }
  }
  const retry = Number(res.headers.get('Retry-After'))
  return new ApiError(res.status, code, message, field, requestId, Number.isFinite(retry) && retry > 0 ? retry : null)
}

async function getJson<T>(token: string, path: string, init?: Init): Promise<T> {
  const res = await request(token, path, init)
  return (await res.json()) as T
}

// ------------------------------------------------------------------ 타입 (openapi.yaml 과 같은 모양)

export type Me = {
  user_id: string
  user_type: 'GUEST' | 'MEMBER'
  nickname: string | null
  profile_image_url: string | null
  is_onboarded: boolean
  unread_notification_count: number
  active_diary_banner: {
    diary_id: string
    clinic_name: string
    title: string
    day_offset: number
    today_checkpoint_due: boolean
    checkpoint_label: string | null
  } | null
  recent_quote_summary: { report_id: string; clinic_name: string | null; summary: string } | null
}

export type ConsentType = 'TERMS' | 'PRIVACY' | 'SENSITIVE_HEALTH' | 'FACE_PHOTO' | 'AICC_CONTACT' | 'MARKETING'
export type Consent = { consent_type: ConsentType; policy_version: string; granted: boolean; recorded_at: string }

export type DayOffset = 0 | 1 | 4 | 28
export type DiaryStatus = 'IN_RECOVERY' | 'SETTLED'

export type DiaryListItem = {
  diary_id: string
  title: string
  clinic_name: string
  performed_at: string
  status: DiaryStatus
  day_offset: number
  thumbnails: { d0_url: string | null; latest_url: string | null }
  latest_redness_relief_percent: number | null
  value_summary: string | null
}
export type DiaryList = {
  counts: { ALL: number; IN_RECOVERY: number; SETTLED: number }
  items: DiaryListItem[]
  next_cursor: string | null
}

export type CheckpointSummary = {
  checkpoint_id: string
  day_offset: DayOffset
  due_date: string
  label: string
  completed: boolean
}

export type VisionVerdict = {
  confidence: 'HIGH' | 'MEDIUM' | 'LOW'
  match_rate_percent: number | null
  redness_relief_percent: number | null
  embossing_status: string | null
  care_precaution: string | null
  model_version: string
}

export type Checkup = {
  checkup_id: string
  checkpoint_id: string
  day_offset: DayOffset
  captured_at: string
  photo_purged: boolean
  images: { d0_base_url: string | null; current_url: string | null; ghost_contour_svg_url: string | null }
  vision_verdict: VisionVerdict | null
}

export type Settlement = {
  diary_id: string
  settled_at: string
  monthly_cost: number | null
  cost_per_shot: number | null
  efficiency_summary: string
  memory_synced: boolean
  history_id: string
  personal_recovery_factor: number
}

export type DiaryDetail = {
  diary_id: string
  title: string
  clinic_name: string
  performed_at: string
  status: DiaryStatus
  day_offset: number
  total_paid_cost: number | null
  source_report_id: string | null
  procedures: { name: string; catalog_name: string | null; principle_code: string | null; shot_or_volume: string | null; price: number | null }[]
  checkpoints: (CheckpointSummary & { latest_checkup: Checkup | null })[]
  settlement: Settlement | null
}

export type ProcedureInput = { name: string; shot_or_volume?: string; shot_count?: number; price?: number }
export type DiaryCreate =
  | { draft_report_id: string; performed_at: string; total_paid_cost?: number }
  | { clinic_name: string; title?: string; performed_at: string; total_paid_cost?: number; procedures: ProcedureInput[] }

export type AlignmentMeta = { ghost_guide_on: boolean; landmark_match_score: number; yaw_diff_deg: number }
export type SettleInput = {
  satisfaction_score: number
  expected_duration_months: number
  actual_downtime_days?: number
  reaction_tags: string[]
}

// ------------------------------------------------------------------ 채팅 (견적 검증)

export type LayerItem = { name: string; depth_mm: number; principle: string }
export type QuoteReport = {
  report_id: string
  session_id: string | null
  created_at: string
  clinic_env: { clinic_name: string | null; tags: string[]; price_verdict_label: string }
  layer_distribution: { has_redundant_overlap: boolean; epidermis: LayerItem[]; dermis: LayerItem[]; smas: LayerItem[] }
  price_analysis: {
    quoted_price: number | null
    regional_avg_sum: number | null
    diff_rate_percent: number | null
    verdict: 'CHEAP' | 'REASONABLE' | 'EXPENSIVE' | 'UNKNOWN'
  }
  memory_warnings: { target_item: string; matched_history_id: string; matched_past_item: string; shared_principle: string; past_tags: string[] }[]
  schedule_and_cooltime: {
    downtime_conflicts: { schedule_id: string; schedule_title: string; schedule_date: string; causing_item: string; expected_downtime: string; risk_level: 'SAFE' | 'CAUTION' | 'HIGH_RISK' }[]
    cooltime_violations: { target_item: string; elapsed_days: number; recommended_min_days: number; available_from: string }[]
  }
  disclaimer: string
}

export type SlotElicitation = {
  slot: 'CLINIC_NAME' | 'PROCEDURE_ITEMS' | 'QUOTED_PRICE' | 'PLANNED_DATE' | 'SHOT_OR_VOLUME'
  question: string
  options: { label: string; value: string }[]
  allow_free_text: boolean
}

export type ChatEvent =
  | { event: 'session_init'; data: { session_id: string; turn_index: number } }
  | { event: 'agent_status'; data: { step: string; display_text: string } }
  | { event: 'slot_elicitation'; data: SlotElicitation }
  | { event: 'ui_quote_report'; data: QuoteReport }
  | { event: 'message_delta'; data: { text: string } }
  | { event: 'done'; data: { session_id: string; draft_report_id: string | null } }
  | { event: 'error'; data: { code: string; message: string } }

export type ChatStreamBody = {
  session_id?: string | null
  message: string
  attachment_id?: string | null
  planned_procedure_date?: string | null
  quick_reply_value?: string | null
}

export type ChatMessage = {
  message_id: string
  turn_index: number
  role: 'USER' | 'ASSISTANT'
  content: string
  attachment_preview_url: string | null
  report_id: string | null
  created_at: string
}

// ------------------------------------------------------------------ 호출

export const api = {
  me: (t: string) => getJson<Me>(t, '/auth/me'),

  consents: (t: string) => getJson<{ items: Consent[] }>(t, '/users/me/consents'),
  recordConsent: (t: string, consent_type: ConsentType, granted: boolean, policy_version = POLICY_VERSION) =>
    getJson<Consent>(t, '/users/me/consents', { json: { consent_type, policy_version, granted } }),

  diaries: (t: string, status: 'ALL' | DiaryStatus = 'ALL', cursor?: string | null) =>
    getJson<DiaryList>(t, `/diaries?status=${status}${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ''}`),
  createDiary: (t: string, body: DiaryCreate) =>
    getJson<{ diary_id: string; checkpoints: CheckpointSummary[] }>(t, '/diaries', { json: body }),
  diary: (t: string, id: string) => getJson<DiaryDetail>(t, `/diaries/${id}`),
  uploadCheckup: (t: string, id: string, image: Blob, dayOffset: DayOffset, meta: AlignmentMeta | null) => {
    const form = new FormData()
    form.append('image', image, 'checkup.jpg')
    form.append('day_offset', String(dayOffset))
    if (meta) form.append('alignment_meta', JSON.stringify(meta))
    return getJson<Checkup>(t, `/diaries/${id}/checkups`, { form })
  },
  settle: (t: string, id: string, body: SettleInput) =>
    getJson<Settlement>(t, `/diaries/${id}/settle`, { json: body }),

  uploadAttachment: (t: string, file: Blob) => {
    const form = new FormData()
    form.append('file', file, 'quote.jpg')
    return getJson<{ attachment_id: string; preview_url: string; expires_at: string }>(t, '/chat/attachments', { form })
  },
  /** SSE 스트림을 연다. 읽기는 lib/sse.ts 의 readSse(res) 로. */
  chatStream: (t: string, body: ChatStreamBody, signal?: AbortSignal) =>
    request(t, '/chat/stream', { json: body, signal }),
  chatMessages: (t: string, sessionId: string) =>
    getJson<{ session_id: string; messages: ChatMessage[] }>(t, `/chat/sessions/${sessionId}/messages`),
  quoteReport: (t: string, id: string) => getJson<QuoteReport>(t, `/quote-reports/${id}`),
}

export const POLICY_VERSION = '2026-12'

export function hasFaceConsent(items: Consent[]): boolean {
  const granted = (type: ConsentType) => items.find((c) => c.consent_type === type)?.granted === true
  return granted('FACE_PHOTO') && granted('SENSITIVE_HEALTH')
}
