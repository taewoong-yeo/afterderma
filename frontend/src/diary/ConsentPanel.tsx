import { useState } from 'react'
import { Icon } from '@iconify/react'
import { useAuth } from '../auth/context'
import { api, ApiError } from '../lib/api'
import { shieldCheck } from '../icons/doodle'

/**
 * 첫 얼굴 사진 전에 받는 "별도" 동의 (개인정보보호법 제23조: 민감정보는 다른 동의와 따로 받아야 함).
 * 두 항목을 하나로 묶지 않고 각각 체크하게 한다. 서버는 둘 다 최신 기록이 동의여야 사진을 받는다.
 * 문구는 초안이며, 출시 전 개인정보 처리방침과 함께 법률 검토가 필요하다 (docs/api/review.md R-1, R-4).
 */
export function ConsentPanel({ onDone }: { onDone: () => void }) {
  const { accessToken } = useAuth()
  const [health, setHealth] = useState(false)
  const [face, setFace] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function agree() {
    if (!accessToken) return
    setBusy(true)
    setError(null)
    try {
      await api.recordConsent(accessToken, 'SENSITIVE_HEALTH', true)
      await api.recordConsent(accessToken, 'FACE_PHOTO', true)
      onDone()
    } catch (e) {
      setError(e instanceof ApiError ? e.message : '동의를 저장하지 못했어요.')
      setBusy(false)
    }
  }

  return (
    <section className="consent" aria-labelledby="consent-title">
      <Icon icon={shieldCheck} width={44} aria-hidden="true" />
      <h1 id="consent-title" className="page-title">사진을 남기기 전에 확인해 주세요</h1>
      <p className="muted">경과 사진과 시술 기록은 건강에 관한 정보라서, 다른 약관과 따로 동의를 받아요.</p>

      <div className="consent-item">
        <label className="check">
          <input type="checkbox" checked={health} onChange={(e) => setHealth(e.target.checked)} />
          <span><strong>[필수] 민감정보(시술 이력·경과 기록) 수집·이용 동의</strong></span>
        </label>
        <ul className="consent-detail">
          <li>항목: 시술명, 시술일, 비용, 다운타임, 만족도, 반응 태그</li>
          <li>목적: 예후 다이어리 기록, D+28 정산, 다음 견적 상담 때 과거 이력 참고</li>
          <li>보관: 회원 탈퇴 또는 삭제 요청 시 즉시 파기</li>
        </ul>
      </div>

      <div className="consent-item">
        <label className="check">
          <input type="checkbox" checked={face} onChange={(e) => setFace(e.target.checked)} />
          <span><strong>[필수] 얼굴 경과 사진 수집·이용 동의</strong></span>
        </label>
        <ul className="consent-detail">
          <li>항목: D-0 · D+1 · D+4 · D+28 얼굴 사진 (위치 정보 등 EXIF 는 서버에서 지워요)</li>
          <li>목적: 전/후 비교, 구도 맞추기, 경과 기록 판독 (본인 식별 용도로 쓰지 않아요)</li>
          <li>보관: 비공개 저장소, 10분짜리 임시 주소로만 보여 줘요. 사진만 따로 지울 수 있어요.</li>
        </ul>
      </div>

      <div className="notice">
        <strong>국외 이전 안내 (예정)</strong>
        <p className="small">
          지금 사진 판독은 서버 안의 모의(mock) 판독이라 사진이 해외로 나가지 않아요. 나중에 해외 AI 서비스를
          쓰게 되면 이전받는 자, 국가, 항목, 기간을 알려 드리고 따로 동의를 받을게요.
        </p>
      </div>

      {error && <p className="msg error" role="alert">{error}</p>}
      <button type="button" className="primary wide" disabled={!health || !face || busy} onClick={agree}>
        {busy ? '저장하는 중…' : '동의하고 계속'}
      </button>
      <p className="muted small">동의하지 않으면 사진 없이 다이어리 기록만 쓸 수 있어요.</p>
    </section>
  )
}
