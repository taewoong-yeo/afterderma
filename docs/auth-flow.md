# 로그인 흐름 이해하기 (초보자용)

이 문서는 AfterDerma 의 로그인이 **누가, 무엇을, 어떤 순서로** 하는지 설명합니다.
코드를 읽기 전에 큰 그림을 먼저 잡는 용도입니다.

## 등장인물 세 명

| 이름 | 하는 일 | 코드 위치 |
| --- | --- | --- |
| **Supabase Auth** | 로그인 담당 서버. 회원 정보 저장, Google/카카오와 대화, 로그인 메일 발송, 로그인 증명서(토큰) 발급 | (Supabase 가 운영. 우리는 대시보드에서 설정만) |
| **프론트엔드** (React) | 화면. 버튼을 보여 주고, Supabase 에 "이 사람 로그인시켜 줘" 하고 부탁. 받은 토큰을 보관 | `frontend/src/auth/AuthProvider.tsx`, `frontend/src/components/LoginModal.tsx` |
| **백엔드** (FastAPI) | 우리 서버. 프론트가 보낸 토큰이 진짜인지 확인한 뒤에만 데이터를 줌 | `backend/app/auth.py`, `backend/app/main.py` |

핵심 아이디어: **비밀번호나 코드를 확인하는 일은 전부 Supabase 가 합니다.**
우리 백엔드는 "Supabase 가 발급한 토큰이 맞는지"만 확인하면 됩니다.

## 토큰(JWT)이 뭔가요?

로그인에 성공하면 Supabase 가 **access token** 이라는 긴 문자열을 줍니다. 형식은 JWT 이고, 세 부분이 점(`.`)으로 이어져 있습니다.

```
헤더.내용.서명
```

- **내용(payload)**: `sub`(사용자 id), `email`, `exp`(만료 시각), `aud`(누구를 위한 토큰인지 = `authenticated`), `iss`(발급자 = `https://<ref>.supabase.co/auth/v1`) 등
- **서명**: Supabase 만 가진 **개인키**로 찍은 도장. 내용을 한 글자라도 바꾸면 도장이 맞지 않습니다.

누구나 내용을 읽을 수는 있지만(암호화가 아님), **위조는 못 합니다.** 그래서 백엔드는 도장만 확인하면 됩니다.

## 0단계: 처음 들어왔을 때

1. `AuthProvider` 가 `supabase.auth.getSession()` 으로 "이미 로그인돼 있나?" 확인합니다.
   (Supabase JS 는 세션을 브라우저 localStorage 에 저장해 둡니다. 그래서 새로고침해도 로그인이 유지됩니다.)
2. 로그인 안 되어 있으면 → **로그인 모달**이 뜹니다. (`App.tsx` 의 `showModal`)
3. X 버튼(또는 Esc) → **게스트 모드**. 대화는 React state(메모리)에만 있어서, 새로고침하거나 페이지를 떠나면 사라집니다.
   일부러 localStorage/sessionStorage 에 저장하지 않습니다.
4. 헤더의 "로그인" 버튼을 누르면 모달이 다시 열립니다.

## 1단계 A: Google / 카카오로 로그인 (OAuth)

```
[브라우저]                [Supabase Auth]              [Google 또는 카카오]
   │ 1. 버튼 클릭               │                           │
   │── signInWithOAuth ───────▶│                           │
   │◀── 로그인 화면으로 이동하세요 ─│                           │
   │────────────────────── 2. 로그인 + 동의 화면 ─────────▶│
   │                           │◀── 3. 이 사람 맞아요 ──────│
   │◀── 4. 앱으로 돌아가세요(?code=...) ───│                 │
   │── 5. code 를 토큰으로 교환 ─▶│                           │
   │◀── access token ──────────│                           │
```

1. `signInWithOAuth({ provider: 'google' 또는 'kakao', options: { redirectTo: <우리 앱 주소> } })` 를 부르면 브라우저가 Google(또는 카카오) 로그인 화면으로 이동합니다.
   - 그 전에 `/auth/v1/settings` 를 조회해서 그 방식이 켜져 있는지 봅니다. 꺼져 있으면 이동하지 않고 "아직 준비 중" 안내를 띄웁니다.
2. 사용자가 로그인하고, 처음이면 "이 정보를 AfterDerma 에 제공할까요?" 동의 화면을 봅니다.
   - 카카오는 닉네임, 프로필 사진, 이메일(선택)을 요청합니다. 사용자가 이메일 체크를 끌 수도 있어서, 헤더는 이메일이 없으면 닉네임을 보여 줍니다.
