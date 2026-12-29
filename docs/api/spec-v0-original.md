# AfterDerma API 설계 v0 (오너 작성, 2026-12-09 ~ 2026-12-16, 원문 그대로 정리)

와이어프레임 & SB (Figma, 비공개): https://www.figma.com/design/xamev1eAsyNhJ4QZ3Obym5/Untitled?node-id=0-1&p=f&t=IaAEefI5BKigeO4o-0

## 0. 공통 규격
- Base URL: https://api.afterderma.io/api/v1
- 날짜/시간: ISO 8601 (YYYY-MM-DD 또는 YYYY-MM-DDTHH:mm:ss+09:00, 기본 타임존 Asia/Seoul)
- 인증 헤더:
  - 일반/게스트 API: `Authorization: Bearer {JWT_ACCESS_TOKEN}` (GUEST 토큰은 채팅 검증만 허용, 개인화 API 호출 시 403)
  - AICC 인바운드 웹훅: `X-Webhook-Secret: {SHARED_SECRET_KEY}`
- 민감 이미지 보안: 모든 얼굴 경과 사진(D-0 ~ D+28)은 Private 버킷에 암호화 저장, 응답 시 10분 만료 Presigned URL로만 제공.
- 공통 에러 포맷:
```json
{"error":{"code":"GUEST_ACCESS_DENIED","message":"시술 이력 저장 및 예후 관리는 소셜 로그인 후 이용 가능합니다.","field":null,"timestamp":"2026-12-15T22:00:00+09:00"}}
```
| HTTP | code | 조건 |
|---|---|---|
| 400 | INVALID_PARAMETER | 필수 값 누락, 날짜 포맷 오류, 허용 범위 초과 |
| 401 | TOKEN_EXPIRED | 만료/유효하지 않은 JWT |
| 403 | GUEST_ACCESS_DENIED | 게스트 토큰으로 회원 전용(메모리/다이어리/캘린더/마이페이지) API 호출 |
| 404 | RESOURCE_NOT_FOUND | 없거나 본인 소유 아닌 다이어리/일정/병원 ID |
| 422 | IMAGE_QUALITY_TOO_LOW | 얼굴 랜드마크 식별 불가(어둡거나 흔들림) |
| 502 | EXTERNAL_CRAWL_TIMEOUT | 신규 병원 리뷰 실시간 수집 타임아웃(캐시 폴백 실패) |

