# Vercel 배포 가이드 (처음 하는 사람용)

이 문서대로 하면 `https://<이름>.vercel.app` 주소로 누구나 앱을 열 수 있습니다.
도메인 구입은 필요 없습니다. Vercel CLI 도 쓰지 않고 **웹 대시보드에서 클릭만으로** 진행합니다.

## 0. 전체 그림

같은 GitHub 저장소(`afterderma`)를 Vercel 에 **두 번** 가져와서(Import) 프로젝트 두 개를 만듭니다.

| Vercel 프로젝트 | Root Directory | 하는 일 | 주소 예시 |
| --- | --- | --- | --- |
| `afterderma-api` | `backend` | FastAPI (`/health`, `/api/v1/...`) | `https://afterderma-api.vercel.app` |
| `afterderma` | `frontend` | React 화면 (로그인 모달) | `https://afterderma.vercel.app` |

순서가 중요합니다. 서로의 주소가 필요하기 때문입니다.

1. 백엔드를 먼저 배포해서 **백엔드 주소**를 얻습니다.
2. 프론트엔드를 배포할 때 그 주소를 `VITE_API_URL` 에 넣습니다. 그러면 **프론트 주소**가 생깁니다.
3. 프론트 주소를 백엔드 `CORS_ORIGINS` 에 넣고 백엔드를 다시 배포합니다.
4. 프론트 주소를 Supabase 로그인 설정에 넣습니다.

> 왜 프로젝트가 두 개인가요? Vercel 공식 문서의 모노레포(한 저장소에 여러 앱) 방식이
> "폴더마다 프로젝트를 하나씩 만든다" 입니다. 설정이 섞이지 않아서 처음 하기에 가장 단순합니다.
> 한 번 연결해 두면 `main` 에 머지될 때마다 두 프로젝트가 **자동으로 다시 배포**됩니다.

준비물: GitHub 계정(저장소 접근 권한), Supabase 대시보드 접속, 아래 두 값

- **Supabase Project URL**: Supabase > Project Settings > API Keys (또는 상단 **Connect** 버튼) 의 `https://<프로젝트-ref>.supabase.co`
- **Supabase Publishable key**: 같은 화면의 `sb_publishable_...` (없으면 Legacy 탭의 `anon` key)

두 값은 **공개 값**입니다. 브라우저에 그대로 보이는 값이라 Vercel 에 넣어도, 다른 사람이 봐도 괜찮습니다.
반대로 `sb_secret_...`, `service_role` 키는 **어디에도 넣지 않습니다** (이 앱은 아직 필요 없음).

---

## 1. Vercel 가입과 GitHub 연결

1. https://vercel.com/signup 에서 **Continue with GitHub** 로 가입합니다. 플랜은 **Hobby**(무료)를 고릅니다.
2. https://vercel.com/new 로 갑니다. **Import Git Repository** 상자가 보입니다.
3. 목록에 `afterderma` 가 없으면:
   - **Install** 또는 **Adjust GitHub App Permissions →** 를 누릅니다.
   - GitHub 화면에서 계정을 고르고, **Only select repositories** > `afterderma` 를 고른 뒤 **Install**(또는 **Save**) 을 누릅니다.
   - Vercel 화면으로 돌아오면 목록에 `afterderma` 가 보입니다.

## 2. 백엔드 프로젝트 만들기 (`backend`)

1. https://vercel.com/new 에서 `afterderma` 옆의 **Import** 를 누릅니다.
2. **Configure Project** 화면에서:
   - **Project Name**: `afterderma-api` (이 이름이 주소가 됩니다: `afterderma-api.vercel.app`)
   - **Root Directory**: 옆의 **Edit** > `backend` 폴더 선택 > **Continue**
   - **Framework Preset**: `FastAPI` 로 자동 선택됩니다. 다르게 나오면 목록에서 `FastAPI` 를 고릅니다.
   - **Build and Output Settings**: 건드리지 않습니다.
