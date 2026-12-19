import { Icon } from '@iconify/react'
import { useAuth } from '../auth/context'
import { user as userIcon } from '../icons/doodle'

export function Header({ onLoginClick }: { onLoginClick: () => void }) {
  const { status, user, signOut } = useAuth()
  const avatar = user?.user_metadata?.avatar_url as string | undefined
  const meta = user?.user_metadata ?? {}
  // 카카오는 이메일 동의를 안 할 수도 있어서 이름/닉네임으로 대신 보여 준다.
  const label = (user?.email || meta.full_name || meta.name || meta.preferred_username || '내 계정') as string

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
