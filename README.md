# afterderma

AfterDerma - 피부 시술 이력 기억과 경과 사진 트래킹 AI 상담 서비스

```
afterderma/
├── frontend/   React + Vite + TypeScript (Vercel 배포용)
├── backend/    FastAPI (Supabase 토큰 검증)
├── supabase/   DB 마이그레이션 SQL + 로컬 검증 테스트 (init 은 호스팅 프로젝트에 적용됨. 변경은 새 마이그레이션 파일로)
└── docs/       문서 (로그인 흐름 설명: docs/auth-flow.md)
```

### API / DB 설계 문서 (설계 단계)

| 문서 | 내용 |
| --- | --- |
| [docs/mvp.md](docs/mvp.md) | **MVP 구현 안내** (다이어리 + 견적 채팅): 구조와 이유, 오너가 할 일(환경 변수, 대시보드 스위치) |
| [docs/api/review.md](docs/api/review.md) | 명세 리뷰: 문제점, 위험(개인정보·의료법·크롤링), 오너 질문 목록 |
| [docs/api/spec-changes.md](docs/api/spec-changes.md) | 명세 v0 에서 무엇을 왜 바꿨는지 (전/후 표) |
| [docs/api/decisions.md](docs/api/decisions.md) | 결정됨 / 결정 대기 목록 |
| [docs/api/openapi.yaml](docs/api/openapi.yaml) | 전체 API 명세 (OpenAPI 3.1). https://editor.swagger.io 에 붙여 넣으면 보기 좋습니다 |
| [docs/db/erd.md](docs/db/erd.md) | ERD 와 테이블 설명, RLS, Storage, 검증 방법 |
| [docs/api/spec-v0-original.md](docs/api/spec-v0-original.md) | 오너 명세 원본 (보관용) |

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
uv run pytest         # API 테스트 (인증, 게스트 차단, 소유권, 동의, 429, 정산 계산). 가짜 Supabase(tests/fakes.py) 사용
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

## 3. 대시보드 설정 체크리스트

로그인 방법은 **Google, 카카오, 이메일** 세 가지입니다.
대시보드에서 켜기 전에 버튼을 누르면 앱이 멈추지 않고 "아직 준비 중이에요" 안내가 나옵니다.

### 3-1. Supabase 기본 설정

- [ ] **프로젝트 만들기**: https://supabase.com/dashboard 에서 새 프로젝트를 만듭니다. 리전은 Northeast Asia (Seoul) 을 권장합니다.
- [ ] **키 복사**: 위 표대로 `frontend/.env`, `backend/.env` 를 채웁니다.
- [ ] **JWT 서명키 확인**: Project Settings > JWT Keys 에서 *JWT Signing Keys* (ECC P-256 같은 비대칭 키) 가 현재 키인지 확인합니다.
      Legacy HS256 만 있다면 "Migrate" 로 비대칭 키로 바꾸는 것을 권장합니다. 바꾸기 어렵다면 `SUPABASE_JWT_SECRET` 을 넣으면 백엔드가 예전 방식도 받아 줍니다.
- [ ] **URL 설정**: Authentication > URL Configuration
  - Site URL: `http://localhost:5173` (배포 후에는 Vercel 주소로 변경)
  - Redirect URLs 에 추가 (Google, 카카오, 이메일 링크 모두 로그인 후 이 주소로 돌아옵니다):
    - `http://localhost:5173/**`
    - `https://<내-프로젝트>.vercel.app/**`
    - (Vercel 미리보기 배포도 쓰려면) `https://*-<vercel-팀이름>.vercel.app/**`
- [ ] **Callback URL 확인**: Authentication > Sign In / Providers 에서 Google 이나 Kakao 를 펼치면 **Callback URL** 이 보입니다.
      `https://<프로젝트-ref>.supabase.co/auth/v1/callback` 모양이고, Google 과 카카오 설정에 그대로 붙여 넣습니다.

### 3-2. Google 로그인

