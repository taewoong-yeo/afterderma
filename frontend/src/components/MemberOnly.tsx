import { Icon } from '@iconify/react'
import { notebook } from '../icons/doodle'

export const DIARY_LOGIN_REASON = '예후 다이어리는 얼굴 사진과 시술 기록을 저장해서, 로그인한 회원만 쓸 수 있어요.'

/** 게스트가 회원 전용 화면(다이어리)에 들어왔을 때. 서버도 403 GUEST_ACCESS_DENIED 로 막는다. */
export function MemberOnly({ onLogin }: { onLogin: (reason?: string) => void }) {
  return (
    <main className="page">
      <section className="sheet-page center">
        <Icon icon={notebook} width={56} aria-hidden="true" />
        <h1 className="page-title">예후 다이어리는 로그인 후 쓸 수 있어요</h1>
        <p className="muted">
          시술 전후 사진과 D+28 정산 기록은 내 계정에만 안전하게 남겨요.
          게스트로 나눈 상담은 로그인해도 그대로 이어져요.
        </p>
        <button type="button" className="primary wide" onClick={() => onLogin(DIARY_LOGIN_REASON)}>
          로그인하고 다이어리 쓰기
        </button>
      </section>
    </main>
  )
}
