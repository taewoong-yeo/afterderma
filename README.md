# afterderma

AfterDerma - 피부 시술 이력 기억과 경과 사진 트래킹 AI 상담 서비스

```
afterderma/
├── frontend/   React + Vite + TypeScript (Vercel 배포용)
├── backend/    FastAPI (Supabase 토큰 검증)
└── docs/       문서 (로그인 흐름 설명: docs/auth-flow.md)
```

처음이라면 [docs/auth-flow.md](docs/auth-flow.md) 를 먼저 읽어 보세요. 로그인이 어떤 순서로 동작하는지 하나씩 설명해 두었습니다.

## 1. 로컬에서 실행하기

필요한 것: Node.js 22 이상, Python 3.11 이상, [uv](https://docs.astral.sh/uv/) (파이썬 패키지 도구)

### 백엔드 (FastAPI, 포트 8000)

```bash
cd backend
cp .env.example .env        # 값을 채워 넣으세요 (아래 체크리스트 참고)
uv sync                     # 패키지 설치
uv run uvicorn app.main:app --reload --port 8000
```

- http://localhost:8000/health → `{"status":"ok"}` 이면 정상
- http://localhost:8000/docs → API 문서(Swagger)

### 프론트엔드 (React, 포트 5173)

```bash
cd frontend
cp .env.example .env        # 값을 채워 넣으세요
npm install
npm run dev
```

http://localhost:5173 을 열면 로그인 모달이 뜹니다. `.env` 가 비어 있어도 화면은 뜨고, 로그인 버튼을 누르면 "설정이 끝나지 않았다"는 안내가 나옵니다.

### 테스트 / 검사

```bash
# 프론트엔드
cd frontend
npm run lint          # 코드 검사 (oxlint)
npm test              # 단위 테스트 (Vitest + Testing Library)
npm run build         # 타입 검사 + 빌드
npm run screenshots   # Playwright 로 화면 테스트 + docs/screenshots 에 캡처 저장
                      # (처음 한 번: npx playwright install chromium)

# 백엔드
cd backend
uv run pytest         # /me 테스트 (정상 토큰, 토큰 없음, 잘못된 토큰)
uv run ruff check .   # 코드 검사
```

> 참고: Windows 에서 폴더 경로에 한글이 있으면 Node 24 의 `fs.rmSync` 가 비정상 종료되는 문제가 있어서,
> `dist` 정리는 `scripts/clean.mjs` 가 대신 합니다. `npm run build` 를 쓰면 자동으로 처리됩니다.

## 2. 환경 변수는 어디서 가져오나요?

| 파일 | 변수 | 가져오는 곳 |
| --- | --- | --- |
| `frontend/.env` | `VITE_SUPABASE_URL` | Supabase 대시보드 > Project Settings > API Keys (또는 Connect 버튼) 의 Project URL |
| `frontend/.env` | `VITE_SUPABASE_PUBLISHABLE_KEY` | 같은 화면의 **Publishable key** (`sb_publishable_...`). 없으면 Legacy 탭의 `anon` key |
| `frontend/.env` | `VITE_API_URL` | 백엔드 주소. 로컬은 `http://localhost:8000` |
| `backend/.env` | `SUPABASE_URL` | 프론트와 같은 Project URL |
| `backend/.env` | `SUPABASE_JWT_SECRET` | (선택) 예전 방식(HS256) 프로젝트만. Project Settings > JWT Keys > Legacy JWT secret |
| `backend/.env` | `CORS_ORIGINS` | 프론트 주소. 쉼표로 여러 개 (`http://localhost:5173,https://afterderma.vercel.app`) |

- Publishable/anon key 는 브라우저에 노출돼도 되는 **공개 키**입니다.
- **Secret key(`sb_secret_...`) 와 service_role key 는 절대 프론트엔드나 깃에 넣지 마세요.** 이 프로젝트는 아직 그 키가 필요 없습니다.
- `.env` 파일은 `.gitignore` 로 커밋되지 않습니다. `.env.example` 만 커밋합니다.

## 3. Supabase 대시보드 설정 체크리스트

### 지금 바로 (Google + 이메일)

- [ ] **프로젝트 만들기** — https://supabase.com/dashboard 에서 새 프로젝트 생성 (리전: Northeast Asia (Seoul) 권장)
- [ ] **키 복사** — 위 표대로 `frontend/.env`, `backend/.env` 채우기
- [ ] **JWT 서명키 확인** — Project Settings > JWT Keys 에서 *JWT Signing Keys* (ECC P-256 등 비대칭 키) 가 현재 키인지 확인.
      아직 Legacy HS256 만 있다면 "Migrate" 로 비대칭 키로 바꾸는 것을 권장합니다. (바꾸기 어렵다면 `SUPABASE_JWT_SECRET` 을 넣으면 백엔드가 예전 방식도 받아 줍니다.)
- [ ] **URL 설정** — Authentication > URL Configuration
  - Site URL: `http://localhost:5173` (배포 후에는 Vercel 주소로 변경)
  - Redirect URLs 에 추가:
    - `http://localhost:5173/**`
    - `https://<내-프로젝트>.vercel.app/**`
    - (Vercel 미리보기 배포도 쓰려면) `https://*-<vercel-팀이름>.vercel.app/**`
- [ ] **Google 로그인**
  1. [Google Cloud Console](https://console.cloud.google.com/) > 새 프로젝트
  2. APIs & Services > OAuth consent screen (Google Auth Platform > Branding): 앱 이름 `AfterDerma`, 지원 이메일, 로고(선택) 입력. Audience 는 *External*
  3. Clients(사용자 인증 정보) > **OAuth client ID 만들기** > 유형 *Web application*
     - Authorized JavaScript origins: `http://localhost:5173`, `https://<내-프로젝트>.vercel.app`
     - Authorized redirect URIs: `https://<프로젝트-ref>.supabase.co/auth/v1/callback`
       (정확한 주소는 Supabase 의 Google 설정 화면에 "Callback URL" 로 표시됩니다)
  4. 발급된 Client ID / Client Secret 을 Supabase > Authentication > Sign In / Providers > **Google** 에 붙여 넣고 Enable
  5. 테스트 중에는 OAuth consent screen 의 *Test users* 에 내 Google 계정을 추가하거나, 앱을 *In production* 으로 게시
- [ ] **이메일 코드 로그인**
  1. Authentication > Sign In / Providers > **Email** 이 켜져 있는지 확인 (기본값 켜짐)
  2. 같은 화면의 *Email OTP Length* 를 `6` 으로 (앱은 6~10자리를 받습니다), *Email OTP Expiration* 은 기본값(3600초) 또는 더 짧게
  3. Authentication > Emails(Email Templates) 에서 **Magic Link** 와 **Confirm signup** 템플릿 본문에 링크 대신 코드를 넣기:
     ```html
     <h2>AfterDerma 인증 코드</h2>
     <p>아래 코드를 입력해 주세요. (1시간 동안 유효)</p>
     <p style="font-size:24px;letter-spacing:4px"><strong>{{ .Token }}</strong></p>
     ```
     기존 회원은 Magic Link 템플릿을, 처음 가입하는 사람은 Confirm signup 템플릿을 받습니다.
  4. 실제 서비스 전에는 Authentication > Emails > **SMTP Settings** 에서 자체 SMTP(Resend, AWS SES 등)를 연결하세요. 기본 메일 서버는 시간당 발송 수가 매우 적습니다.

### 나중에 (Apple + 휴대 전화)

코드는 이미 들어가 있습니다. 대시보드에서 켜기 전까지는 버튼을 누르면 "아직 준비 중" 안내가 나옵니다.

- [ ] **Apple 로그인** (Apple Developer Program 유료 계정 필요)
  1. Apple Developer > Certificates, Identifiers & Profiles 에서 App ID (Sign in with Apple 체크) → **Services ID** 생성
  2. Services ID 의 Sign in with Apple 설정: Domains 에 `<프로젝트-ref>.supabase.co`, Return URLs 에 `https://<프로젝트-ref>.supabase.co/auth/v1/callback`
  3. Keys 에서 Sign in with Apple 용 키(.p8) 생성, Team ID / Key ID 기록
  4. Supabase > Sign In / Providers > **Apple** 에 Services ID, 그리고 .p8 로 만든 Secret Key 입력 후 Enable
     (Apple secret 은 최대 6개월마다 다시 만들어야 합니다. 달력에 적어 두세요.)
- [ ] **휴대 전화(SMS) 로그인**
  1. SMS 발송 업체 가입 (Twilio, MessageBird, Vonage, Textlocal 중 택1. 한국 번호는 Twilio 가 무난)
  2. Supabase > Sign In / Providers > **Phone** Enable, 업체 키 입력
  3. SMS OTP 길이는 6자리, 문자 비용과 발송 제한(Rate limits)을 확인
  4. 앱은 `010-1234-5678` 을 `+821012345678` 로 바꿔 보냅니다.

## 4. 배포 (Vercel)

- Vercel 에서 이 저장소를 Import > **Root Directory: `frontend`** (Framework: Vite 자동 인식)
- Environment Variables 에 `VITE_SUPABASE_URL`, `VITE_SUPABASE_PUBLISHABLE_KEY`, `VITE_API_URL`(배포된 백엔드 주소) 입력
- 배포 주소를 Supabase Redirect URLs, Google OAuth origins, 백엔드 `CORS_ORIGINS` 에 추가