3. **Environment Variables** 를 펼치고 아래를 하나씩 넣습니다 (Key 칸, Value 칸 입력 후 **Add**).

   | Key | Value | 비밀인가요? |
   | --- | --- | --- |
   | `SUPABASE_URL` | `https://<프로젝트-ref>.supabase.co` | 아니요 (공개 값) |
   | `SUPABASE_PUBLISHABLE_KEY` | `sb_publishable_...` (프론트와 같은 공개 키) | 아니요 (공개 키) |
   | `SUPABASE_SECRET_KEY` | `sb_secret_...` (Supabase > Project Settings > API Keys > **Secret keys**. 없으면 Legacy 탭의 `service_role`) | 🔒 **예 (비밀)** |
   | `CORS_ORIGINS` | `http://localhost:5173` (지금은 임시. 5단계에서 프론트 주소로 바꿉니다) | 아니요 |

   - `SUPABASE_PUBLISHABLE_KEY`: 백엔드가 **사용자 토큰으로** DB 를 부를 때(RLS 적용) 함께 보내는 공개 키입니다.
   - `SUPABASE_SECRET_KEY`: RLS 를 건너뛰는 열쇠라서 **사진 업로드(Storage)와 Vision 판독 저장**처럼 "서버만 쓰는" 곳에만 씁니다.
     Vercel 에 넣을 때 **Sensitive** 를 켜 두세요(값을 다시 볼 수 없게). 이 값은 깃에 절대 올리지 않습니다.
     없으면 사진 업로드가 "서버 저장소 설정(SUPABASE_SECRET_KEY)이 아직 없어요" 오류로 막히고, 나머지 기능은 동작합니다.
   - 예전 이름 `SUPABASE_SERVICE_ROLE_KEY` 로 넣어도 같은 값으로 읽습니다.

   - `SUPABASE_JWT_SECRET` 은 **넣지 않습니다.** Supabase 가 예전 방식(HS256)만 쓰는 프로젝트일 때만 필요하고, 그 값은 **비밀**입니다.
     (확인: Supabase > Project Settings > JWT Keys 에서 현재 키가 ECC/RSA 같은 비대칭 키면 필요 없음)
4. **Deploy** 를 누릅니다. 1~2분 뒤 "Congratulations" 화면이 나오면 성공입니다.
5. **Continue to Dashboard** > 프로젝트 화면 위쪽 **Domains** 에 있는 주소를 복사합니다. 예: `https://afterderma-api.vercel.app`
   - 이름이 이미 쓰이고 있으면 `afterderma-api-xxxx.vercel.app` 처럼 뒤에 글자가 붙을 수 있습니다. **화면에 보이는 주소가 정답**입니다.
6. 확인: 브라우저에서 `https://<백엔드-주소>/health` 를 열어 `{"status":"ok"}` 가 보이면 정상입니다.
   `https://<백엔드-주소>/docs` 에서는 API 문서(Swagger)가 보입니다. (주소 맨 뒤 `/` 만 열면 `Not Found` 가 정상입니다.)

## 3. 프론트엔드 프로젝트 만들기 (`frontend`)

같은 저장소를 한 번 더 가져옵니다.

1. 다시 https://vercel.com/new > `afterderma` 옆 **Import**
2. **Configure Project**:
   - **Project Name**: `afterderma` (주소: `afterderma.vercel.app`)
   - **Root Directory**: **Edit** > `frontend` > **Continue**
   - **Framework Preset**: `Vite` 로 자동 선택됩니다.
   - **Build and Output Settings**: 그대로 둡니다 (Build Command `npm run build`, Output Directory `dist` 가 자동).
