import { useId, useMemo, useState } from 'react'
import { dayLabel } from '../lib/format'

export type Shot = { dayOffset: number; label: string; url: string }

/**
 * 전/후 비교 슬라이더. 두 체크포인트를 골라 같은 자리에 겹쳐 놓고, 가운데 손잡이를 끌어 비교한다.
 * 손잡이는 <input type="range"> 라서 키보드(←/→)와 스크린리더로도 움직일 수 있다.
 */
export function BeforeAfterSlider({ shots }: { shots: Shot[] }) {
  const id = useId()
  const sorted = useMemo(() => [...shots].sort((a, b) => a.dayOffset - b.dayOffset), [shots])
  const [beforeDay, setBeforeDay] = useState(sorted[0]?.dayOffset)
  const [afterDay, setAfterDay] = useState(sorted[sorted.length - 1]?.dayOffset)
  const [pos, setPos] = useState(50)

  if (sorted.length < 2) {
    return (
      <p className="muted hand slider-empty">
        사진이 두 장 이상 쌓이면 여기서 전/후를 겹쳐 비교할 수 있어요.
      </p>
    )
  }
  const before = sorted.find((s) => s.dayOffset === beforeDay) ?? sorted[0]
  const after = sorted.find((s) => s.dayOffset === afterDay) ?? sorted[sorted.length - 1]

  return (
    <div className="compare">
      <div className="compare-pick">
        <label>
          <span>왼쪽(전)</span>
          <select aria-label="비교할 앞 사진" value={before.dayOffset} onChange={(e) => setBeforeDay(Number(e.target.value))}>
            {sorted.map((s) => <option key={s.dayOffset} value={s.dayOffset}>{dayLabel(s.dayOffset)}</option>)}
          </select>
        </label>
        <label>
          <span>오른쪽(후)</span>
          <select aria-label="비교할 뒤 사진" value={after.dayOffset} onChange={(e) => setAfterDay(Number(e.target.value))}>
            {sorted.map((s) => <option key={s.dayOffset} value={s.dayOffset}>{dayLabel(s.dayOffset)}</option>)}
          </select>
        </label>
      </div>
      <div className="compare-frame" style={{ ['--pos' as string]: `${pos}%` }}>
        <img src={after.url} alt={`${dayLabel(after.dayOffset)} 사진`} referrerPolicy="no-referrer" />
        <img className="compare-before" src={before.url} alt={`${dayLabel(before.dayOffset)} 사진`} referrerPolicy="no-referrer" />
        <span className="compare-line" aria-hidden="true" />
        <span className="compare-tag left">{dayLabel(before.dayOffset)}</span>
        <span className="compare-tag right">{dayLabel(after.dayOffset)}</span>
        <input
          id={id}
          className="compare-range"
          type="range"
          min={0}
          max={100}
          value={pos}
          aria-label="전/후 비교 위치"
          onChange={(e) => setPos(Number(e.target.value))}
        />
      </div>
    </div>
  )
}
