import { Icon } from '@iconify/react'
import { useAuth } from '../auth/context'
import { user as userIcon } from '../icons/doodle'

export function Header({ onLoginClick }: { onLoginClick: () => void }) {
  const { status, user, signOut } = useAuth()
  const avatar = user?.user_metadata?.avatar_url as string | undefined
  const label = user?.email ?? user?.phone ?? '내 계정'

  return (
    <header className="header">
      <a href="/" className="logo">AfterDerma</a>
      {status === 'signedIn' ? (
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
        <button type="button" className="pill" onClick={onLoginClick} disabled={status === 'loading'}>
          로그인
        </button>
      )}
    </header>
  )
}