3. **Environment Variables**:

   | Key | Value | 비밀인가요? |
   | --- | --- | --- |
   | `VITE_SUPABASE_URL` | `https://<프로젝트-ref>.supabase.co` | 아니요 (공개 값) |
   | `VITE_SUPABASE_PUBLISHABLE_KEY` | `sb_publishable_...` | 아니요 (공개 키) |
   | `VITE_API_URL` | 2단계에서 복사한 백엔드 주소. 예: `https://afterderma-api.vercel.app` | 아니요 |

   - `VITE_` 로 시작하는 값은 **빌드할 때 화면 코드 안에 그대로 들어가서** 누구나 볼 수 있습니다. 그래서 여기에는 공개 값만 넣습니다.
   - `VITE_API_URL` 끝에 `/` 는 붙이지 않아도 됩니다 (붙어 있어도 코드가 떼어 냅니다).
   - `VITE_API_URL` 을 빠뜨리면 로그인 후 "서버 확인(/auth/me)에 실패했어요." 가 보입니다. 배포 환경에서는 localhost 로 대신 연결하지 않습니다.
4. **Deploy** 를 누릅니다.
5. 프로젝트 화면의 **Domains** 주소를 복사합니다. 예: `https://afterderma.vercel.app` ← 이것이 **프론트 주소**입니다.

> 참고: Node.js 버전은 Vercel 기본값(24.x)이면 됩니다. 빌드가 이상하면 Settings > Build and Deployment > **Node.js Version** 이 `24.x` 인지 확인하세요 (CI 와 같은 버전).

## 4. 프론트 주소를 백엔드 CORS 에 넣고 다시 배포

브라우저는 "허락된 주소에서 온 요청"만 백엔드 응답을 읽게 합니다(CORS). 프론트 주소를 허락 목록에 넣어야 합니다.

1. Vercel 대시보드 > `afterderma-api` 프로젝트 > **Settings** > **Environment Variables**
2. `CORS_ORIGINS` 줄 오른쪽 **⋯** > **Edit** > Value 를 아래처럼 바꾸고 **Save**
   ```
   https://afterderma.vercel.app,http://localhost:5173
   ```
   (쉼표로 구분, 공백 없이. 프론트 주소는 3단계에서 복사한 실제 주소로)
3. 환경 변수는 **다시 배포해야 적용**됩니다. **Deployments** 탭 > 맨 위 배포의 **⋯** > **Redeploy** > **Redeploy**
4. 프론트의 `VITE_...` 값을 나중에 바꿀 때도 똑같이 프론트 프로젝트에서 **Redeploy** 해야 반영됩니다.

## 5. Supabase 로그인 설정에 프론트 주소 넣기

Supabase > **Authentication** > **URL Configuration**

1. **Site URL**: `https://afterderma.vercel.app` 로 바꾸고 **Save**
   - Site URL 은 "돌아갈 주소가 허락 목록에 없을 때 쓰는 기본 주소" 이고, 메일 템플릿에도 쓰입니다. 실제 서비스 주소로 두는 것이 맞습니다.
   - 로컬 개발은 그대로 됩니다. 앱이 로그인할 때 "지금 열려 있는 주소로 돌려보내 줘" 라고 요청하는데,
     아래 Redirect URLs 에 `http://localhost:5173/**` 가 남아 있으면 로컬로 돌아옵니다.
2. **Redirect URLs** > **Add URL** 로 아래가 모두 있는지 확인합니다.
   - `http://localhost:5173/**` (로컬 개발, 원래 있던 것)
   - `https://afterderma.vercel.app/**` (방금 만든 프론트 주소)
   - (선택, 7단계 참고) `https://*-<vercel-계정-slug>.vercel.app/**` (미리보기 배포용)