## 1. 엔드포인트 요약 (원문 표기: 총 22개 / "세부 번호 기준 총 26개")
| 도메인 | 번호 | Method | URI | 역할 | 포맷 |
|---|---|---|---|---|---|
| Auth | 1-1 | POST | /auth/guest | 비회원 초기 진입(01/M01) 임시 게스트 토큰 발급 | JSON |
| Auth | 1-2 | POST | /auth/oauth/{provider} | 카카오/구글 로그인 + 비회원 채팅·견적 데이터 병합 | JSON |
| Auth | 1-3 | GET | /auth/me | 권한(GUEST/MEMBER), 온보딩 여부, 활성 다이어리 조회 | JSON |
| Memory | 2-1 | POST | /users/memories | 온보딩 문진(PC01/M01~02) + [+ 과거 경험 추가](PC03/M03) 공용 등록 | JSON |
| Memory | 2-2 | GET | /users/memories | 장기 기억 탭(PC02/M04-A) 주의 원리·쿨타임·누적 이력 | JSON |
| Memory | 2-3 | DELETE | /users/memories/histories/{history_id} | 개별 과거 이력 삭제 + 주의 원리 재계산 | JSON |
| Calendar | 3-1 | GET | /schedules | 월간 그리드(PC02/M04) 일정+다운타임 막대+촬영일 | JSON |
| Calendar | 3-2 | GET | /schedules/conflict-check | 일정 추가 팝업(PC09/M10) 충돌 실시간 프리뷰 | JSON |
| Calendar | 3-3 | POST | /schedules | 중요 일정 저장 | JSON |
| Calendar | 3-4 | DELETE | /schedules/{schedule_id} | 일정 삭제 | JSON |
| Agent Chat | 4-1 | POST | /chat/stream | 견적 검증 챗(01/03/M04) 멀티턴, 이미지, 역질문, 리포트 스트리밍 | SSE |
| Agent Chat | 4-2 | POST | /chat/attachments | 견적서 사진 사전 업로드 | Multipart |
| Agent Chat | 4-3 | POST | /clinics/env-extract | 신규 병원 리뷰 크롤링 + 운영 환경 키워드 가드레일 추출 | JSON |
| Vision&Diary | 5-1 | GET | /diaries | 다이어리 목록(04/M05) 필터(전체/회복중/정산완료) | JSON |
| Vision&Diary | 5-2 | POST | /diaries | 채팅 리포트 연동 또는 직접 등록으로 다이어리 생성 | JSON |
| Vision&Diary | 5-3 | GET | /diaries/{diary_id} | 예후 상세(05/M06) 전/후 슬라이더 + 일자별 Vision 판독 | JSON |
| Vision&Diary | 5-4 | POST | /diaries/{diary_id}/checkups | 고스트 카메라(07/M07) 정렬 메타 + 경과 사진 + 하이브리드 Vision 판독 | Multipart |
| Vision&Diary | 5-5 | POST | /diaries/{diary_id}/settle | D+28 ROI 정산 + 장기 기억 반영 | JSON |
| MyPage | 6-1 | GET | /users/me/settings | 마이페이지(PC08/M09) 통합 조회 | JSON |
| MyPage | 6-2 | PATCH | /users/me/profile | 프로필 수정(PC10/M11) 이름·이메일·이미지만 | Multipart |
| MyPage | 6-3 | PATCH | /users/me/preferences | 피부 성향 + 알림 토글 | JSON |
| MyPage | 6-4 | GET | /users/me/export | 전체 기록 내보내기 (json/pdf) | JSON/Binary |
| MyPage | 6-5 | DELETE | /users/me/photos | 얼굴 사진만 일괄 영구 파기 | JSON |
| MyPage | 6-6 | DELETE | /users/me | 회원 탈퇴 + 전 데이터 즉시 파기 | JSON |
| AICC | 7-1 | POST | /aicc/outbound-trigger | D+1/D+3/D+7 해피콜 발송 트리거 | JSON |
| AICC | 7-2 | POST | /aicc/inbound-webhook | 환자 답장 Triage + 병원 에스컬레이션 | Webhook |
(주의: 상세 명세에서는 4-1=/chat/attachments, 4-2=/chat/stream 으로 번호가 바뀌어 있음)

## 2. 상세

