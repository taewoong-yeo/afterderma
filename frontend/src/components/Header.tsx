import { Icon } from '@iconify/react'
import { useAuth } from '../auth/context'
import { chat, notebook, user as userIcon } from '../icons/doodle'
import { navigate, useLocation } from '../lib/router'

export function Header({ onLoginClick }: { onLoginClick: () => void }) {
  const { status, user, isGuest, signOut } = useAuth()
  const { path } = useLocation()
  const avatar = user?.user_metadata?.avatar_url as string | undefined
  const meta = user?.user_metadata ?? {}
  // 카카오는 이메일 동의를 안 할 수도 있어서 이름/닉네임으로 대신 보여 준다.
  const label = (user?.email || meta.full_name || meta.name || meta.preferred_username || '내 계정') as string
  const member = status === 'signedIn' && !isGuest
  const onDiary = path.startsWith('/diary')

  const link = (to: string) => (e: React.MouseEvent) => {
    e.preventDefault()
    navigate(to)
  }

  return (
    <header className="header">
      <a href="/" className="logo" onClick={link('/')}>AfterDerma</a>
      <nav className="tabs" aria-label="주요 메뉴">
        <a href="/" className="tab" aria-current={!onDiary ? 'page' : undefined} onClick={link('/')}>
          <Icon icon={chat} width={20} aria-hidden="true" /> <span>상담</span>
        </a>
        <a href="/diary" className="tab" aria-current={onDiary ? 'page' : undefined} onClick={link('/diary')}>
          <Icon icon={notebook} width={20} aria-hidden="true" /> <span>다이어리</span>
        </a>
      </nav>
      {member ? (
        <div className="account">
          {avatar ? (
            <img src={avatar} alt="" className="avatar" referrerPolicy="no-referrer" />
          ) : (
            <Icon icon={userIcon} width={22} aria-hidden="true" />
          )}
          <span className="account-label">{label}</span>
          <button type="button" className="pill" onClick={signOut}>로그아웃</button>
        </div>
      ) : (
        <div className="account">
          {isGuest && <span className="guest-badge">게스트</span>}
          <button type="button" className="pill" onClick={onLoginClick} disabled={status === 'loading'}>
            로그인
          </button>
        </div>
      )}
    </header>
  )
}
