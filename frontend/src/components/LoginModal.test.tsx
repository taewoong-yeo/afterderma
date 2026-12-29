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

// 게스트 전환까지 확인하려고, enterGuest(익명 로그인)가 실제로 상태를 바꾸는 작은 Provider.
function StatefulAuth({ base }: { base: AuthState }) {
  const [isGuest, setIsGuest] = useState(false)
  const value: AuthState = {
    ...base,
    isGuest,
    status: isGuest ? 'signedIn' : 'signedOut',
    accessToken: isGuest ? 'guest-token' : null,
    enterGuest: async () => setIsGuest(true),
  }
  return (
    <AuthContext.Provider value={value}>
      <App />
    </AuthContext.Provider>
  )
}

describe('LoginModal', () => {
  it('세 가지 로그인 방법(Google, 카카오, 이메일)만 보여준다', () => {
    renderModal(fakeAuth())
    expect(screen.getByRole('dialog', { name: '로그인 또는 회원가입' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Google 계정으로 계속하기/ })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '카카오 로그인' })).toBeInTheDocument()
    expect(screen.getByRole('textbox', { name: '이메일 주소' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '계속' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Apple/ })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /휴대 전화/ })).not.toBeInTheDocument()
  })

  it('닫기(X)를 누르면 익명 로그인(게스트)이 되고, 헤더의 로그인으로 다시 열 수 있다', async () => {
    const user = userEvent.setup()
    render(<StatefulAuth base={fakeAuth()} />)

    expect(screen.getByRole('dialog')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: '닫고 게스트로 둘러보기' }))

    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(screen.getByText(/게스트 모드/)).toBeInTheDocument()
    expect(screen.getByText('게스트')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: '로그인' }))
    expect(screen.getByRole('dialog')).toBeInTheDocument()
    // 이미 게스트라서 닫기 버튼은 그냥 "닫기"
    await user.click(screen.getByRole('button', { name: '닫기' }))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('Google, 카카오 버튼은 각 provider 로 OAuth 를 시작한다', async () => {
    const user = userEvent.setup()
    const auth = fakeAuth()
    renderModal(auth)
    await user.click(screen.getByRole('button', { name: /Google 계정으로 계속하기/ }))
    await user.click(screen.getByRole('button', { name: '카카오 로그인' }))
    expect(auth.signInWithProvider).toHaveBeenNthCalledWith(1, 'google')
    expect(auth.signInWithProvider).toHaveBeenNthCalledWith(2, 'kakao')
  })

  it('이메일을 입력하고 계속을 누르면 "링크를 눌러 주세요" 단계로 넘어간다', async () => {
    const user = userEvent.setup()
    const auth = fakeAuth()
    renderModal(auth)

    await user.type(screen.getByRole('textbox', { name: '이메일 주소' }), 'me@example.com')
    await user.click(screen.getByRole('button', { name: '계속' }))

    expect(auth.sendEmailLink).toHaveBeenCalledWith('me@example.com')
    expect(
      await screen.findByRole('heading', { name: '메일함에서 로그인 링크를 눌러 주세요' }),
    ).toBeInTheDocument()
    expect(screen.getByText('me@example.com')).toBeInTheDocument()
    // 코드 입력은 기본으로 숨겨져 있다
    expect(screen.queryByRole('textbox', { name: '인증 코드' })).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: '메일 다시 보내기' }))
    expect(auth.sendEmailLink).toHaveBeenCalledTimes(2)
    expect(await screen.findByText('메일을 다시 보냈어요.')).toBeInTheDocument()
  })

  it('"코드를 받으셨나요?"를 누르면 코드로도 로그인할 수 있다', async () => {
    const user = userEvent.setup()
    const auth = fakeAuth()
    renderModal(auth)
    await user.type(screen.getByRole('textbox', { name: '이메일 주소' }), 'me@example.com')
    await user.click(screen.getByRole('button', { name: '계속' }))

    await user.click(await screen.findByRole('button', { name: /코드를 받으셨나요/ }))
    await user.type(screen.getByRole('textbox', { name: '인증 코드' }), '123456')
    await user.click(screen.getByRole('button', { name: '코드로 로그인' }))
    expect(auth.verifyEmailCode).toHaveBeenCalledWith('me@example.com', '123456')
  })

  it('잘못된 이메일은 요청하지 않고 안내한다', async () => {
    const user = userEvent.setup()
    const auth = fakeAuth()
    renderModal(auth)
    await user.type(screen.getByRole('textbox', { name: '이메일 주소' }), 'not-an-email')
    await user.click(screen.getByRole('button', { name: '계속' }))
    expect(auth.sendEmailLink).not.toHaveBeenCalled()
    expect(screen.getByRole('alert')).toHaveTextContent('이메일 주소를 다시 확인해 주세요')
  })

  it('켜지지 않은 로그인 방식은 친절한 한국어 오류를 보여준다', async () => {
    const user = userEvent.setup()
    const auth = fakeAuth({
      signInWithProvider: vi.fn().mockResolvedValue('이 로그인 방식은 아직 준비 중이에요.'),
    })
    renderModal(auth)
    await user.click(screen.getByRole('button', { name: '카카오 로그인' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('아직 준비 중')
  })

  it('메일 링크로 돌아왔을 때의 오류(redirectError)를 바로 보여준다', () => {
    renderModal(fakeAuth({ redirectError: '로그인 링크가 만료되었어요. 메일을 다시 받아 주세요.' }))
    expect(screen.getByRole('alert')).toHaveTextContent('로그인 링크가 만료')
  })

  it('Escape 키로도 닫힌다', async () => {
    const user = userEvent.setup()
    const { onClose } = renderModal(fakeAuth())
    await user.keyboard('{Escape}')
    expect(onClose).toHaveBeenCalled()
  })
})