### 1-1 POST /auth/guest
비회원 초기 진입 시 호출. LNB/하단 탭 없이 채팅 검증(/chat/*)만 가능한 24시간 임시 JWT. Body 없음.
Response 201: `{"access_token":"...","user_type":"GUEST","guest_session_id":"gsess_99102a","expires_in":86400}`

### 1-2 POST /auth/oauth/{provider} (kakao | google)
소셜 인가 코드 검증 → 회원 JWT. guest_session_id 전달 시 비회원 상담 내역·임시 견적 리포트를 회원 계정으로 병합.
Body: authorization_code(String,Y), redirect_uri(String,Y), guest_session_id(String,N)
Response 200: `{"access_token","refresh_token","user":{"user_id":"usr_7721","nickname":"태웅","email","profile_image_url":null,"is_onboarded":false},"guest_data_merged":true}`

### 1-3 GET /auth/me
초기 진입/새로고침. 회원 여부, 온보딩 여부, 홈 라운지(02/M03) 배너용 진행 중 다이어리 요약 + 최근 검증 견적 1건.
Response 200:
```json
{"user_id":"usr_7721","user_type":"MEMBER","nickname":"태웅","profile_image_url":"https://cdn.afterderma.io/profiles/usr_7721.webp","is_onboarded":true,"unread_notification_count":1,
"active_diary_banner":{"diary_id":"diary_501","clinic_name":"강남 A의원","title":"울쎄라 300샷 + 쥬베룩 볼륨","day_offset":4,"today_checkpoint_due":true,"checkpoint_label":"D+4 엠보싱 소실 확인 촬영일"},
"recent_quote_summary":{"report_id":"rep_2980","clinic_name":"청담 B클리닉","summary":"올리지오 + 리쥬란 · 평균 시세 적정"}}
```

### 2-1 POST /users/memories (온보딩 + 과거 경험 추가 공용)
시술명을 표준 장비 계보(Ontology)에 매핑해 caution_principles, active_cooltimes 자동 갱신.
Body:
- skin_concerns: Array<String>, N, 최대 3개 (예 ["#탄력·처짐","#모공·결"])
- pain_sensitivity: String, N, LOW | MEDIUM | HIGH
- past_histories: Array<Object>, Y, 0~20개 ("받아본 시술 없음" → [])
  - procedure_raw_name: String, Y, 1~50자 (예 "슈링크", "인모드 FX")
  - performed_at: String, Y, YYYY-MM-DD 과거~오늘 ("3개월 전쯤" 칩 → 프론트가 날짜 계산)
  - shot_or_volume: String, N, 최대 30자 ("300샷", "이중턱+심부볼")
  - cost: Integer, N, ≥0 (원)
  - actual_downtime_days: Integer, N, 0~60 (개인 회복 계수 산출)
  - satisfaction_score: Integer, N, 1~5
  - reaction_tags: Array<String>, N, 최대 10개 (["#볼패임느낌","#통증심함"])
  - memo: String, N, 최대 300자
Response 201:
```json
{"memory_profile_id":"mem_usr_7721","saved_count":1,"updated_recovery_factor":1.15,
"caution_principles":[{"principle_code":"HIFU","principle_name":"고강도 집속 초음파","caused_by_history":"슈링크 (2026-05-10)","satisfaction_score":2,"tags":["#볼패임느낌","#통증심함"],"related_devices":["울쎄라","슈링크","리니어지","브이로"]}],
"active_cooltimes":[{"principle_code":"BOTULINUM_TOXIN","procedure_name":"스킨보톡스","last_performed_at":"2026-10-15","elapsed_days":61,"min_interval_days":90,"available_from":"2027-01-13","remaining_days":29}]}
```

### 2-2 GET /users/memories?sort=latest|satisfaction
2-1 응답의 caution_principles, active_cooltimes, personal_recovery_factor + histories(진행 중 다이어리 + 정산 완료 다이어리 + 직접 추가 과거 경험 통합).

### 2-3 DELETE /users/memories/histories/{history_id} → 204 (주의 원리·쿨타임 재계산)

### 3-1 GET /schedules?from=2026-12-01&to=2026-12-31
① 개인 일정 칩 ② 다운타임 가로 막대(downtime_spans) ③ 촬영 마커(checkup_markers).
```json
{"month":"2026-12",
"schedules":[{"schedule_id":"sch_8821","title":"친구 결혼식 참석","event_date":"2026-12-19","importance":"HIGH","memo":"신부 대기실 단체 사진 촬영","is_conflict_with_active_recovery":false}],
"downtime_spans":[{"diary_id":"diary_501","label":"엠보싱·붓기 다운타임 (울쎄라+쥬베룩)","start_date":"2026-12-09","end_date":"2026-12-13"}],
"checkup_markers":[{"diary_id":"diary_501","date":"2026-12-10","label":"D+1 촬영","completed":true},{"diary_id":"diary_501","date":"2026-12-13","label":"D+4 촬영","completed":false}]}
```

### 3-2 GET /schedules/conflict-check?date=2026-12-19&importance=HIGH
`{"target_date":"2026-12-19","is_conflict":false,"active_recovery_end_date":"2026-12-13","buffer_days_applied":2,"preview_message":"진행 중 시술 회복일(12/13 종료)과 충돌 없음"}`

### 3-3 POST /schedules
Body: title(String,Y,1~40), event_date(YYYY-MM-DD,Y), importance(HIGH|NORMAL,Y), memo(N,≤150). Response 201: schedule_id + 충돌 여부.

### 3-4 DELETE /schedules/{schedule_id} → 204

### 4-1(상세 번호) POST /chat/attachments (multipart)
file: JPG/PNG/WEBP ≤10MB → 201 `{"attachment_id":"att_4012","preview_url":"https://..."}`

### 4-2(상세 번호) POST /chat/stream (SSE, Accept: text/event-stream)
Body: session_id(N, 없으면 신규), message(Y), attachment_id(N, Vision OCR로 시술명/가격 추출), planned_procedure_date(N, 없으면 오늘 기준 다운타임 시뮬레이션)
SSE 6종:
- session_init `{"session_id":"sess_f47a","turn_index":1}`
- agent_status `{"step":"CRAWLING_CLINIC_ENV","display_text":"강남 A의원 운영 환경 키워드 및 시술 계보 대조 중..."}`
- slot_elicitation: 정보 부족 시 역질문 Quick Reply 칩 배열
- ui_quote_report (PC 03 우측 패널 / M04 인라인 카드):
```json
{"report_id":"rep_3091",
"clinic_env":{"clinic_name":"강남 A의원","tags":["#1인관리실","#원장직접시술"],"price_verdict_label":"평균 대비 -8.5% 적정"},
"layer_distribution":{"has_redundant_overlap":false,"epidermis":[{"name":"스킨보톡스","depth":"0.5mm","principle":"더모톡신"}],"dermis":[{"name":"쥬베룩 볼륨","depth":"2.0mm","principle":"콜라겐 부스터"}],"smas":[{"name":"울쎄라 300샷","depth":"4.5mm","principle":"초음파 HIFU"}]},
"price_analysis":{"quoted_price":1400000,"regional_avg_sum":1530000,"diff_rate_percent":-8.5,"verdict":"REASONABLE"},
"memory_warnings":[{"target_item":"울쎄라","matched_past_item":"슈링크 (2026-05)","shared_principle":"초음파(HIFU)","past_tags":["#볼패임느낌","#통증심함"]}],
"schedule_and_cooltime":{"downtime_conflicts":[{"schedule_title":"친구 결혼식 참석","schedule_date":"2026-12-19","causing_item":"쥬베룩 볼륨","expected_downtime":"평균 3~4일 (엠보싱)","risk_level":"CAUTION"}],
"cooltime_violations":[{"target_item":"스킨보톡스","elapsed_days":59,"recommended_min_days":90,"available_from":"2027-01-13"}]}}
```
- message_delta: 법적 가드레일(진단/처방 표현 차단) 적용 자연어 브리핑 토큰
- done `{"session_id":"sess_f47a","draft_report_id":"rep_3091"}` ([이 견적으로 예후 다이어리 시작하기] 버튼)

### 4-3 POST /clinics/env-extract
Body `{"clinic_name":"강남 A의원","region_hint":"강남구"}` → 200: 의료법 위반 소지 문장 폐기 후 운영 환경 태그(["#1인관리실","#원장직접시술"]) + 캐시 만료(TTL 7일).

### 5-1 GET /diaries?status=ALL|IN_RECOVERY|SETTLED
필터 칩 카운트, 카드별 D-0/D+1 썸네일(Signed URL), 완화율, 가성비 요약.

### 5-2 POST /diaries
draft_report_id(채팅 리포트에서 생성) 또는 clinic_name, performed_at, total_paid_cost, procedures 배열 직접. 201: diary_id + 필수 촬영 체크포인트(D-0, D+1, D+4, D+28).

### 5-3 GET /diaries/{diary_id}
슬라이더 좌/우 비교 시점(D-0, D+1, D+4, D+28) 교체 가능하도록 모든 체크포인트 정규화 이미지 URL + 일자별 Vision 판독.

### 5-4 POST /diaries/{diary_id}/checkups (multipart)
고스트 카메라(07/M07) 촬영 또는 앨범 업로드. 프론트 MediaPipe 구도 일치율 + 백엔드 Vision AI 색온도 보정.
Fields: image(File,Y,JPG/PNG/WEBP ≤10MB), day_offset(Integer,Y; 0=D-0, 1, 4, 28), alignment_meta(String JSON, offset>0이면 Y: `{"ghost_guide_on":true,"landmark_match_score":0.92,"yaw_diff_deg":1.8}`)
201:
```json
{"checkup_id":"chk_9910","day_offset":4,
"images":{"d0_base_url":"https://storage.afterderma.io/signed/d0.webp?token=...","current_url":"...d4.webp?token=...","ghost_contour_svg_url":"...d0_contour.svg?token=..."},
"vision_verdict":{"confidence":"HIGH","match_rate_percent":93,"redness_relief_percent":85,"embossing_status":"양 볼 주사 자국 대부분 소실됨","care_precaution":"가벼운 세안·메이크업 가능, 2주간 사우나·경락 마사지 금지"}}
```

### 5-5 POST /diaries/{diary_id}/settle
Body: satisfaction_score(1~5,Y), expected_duration_months(1~24,Y), actual_downtime_days(N), reaction_tags(Array,Y 예 ["#볼패임없음","#속건조개선"])
200: 월 환산 비용(220,000원), 샷당 단가(3,230원), 과거 대비 효율 요약, User Memory 동기화 여부.

### 6-1 GET /users/me/settings
```json
{"profile":{"user_id":"usr_7721","nickname":"태웅","email":"user@example.com","profile_image_url":"...","oauth_provider":"KAKAO"},
"skin_preferences":{"skin_concerns":["#탄력·처짐","#모공·결"],"pain_sensitivity":"HIGH","personal_recovery_factor":1.15,"total_history_count":3},
"notifications":{"checkup_dday_reminder":true,"aicc_outbound_happycall":true,"cooltime_ready_alert":false},
"privacy_status":{"stored_face_photo_count":6,"encryption_mode":"PRIVATE_SIGNED_URL_10MIN"}}
```

### 6-2 PATCH /users/me/profile (multipart) — 이름·이메일·이미지만
nickname(N,1~20), email(N,형식), profile_image(N, JPG/PNG/WEBP ≤5MB), reset_default_image(Boolean,N,default false). 200: nickname, email, profile_image_url.

### 6-3 PATCH /users/me/preferences (partial)
`{"skin_concerns":[...],"pain_sensitivity":"HIGH","notifications":{"checkup_dday_reminder":true,"aicc_outbound_happycall":true,"cooltime_ready_alert":true}}` → `{"updated":true,"updated_at":"..."}`

### 6-4 GET /users/me/export?format=json|pdf — 누적 시술 스펙, 반응 태그, ROI 정산 결과 파일.

### 6-5 DELETE /users/me/photos — Body `{"confirm_purge":true}` → `{"purged_photo_count":6,"preserved_history_count":3}` (텍스트 기록 보존, 얼굴 사진만 즉시 영구 삭제)

### 6-6 DELETE /users/me — Body `{"confirm_text":"영구탈퇴"}` → DB cascade 삭제 + 스토리지 즉시 파기 + 소셜 연결 해제 결과.

### 7-1 POST /aicc/outbound-trigger
매일 Cron 또는 AICC 데모 어드민. aicc_outbound_happycall=true 회복기 유저에게 맞춤 안부 메시지. Body `{"base_date":"2026-12-15","target_offsets":[1,3,7],"dry_run":false}` → 대상 건수 + 메시지 로그.

### 7-2 POST /aicc/inbound-webhook (X-Webhook-Secret)
Body `{"diary_id":"diary_501","patient_message":"어제 시술받은 부위에 물집(수포)이 올라오고 너무 화끈거려요."}`
200:
```json
{"triage_status":"CRITICAL_ESCALATION","detected_red_flags":["물집(수포)","화끈거림"],"ai_auto_reply_allowed":false,
"patient_reply":"말씀해주신 수포 증상은 의료진 확인이 필요합니다. AI 자동 안내를 중단하고 시술 병원 전담 데스크로 증상 요약을 즉시 전달했습니다.",
"escalation_ticket":{"ticket_id":"esc_901","clinic_name":"강남 A의원","priority":"URGENT"}}
```
