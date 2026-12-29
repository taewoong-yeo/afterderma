import type { AlignmentMeta } from '../lib/api'

/**
 * 구도 점수 자리표시자. MVP 는 얼굴 랜드마크(MediaPipe 등)를 쓰지 않아서 실제 점수를 계산하지 않는다.
 * 고스트 가이드를 켜고 카메라로 찍으면 구도가 비슷할 가능성이 높다고 보고 고정값을 보낸다.
 * 나중에 랜드마크 모델을 붙이면 이 함수만 바꾸면 된다.
 */
export function placeholderAlignment(p: { source: 'camera' | 'album'; ghostOn: boolean }): AlignmentMeta {
  const score = p.source === 'camera' ? (p.ghostOn ? 0.9 : 0.7) : 0.6
  return { ghost_guide_on: p.ghostOn, landmark_match_score: score, yaw_diff_deg: 0 }
}
