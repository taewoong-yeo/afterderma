import { useCallback, useState } from 'react'
import { useAuth } from './auth/context'
import { Header } from './components/Header'
import { ChatArea } from './components/ChatArea'
import { LoginModal } from './components/LoginModal'
import { MemberOnly } from './components/MemberOnly'
import { DiaryListPage } from './diary/DiaryListPage'
import { DiaryNewPage } from './diary/DiaryNewPage'
import { DiaryDetailPage } from './diary/DiaryDetailPage'
import { CheckupPage } from './diary/CheckupPage'
import { matchRoute, navigate, useLocation } from './lib/router'

export default function App() {
  const { status, isGuest, enterGuest } = useAuth()
  const { path } = useLocation()
  const route = matchRoute(path)
  // 첫 진입에 뜬 모달을 닫았는지 / 헤더·다이어리에서 다시 열었는지(열린 이유 문구)
  const [dismissed, setDismissed] = useState(false)
  const [reopened, setReopened] = useState<string | null>(null)

  const showModal = (status === 'signedOut' && !dismissed) || reopened !== null

  const close = useCallback(() => {
    // 처음 뜬 모달을 닫으면 게스트(익명 로그인)로 시작한다. 이미 게스트면 그냥 닫는다.
    if (status === 'signedOut') void enterGuest()
    setDismissed(true)
    setReopened(null)
  }, [enterGuest, status])

  const openLogin = useCallback((reason?: string) => setReopened(reason ?? ''), [])

  const memberOnly = route.name !== 'chat' && route.name !== 'not-found'
  const canUseMemberPages = status === 'signedIn' && !isGuest

  let page
  if (memberOnly && !canUseMemberPages) {
    page = status === 'loading' ? <main className="page" /> : <MemberOnly onLogin={openLogin} />
  } else if (route.name === 'diaries') page = <DiaryListPage />
  else if (route.name === 'diary-new') page = <DiaryNewPage />
  else if (route.name === 'diary') page = <DiaryDetailPage id={route.id} />
  else if (route.name === 'checkup') page = <CheckupPage id={route.id} day={route.day as 0 | 1 | 4 | 28} />
  else if (route.name === 'not-found') {
    page = (
      <main className="page">
        <section className="sheet-page">
          <h1 className="page-title">페이지를 찾을 수 없어요</h1>
          <button type="button" className="secondary" onClick={() => navigate('/')}>처음으로</button>
        </section>
      </main>
    )
  } else page = <ChatArea onLoginRequest={openLogin} />

  return (
    <div className="app">
      <Header onLoginClick={() => openLogin()} />
      {page}
      {showModal && <LoginModal onClose={close} reason={reopened || undefined} />}
    </div>
  )
}
