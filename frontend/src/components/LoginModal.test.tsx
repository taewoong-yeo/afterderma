import { useState } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import App from '../App'
import { AuthContext, type AuthState } from '../auth/context'
import { fakeAuth, withAuth } from '../test/fakeAuth'
import { LoginModal } from './LoginModal'

function renderModal(auth: AuthState, onClose = vi.fn()) {
  render(<LoginModal onClose={onClose} />, { wrapper: withAuth(auth) })
  return { onClose }
}

// 게스트 전환까지 확인하려고, enterGuest 가 실제로 상태를 바꾸는 작은 Provider.
function StatefulAuth({ base }: { base: AuthState }) {
  const [isGuest, setIsGuest] = useState(false)
  const value = { ...base, isGuest, enterGuest: () => setIsGuest(true) }
  return (
    <AuthContext.Provider value={value}>
      <App />
    </AuthContext.Provider>
  )
}

describe('LoginModal', () => {
  it('네 가지 로그인 방법을 보여준다', () => {
    renderModal(fakeAuth())
    expect(screen.getByRole('dialog', { name: '로그인 또는 회원가입' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Google 계정으로 계속하기/ })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Apple로 계속하기/ })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /휴대 전화 번호로 계속하기/ })).toBeInTheDocument()
    expect(screen.getByRole('textbox', { name: '이메일 주소' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '계속' })).toBeInTheDocument()
  })

  it('닫기(X)를 누르면 게스트 모드가 되고, 헤더의 로그인으로 다시 열 수 있다', async () => {
    const user = userEvent.setup()
    render(<StatefulAuth base={fakeAuth()} />)

    expect(screen.getByRole('dialog')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: '닫고 게스트로 둘러보기' }))

    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(screen.getByText(/게스트 모드/)).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: '로그인' }))
    expect(screen.getByRole('dialog')).toBeInTheDocument()
  })

  it('이메일을 입력하고 계속을 누르면 코드 입력 단계로 넘어가고, 코드를 검증한다', async () => {
    const user = userEvent.setup()
    const auth = fakeAuth()
    renderModal(auth)

    await user.type(screen.getByRole('textbox', { name: '이메일 주소' }), 'me@example.com')
    await user.click(screen.getByRole('button', { name: '계속' }))

    expect(auth.sendEmailCode).toHaveBeenCalledWith('me@example.com')
    expect(await screen.findByRole('heading', { name: '메일함을 확인해 주세요' })).toBeInTheDocument()

    await user.type(screen.getByRole('textbox', { name: '인증 코드' }), '123456')
    await user.click(screen.getByRole('button', { name: '확인' }))
    expect(auth.verifyEmailCode).toHaveBeenCalledWith('me@example.com', '123456')
  })

  it('잘못된 이메일은 요청하지 않고 안내한다', async () => {
    const user = userEvent.setup()
    const auth = fakeAuth()
    renderModal(auth)
    await user.type(screen.getByRole('textbox', { name: '이메일 주소' }), 'not-an-email')
    await user.click(screen.getByRole('button', { name: '계속' }))
    expect(auth.sendEmailCode).not.toHaveBeenCalled()
    expect(screen.getByRole('alert')).toHaveTextContent('이메일 주소를 다시 확인해 주세요')
  })

  it('켜지지 않은 로그인 방식은 친절한 한국어 오류를 보여준다', async () => {
    const user = userEvent.setup()
    const auth = fakeAuth({
      signInWithProvider: vi.fn().mockResolvedValue('이 로그인 방식은 아직 준비 중이에요.'),
    })
    renderModal(auth)
    await user.click(screen.getByRole('button', { name: /Apple로 계속하기/ }))
    expect(auth.signInWithProvider).toHaveBeenCalledWith('apple')
    expect(await screen.findByRole('alert')).toHaveTextContent('아직 준비 중')
  })

  it('휴대 전화 번호는 +82 형식으로 바꿔 코드를 요청하고 6자리 코드를 검증한다', async () => {
    const user = userEvent.setup()
    const auth = fakeAuth()
    renderModal(auth)
    await user.click(screen.getByRole('button', { name: /휴대 전화 번호로 계속하기/ }))
    await user.type(screen.getByRole('textbox', { name: '휴대 전화 번호' }), '010-1234-5678')
    await user.click(screen.getByRole('button', { name: '인증 코드 받기' }))
    expect(auth.sendPhoneCode).toHaveBeenCalledWith('+821012345678')

    await user.type(await screen.findByRole('textbox', { name: '인증 코드' }), '654321')
    await user.click(screen.getByRole('button', { name: '확인' }))
    expect(auth.verifyPhoneCode).toHaveBeenCalledWith('+821012345678', '654321')
  })

  it('Escape 키로도 닫힌다', async () => {
    const user = userEvent.setup()
    const { onClose } = renderModal(fakeAuth())
    await user.keyboard('{Escape}')
    expect(onClose).toHaveBeenCalled()
  })
})
