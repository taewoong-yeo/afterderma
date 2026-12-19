import { useCallback, useState } from 'react'
import { useAuth } from './auth/context'
import { Header } from './components/Header'
import { ChatArea } from './components/ChatArea'
import { LoginModal } from './components/LoginModal'

export default function App() {
  const { status, isGuest, enterGuest } = useAuth()
  const [reopened, setReopened] = useState(false)

  // 첫 진입(로그인 안 됨, 게스트 아님)이거나 헤더의 로그인 버튼을 누르면 모달을 연다.
  const showModal = status === 'signedOut' && (!isGuest || reopened)

  const close = useCallback(() => {
    enterGuest()
    setReopened(false)
  }, [enterGuest])

  return (
    <div className="app">
      <Header onLoginClick={() => setReopened(true)} />
      <ChatArea />
      {showModal && <LoginModal onClose={close} />}
    </div>
  )
}