1. [Google Cloud Console](https://console.cloud.google.com/) 에서 새 프로젝트를 만듭니다.
2. Google Auth Platform > **Branding** (예전 이름: OAuth consent screen): 앱 이름 `AfterDerma`, 지원 이메일을 넣습니다. **Audience** 는 *External* 로 둡니다.
3. **Clients** > *Create client* > 유형 **Web application**
   - Authorized JavaScript origins: `http://localhost:5173`, `https://<내-프로젝트>.vercel.app`
   - Authorized redirect URIs: Supabase 의 Callback URL (`https://<프로젝트-ref>.supabase.co/auth/v1/callback`)
4. 발급된 **Client ID / Client Secret** 을 Supabase > Authentication > Sign In / Providers > **Google** 에 넣고 Enable > Save
5. 앱이 *Testing* 상태면 Audience > **Test users** 에 로그인할 Google 계정을 추가합니다. 누구나 쓰게 하려면 *Publish app* 을 누릅니다.

### 3-3. 카카오 로그인 (Kakao Developers)

> 꼭 알아 둘 점: Supabase 의 카카오 연동은 **이메일(`account_email`) 권한을 항상 요청**합니다
> ([Supabase Auth 소스](https://github.com/supabase/auth/blob/master/internal/api/provider/kakao.go)에 고정돼 있습니다).
> 카카오에서 이메일 동의항목은 **비즈 앱**만 설정할 수 있어서, 비즈 앱으로 바꾸지 않으면 로그인할 때 `KOE205` 오류가 납니다.
> 사업자등록이 없어도 **개인 개발자 비즈 앱**으로 바꿀 수 있습니다 (본인 인증 필요).

1. **가입**: https://developers.kakao.com 에 카카오 계정으로 로그인합니다. 처음이면 개발자 약관에 동의합니다.
2. **앱 만들기**: 상단 **앱** > **앱 생성**
   - 앱 아이콘(선택), 앱 이름 `AfterDerma`, 회사명(개인이면 본인 이름), 카테고리(예: 의료/건강), 앱 대표 도메인(Vercel 주소. 아직 없으면 `http://localhost:5173`)을 넣고 **저장**합니다.
3. **REST API 키와 리다이렉트 URI**: 만든 앱 > **앱 설정 > 앱 > 플랫폼 키** > **REST API 키** 항목을 누릅니다.
   - 키 값(긴 문자열)을 복사해 둡니다. 이것이 Supabase 의 **Client ID** 입니다.
   - **카카오 로그인 리다이렉트 URI** 에 Supabase Callback URL `https://<프로젝트-ref>.supabase.co/auth/v1/callback` 을 넣고 **저장**합니다.
     우리 앱 주소(localhost, Vercel)가 아니라 **Supabase 주소**입니다. 한 글자라도 다르면 `KOE006` 오류가 납니다.
   - 같은 화면의 **클라이언트 시크릿** 코드를 복사하고, 상태가 **사용(활성화)** 인지 확인합니다. 이것이 Supabase 의 **Client Secret** 입니다.
4. **카카오 로그인 켜기**: **제품 설정 > 카카오 로그인** > **사용 설정**의 **상태**를 **ON** 으로 바꿉니다. 꺼져 있으면 `KOE004` 오류가 납니다.
5. **비즈 앱 전환**: **앱 설정 > 앱 > 일반** 의 **비즈니스 정보**에서 비즈 앱으로 전환합니다.
   - 사업자등록번호가 없으면 **개인 개발자 비즈 앱** 전환을 선택하고 본인 인증을 합니다.
   - 사업자등록이 생기면 나중에 사업자 정보로 바꿀 수 있습니다.
6. **동의항목 설정**: **제품 설정 > 카카오 로그인 > 동의항목**에서 아래 세 항목의 **설정**을 눌러 켜고, 동의 목적을 짧게 적습니다.

   | 항목 (ID) | 동의 단계 | 동의 목적 예시 |
   | --- | --- | --- |
   | 닉네임 (`profile_nickname`) | 필수 동의 | 서비스 내 이름 표시 |
   | 프로필 사진 (`profile_image`) | 선택 동의 | 서비스 내 프로필 표시 |
   | 카카오계정(이메일) (`account_email`) | 선택 동의 | 회원 식별 및 안내 메일 발송 |

   이메일을 **필수 동의**로 바꾸려면 카카오에 별도 심사(추가 기능 신청)를 받아야 합니다. 처음에는 선택 동의로 충분합니다.
7. **Supabase 에 입력**: Supabase > Authentication > Sign In / Providers > **Kakao**
   - **Kakao Enabled**: ON
   - **Client ID**: 3단계의 REST API 키
   - **Client Secret**: 3단계의 클라이언트 시크릿
   - **Allow users without an email**: ON (이메일이 선택 동의라서, 사용자가 체크를 해제해도 가입되게 합니다)
   - **Save**
8. **확인**: http://localhost:5173 에서 "카카오 로그인"을 누르고, 동의 화면에서 동의하면 앱으로 돌아와 헤더에 이메일 또는 닉네임이 보입니다.

자주 나는 오류

| 코드 | 뜻 | 해결 |
| --- | --- | --- |
| `KOE004` | 카카오 로그인이 꺼져 있음 | 4단계 상태 ON |
| `KOE006` | 리다이렉트 URI 가 등록된 값과 다름 | 3단계에 Supabase Callback URL 을 정확히 입력 |
| `KOE101` | 앱 키가 틀림 | Supabase 의 Client ID 에 **REST API 키**를 넣었는지 확인 (JavaScript 키 아님) |
| `KOE205` | 설정하지 않은 동의항목을 요청함 | 5단계 비즈 앱 전환 후 6단계에서 `account_email` 설정 |

### 3-4. 이메일 로그인 (기본 = 로그인 링크)

Supabase 무료 플랜에서 **자체 SMTP 를 연결하지 않으면 메일 템플릿을 고칠 수 없습니다.**
그래서 기본 메일에는 코드가 아니라 **로그인 링크**가 들어 있고, 앱도 링크 방식을 기본으로 씁니다.

1. Authentication > Sign In / Providers > **Email** 이 켜져 있는지 확인합니다 (기본값 켜짐).
2. 3-1 의 Redirect URLs 에 앱 주소가 들어 있어야 링크를 누른 뒤 앱으로 돌아옵니다.
3. 흐름: 이메일 입력 → "메일함에서 로그인 링크를 눌러 주세요" → 메일의 링크 클릭 → 앱으로 돌아와 자동 로그인.
   처음 보는 이메일이면 가입도 함께 됩니다.
4. 링크는 **메일을 요청한 같은 브라우저**에서 열어야 합니다 (PKCE 보안 방식). 다른 기기에서 열면 "같은 브라우저에서 열어 주세요" 안내가 나옵니다.

> ⚠️ **기본 메일 발송기의 제한 (출시 전에 꼭 바꿔야 함)**
> - Supabase 기본 발송기는 **Supabase 조직(Organization)의 팀원으로 등록된 이메일 주소에만** 메일을 보냅니다. 다른 사람에게는 메일이 가지 않습니다.
> - 발송량도 **시간당 약 2통**으로 매우 적습니다.
> - 그래서 개발 중에는 본인 이메일로만 테스트하고, **출시 전에는 자체 SMTP(예: [Resend](https://resend.com))를 연결**해야 합니다.

**자체 SMTP 를 연결한 뒤 (선택): 코드 로그인도 켜기**

1. Resend 등에서 도메인 인증 후 SMTP 정보를 받아 Authentication > Emails > **SMTP Settings** 에 입력합니다.
2. 이제 Authentication > Emails > **Templates** 를 고칠 수 있습니다. **Magic Link** 와 **Confirm signup** 템플릿에 링크와 함께 코드를 넣습니다:
   ```html
   <h2>AfterDerma 로그인</h2>
   <p><a href="{{ .ConfirmationURL }}">여기를 눌러 로그인</a></p>
   <p>또는 앱에 아래 코드를 입력하세요.</p>
   <p style="font-size:24px;letter-spacing:4px"><strong>{{ .Token }}</strong></p>
   ```
3. 앱의 "코드를 받으셨나요? 코드로 로그인하기" 를 누르면 코드로도 로그인할 수 있습니다. 다른 기기에서 메일을 볼 때 편합니다.

## 4. 배포 (Vercel)

**[docs/deploy-vercel.md](docs/deploy-vercel.md)** 에 클릭 순서대로 정리해 두었습니다. 요약:

- 같은 저장소를 Vercel 에 두 번 Import: **Root Directory `backend`** (FastAPI) 와 **`frontend`** (Vite)
- 백엔드 환경 변수: `SUPABASE_URL`, `CORS_ORIGINS`(프론트 주소) / 프론트 환경 변수: `VITE_SUPABASE_URL`, `VITE_SUPABASE_PUBLISHABLE_KEY`, `VITE_API_URL`(백엔드 주소)
- 프론트 주소를 Supabase Site URL·Redirect URLs 에 추가. Google/카카오 Redirect URI 는 Supabase Callback URL 그대로 (변경 없음)