3. Google/카카오는 결과를 **Supabase 의 콜백 주소**(`https://<ref>.supabase.co/auth/v1/callback`)로 보냅니다.
   그래서 Google Cloud Console 의 "Authorized redirect URI" 와 카카오의 "카카오 로그인 리다이렉트 URI" 에는 우리 앱이 아니라 **이 Supabase 주소**를 넣습니다.
4. Supabase 는 회원이 없으면 **새로 만들고**(= 회원가입), 있으면 그대로 로그인시킨 뒤, 우리 앱 주소로 `?code=...` 를 붙여 돌려보냅니다.
   이때 돌아갈 주소가 Supabase 의 **Redirect URLs** 목록에 없으면 Site URL 로 보내집니다.
5. Supabase JS 가 주소의 `code` 를 자동으로 토큰으로 바꿉니다 (PKCE 방식, `flowType: 'pkce'`, `detectSessionInUrl: true`).
   끝나면 `onAuthStateChange` 가 불리고, 주소창의 `?code=` 를 지운 뒤 화면이 로그인 상태로 바뀝니다.

## 1단계 B: 이메일로 로그인 (기본: 로그인 링크)

1. 이메일을 입력하고 "계속" → `signInWithOtp({ email, options: { emailRedirectTo: <우리 앱 주소> } })`
   - Supabase 가 그 주소로 **로그인 링크**가 든 메일을 보냅니다. 처음 보는 이메일이면 회원도 함께 만듭니다.
2. 화면이 "메일함에서 로그인 링크를 눌러 주세요" 단계로 바뀝니다. 여기서 "메일 다시 보내기" 도 할 수 있습니다.
3. 사용자가 메일의 링크를 누르면 Supabase 가 링크를 확인하고, 우리 앱 주소로 `?code=...` 를 붙여 돌려보냅니다.
4. 그다음은 OAuth 의 5번과 똑같습니다. Supabase JS 가 `code` 를 토큰으로 바꾸고 로그인이 끝납니다.
   - PKCE 방식은 "메일을 요청한 브라우저"에 저장해 둔 비밀값(code verifier)이 있어야 교환됩니다.
     그래서 **링크는 같은 브라우저에서** 열어야 합니다. 다른 곳에서 열면 오류 안내가 나옵니다.
   - 링크가 만료됐거나 잘못되면 Supabase 가 `?error_description=...` 를 붙여 돌려보내고, 앱은 그걸 읽어 모달에 한국어로 보여 줍니다.

**보조 경로: 코드로 로그인** (자체 SMTP 를 연결하고 템플릿에 `{{ .Token }}` 을 넣은 경우에만)

- 같은 단계의 "코드를 받으셨나요? 코드로 로그인하기" 를 누르면 코드 입력칸이 나옵니다.
- 코드를 넣으면 `verifyOtp({ email, token, type: 'email' })` 로 바로 로그인합니다. 링크와 달리 다른 기기에서 메일을 봐도 됩니다.
- 무료 플랜 기본 메일에는 코드가 없어서, 그 전까지는 링크만 쓰면 됩니다.

> 기본 메일 발송기는 Supabase 조직 팀원 이메일에만, 시간당 약 2통만 보냅니다. 출시 전에 자체 SMTP(예: Resend)를 연결하세요. (README 3-4 참고)

## 2단계: 로그인 후 - 백엔드에 "나 누구야?" 물어보기

로그인이 끝나면 프론트엔드는 바로 백엔드의 `/api/v1/auth/me` 를 부릅니다 (`frontend/src/lib/api.ts`).

```
GET http://localhost:8000/api/v1/auth/me
Authorization: Bearer <access token>
```

백엔드(`backend/app/auth.py`)는 이렇게 확인합니다.

1. `Authorization` 헤더가 없으면 → **401** (로그인 필요)
2. 토큰 헤더의 `alg`(서명 방식)를 봅니다.
   - `ES256` / `RS256` (권장, 비대칭 키): Supabase 의 **공개키 목록(JWKS)** 을
     `https://<ref>.supabase.co/auth/v1/.well-known/jwks.json` 에서 받아 와서 서명을 확인합니다.
     공개키는 "도장이 진짜인지 확인만 할 수 있는 열쇠"라서 공개돼 있어도 안전합니다. 받아 온 키는 10분간 메모리에 캐시합니다.
   - `HS256` (예전 방식): `.env` 의 `SUPABASE_JWT_SECRET` 이 있을 때만 그 비밀값으로 확인합니다.