3. **Google / 카카오 쪽 Redirect URI 는 바꾸지 않습니다.**
   - Google 의 *Authorized redirect URIs* 와 카카오의 *카카오 로그인 리다이렉트 URI* 에는 이미
     Supabase Callback URL `https://<프로젝트-ref>.supabase.co/auth/v1/callback` 이 들어 있습니다.
     로그인 순서가 `우리 앱 → Supabase → Google/카카오 → Supabase(callback) → 우리 앱` 이라서,
     Google/카카오는 **Supabase 주소로만** 돌려보냅니다. 우리 앱 주소가 바뀌어도 이 값은 그대로입니다
     (Supabase 공식 Google/Kakao 문서 기준). 마지막 "Supabase → 우리 앱" 단계만 위 Redirect URLs 로 허락합니다.
   - Google 의 *Authorized JavaScript origins* 는 선택입니다. 이 앱은 Google 자바스크립트 SDK 를 쓰지 않고 위의 이동(redirect) 방식이라
     꼭 필요하지는 않지만, Supabase 문서가 앱 주소를 넣으라고 권장하므로 `https://afterderma.vercel.app` 을 추가해 두어도 됩니다 (해 없음).
   - 카카오의 *앱 대표 도메인*(앱 설정 > 일반) 도 로그인 동작과는 관계없습니다. 원하면 Vercel 주소로 바꿔 둡니다.

## 6. 동작 확인

1. `https://afterderma.vercel.app` 을 엽니다. 로그인 모달이 보이면 화면 배포 성공.
2. `https://afterderma.vercel.app/아무-경로` 를 열어도 404 가 아니라 같은 앱이 떠야 합니다 (`frontend/vercel.json` 의 SPA 설정).
3. **둘러보기(게스트)** 는 로그인 없이 바로 됩니다.
4. **Google / 카카오 / 이메일 링크** 로 로그인 → 다시 `afterderma.vercel.app` 으로 돌아와 헤더에 이메일(또는 닉네임)이 보이면 Supabase 와 백엔드(`/api/v1/auth/me`)까지 모두 정상입니다.

문제가 생기면

| 증상 | 원인 / 해결 |
| --- | --- |
| 로그인 후 `localhost:5173` 으로 돌아감 | Supabase Site URL 이 아직 localhost 이고, Redirect URLs 에 Vercel 주소가 없음 → 5단계 |
| 로그인은 되는데 "서버 확인(/auth/me)에 실패했어요." | ① 프론트 `VITE_API_URL` 이 비었거나 틀림 → 고치고 프론트 Redeploy ② 백엔드 `CORS_ORIGINS` 에 프론트 주소가 없음 → 4단계 후 백엔드 Redeploy. 브라우저 F12 > Console 에 `CORS` 글자가 보이면 ② 입니다 |
| `/health` 가 500 오류 | 백엔드 프로젝트 > **Logs** 탭에서 오류를 확인. Root Directory 가 `backend` 인지 확인 |
| 채팅/다이어리가 500 이고 문구에 "서버 설정이 잘못됐어요: SUPABASE_PUBLISHABLE_KEY 값이 Supabase 에서 거절됐습니다" | 백엔드 `SUPABASE_PUBLISHABLE_KEY` 값이 틀림 (따옴표·다른 프로젝트 키·오타). 프론트 `VITE_SUPABASE_PUBLISHABLE_KEY` 와 **같은 값**을 넣고 Redeploy. `https://<백엔드-주소>/health/supabase` 에서 각 키가 `"status": "ok"` 인지 확인 (키 값은 보여 주지 않음) |
| 백엔드 `/api/v1/auth/me` 가 "SUPABASE_URL 이 설정되지 않았습니다" | 백엔드 환경 변수 `SUPABASE_URL` 추가 후 Redeploy |
| "아직 준비 중이에요" | 해당 로그인 방식이 Supabase 에서 꺼져 있음 (README 3장 참고) |

## 7. 미리보기(Preview) 배포와 로그인