3. 서명 말고도 `exp`(만료 안 됐는지), `aud == "authenticated"`, `iss == <SUPABASE_URL>/auth/v1` 를 확인합니다.
4. 하나라도 틀리면 → **401**. 모두 맞으면 토큰 안의 `sub`(사용자 id), `email` 을 돌려줍니다.

이 방식의 장점: 요청마다 Supabase 에 물어볼 필요 없이 **우리 서버 혼자서** 빠르게 확인할 수 있습니다.

프론트는 `/me` 응답을 받으면 화면 아래에 "로그인되었어요. 서버 확인 완료." 라고 보여 줍니다. 백엔드가 꺼져 있거나 CORS 설정이 틀리면 "확인에 실패했어요" 가 나옵니다.

### CORS 는 뭔가요?

브라우저는 보안 때문에 `localhost:5173`(프론트)에서 `localhost:8000`(백엔드)으로 요청할 때 "백엔드가 허락했나?"를 먼저 확인합니다.
백엔드의 `CORS_ORIGINS` 에 프론트 주소가 있어야 허락됩니다. 배포하면 Vercel 주소를 추가해야 합니다.

## 3단계: 로그아웃

헤더의 "로그아웃" → `supabase.auth.signOut()` → 브라우저에 저장된 세션 삭제 → 다시 로그인 모달이 뜹니다.

## 환경 변수 한눈에 보기

| 변수 | 누가 쓰나 | 어디서 가져오나 | 공개돼도 되나 |
| --- | --- | --- | --- |
| `VITE_SUPABASE_URL` | 프론트 | Supabase > Project Settings > API Keys | 예 |
| `VITE_SUPABASE_PUBLISHABLE_KEY` | 프론트 | 같은 화면의 Publishable key (`sb_publishable_...`) | 예 (브라우저용 공개 키) |
| `VITE_API_URL` | 프론트 | 우리 백엔드 주소 | 예 |
| `SUPABASE_URL` | 백엔드 | 프론트와 같은 값. JWKS 주소와 `iss` 확인에 사용 | 예 |
| `SUPABASE_JWT_SECRET` | 백엔드 | (예전 방식만) JWT Keys > Legacy JWT secret | **아니요. 절대 공개 금지** |
| `CORS_ORIGINS` | 백엔드 | 프론트 주소들 | 예 |

`VITE_` 로 시작하는 변수는 빌드할 때 프론트 코드에 그대로 들어가서 **누구나 볼 수 있습니다.** 그래서 비밀 값은 절대 `VITE_` 변수에 넣지 않습니다.

## 오류가 나면

| 화면 문구 | 원인 | 해결 |
| --- | --- | --- |
| "로그인 서버 설정이 아직 끝나지 않았어요" | `frontend/.env` 가 비어 있음 | `.env` 채우고 `npm run dev` 다시 실행 |
| "이 로그인 방식은 아직 준비 중이에요" | 대시보드에서 해당 Provider 가 꺼져 있음 | Sign In / Providers 에서 Enable |
| 카카오 화면에 `KOE006`, `KOE205` 등 | 카카오 앱 설정 문제 | README 3-3 의 오류 표 참고 |
| "로그인 링크는 메일을 요청한 같은 브라우저에서 열어 주세요" | 다른 브라우저/기기에서 링크를 엶 | 메일을 요청한 브라우저에서 다시 열기, 또는 메일 다시 받기 |
| "링크나 코드가 만료되었거나 맞지 않아요" | 오래된 링크/코드 | "메일 다시 보내기" |
| 메일이 안 옴 | 기본 발송기는 조직 팀원 이메일에만, 시간당 약 2통 | 팀원 이메일로 테스트하거나 자체 SMTP 연결 |
| Google 화면에서 `redirect_uri_mismatch` | Google Console 의 redirect URI 가 틀림 | `https://<ref>.supabase.co/auth/v1/callback` 정확히 입력 |
| 로그인 후 엉뚱한 주소로 감 | Redirect URLs 에 앱 주소가 없음 | URL Configuration 에 추가 |
| "서버 확인(/auth/me)에 실패했어요" | 백엔드 꺼짐, CORS, `SUPABASE_URL` 불일치 | 백엔드 실행/로그 확인 |