- `main` 이 아닌 브랜치에 push 하거나 PR 을 열면, Vercel 이 **미리보기 주소**를 따로 만들어 PR 에 댓글로 달아 줍니다.
  - 커밋별: `afterderma-<랜덤9자>-<계정-slug>.vercel.app`
  - 브랜치별: `afterderma-git-<브랜치이름>-<계정-slug>.vercel.app`
  - `<계정-slug>` 는 Vercel 개인 계정/팀의 slug 입니다 (예: `myname-projects`). 미리보기 주소 끝부분을 보면 알 수 있습니다.
- 미리보기 주소는 기본적으로 **Vercel 로그인한 본인만** 열리도록 보호될 수 있습니다 (Settings > Deployment Protection). 남에게 보여 줄 것은 production 주소를 쓰세요.
- 미리보기 화면도 백엔드는 `VITE_API_URL` 의 **production 백엔드**를 부릅니다 (환경 변수를 Production·Preview 모두에 넣었으므로).
- 미리보기에서도 로그인까지 시험하려면 두 가지를 추가합니다. 안 하면 미리보기에서 로그인 시 **production 주소(Site URL)로 돌아갑니다.**
  1. Supabase Redirect URLs 에 `https://*-<계정-slug>.vercel.app/**` 추가 (Supabase 공식 문서의 Vercel 예시와 같은 모양)
  2. 백엔드 `afterderma-api` 환경 변수에 `CORS_ORIGIN_REGEX` 추가 후 Redeploy. 값 예시 (`.` 앞의 `\` 까지 그대로):
     ```
     ^https://afterderma-[a-z0-9-]+-<계정-slug>\.vercel\.app$
     ```
- 미리보기용 허락은 "내 계정의 모든 vercel.app 미리보기" 를 허락하는 것이라 범위가 넓습니다. 필요 없으면 넣지 않아도 됩니다.

## 8. 이후에는

- `main` 에 머지 → 두 프로젝트가 자동으로 production 배포됩니다. 별도로 누를 것은 없습니다.
- 커스텀 도메인을 사게 되면: 프로젝트 > Settings > Domains 에서 추가하고, 4·5단계의 주소를 새 도메인으로 한 번 더 바꿉니다.

## 참고한 공식 문서 (2026-12 확인)

- Vercel FastAPI: https://vercel.com/docs/frameworks/backend/fastapi (진입점 `app`, `pyproject.toml` + `uv.lock` 지원, `vercel.json` 불필요)
- Vercel Python 런타임: https://vercel.com/docs/functions/runtimes/python (지원 버전 3.12~, `.python-version` 으로 지정)
- Vercel Vite: https://vercel.com/docs/frameworks/frontend/vite (SPA rewrite 설정)
- Vercel 모노레포: https://vercel.com/docs/monorepos (폴더마다 프로젝트 하나)
- Vercel 생성 주소: https://vercel.com/docs/deployments/generated-urls
- Supabase Redirect URLs: https://supabase.com/docs/guides/auth/redirect-urls
- Supabase Google / Kakao: https://supabase.com/docs/guides/auth/social-login/auth-google , https://supabase.com/docs/guides/auth/social-login/auth-kakao

## 이 저장소에서 배포를 위해 해 둔 것

| 파일 | 내용 |
| --- | --- |
| `frontend/vercel.json` | 모든 경로를 `index.html` 로 보내는 SPA rewrite (실제 파일 `assets/...` 은 그대로 제공됨) |
| `frontend/src/lib/api.ts` | `VITE_API_URL` 사용. 값이 없을 때 localhost 로 대신 연결하는 것은 `npm run dev` 에서만 |
| `backend/pyproject.toml` | `[tool.vercel] entrypoint = "app.main:app"` (Vercel 이 FastAPI 앱 위치를 찾도록) |
| `backend/.python-version` | `3.12` (Vercel 이 지원하는 버전. 로컬 `uv sync` 도 같은 버전을 자동 설치) |
| `backend/app/config.py` | `CORS_ORIGINS`(쉼표 구분, 끝 `/` 자동 제거), 선택 `CORS_ORIGIN_REGEX` |
