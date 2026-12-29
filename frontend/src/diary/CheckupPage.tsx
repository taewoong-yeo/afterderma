import { useEffect, useRef, useState } from 'react'
import { Icon } from '@iconify/react'
import { useAuth } from '../auth/context'
import { api, ApiError, hasFaceConsent, type Checkup, type DayOffset } from '../lib/api'
import { dayLabel } from '../lib/format'
import { shrinkImage } from '../lib/image'
import { navigate } from '../lib/router'
import { useResource } from '../lib/useResource'
import { arrowLeft, camera, image as imageIcon, refreshCw } from '../icons/doodle'
import { ConsentPanel } from './ConsentPanel'
import { placeholderAlignment } from './alignment'

type Picked = { blob: Blob; url: string; source: 'camera' | 'album'; ghostOn: boolean }

export function CheckupPage({ id, day }: { id: string; day: DayOffset }) {
  const { accessToken } = useAuth()
  const consents = useResource((t) => api.consents(t), 'consents')
  const diary = useResource((t) => api.diary(t, id), id)
  const [consentDone, setConsentDone] = useState(false)
  const [picked, setPicked] = useState<Picked | null>(null)
  const [result, setResult] = useState<Checkup | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const d0 = diary.data?.checkpoints.find((c) => c.day_offset === 0)?.latest_checkup?.images.current_url ?? null
  const label = diary.data?.checkpoints.find((c) => c.day_offset === day)?.label ?? `${dayLabel(day)} 촬영`
  const needsConsent = consents.data && !hasFaceConsent(consents.data.items) && !consentDone

  useEffect(() => () => {
    if (picked) URL.revokeObjectURL(picked.url)
  }, [picked])

  async function send() {
    if (!picked || !accessToken) return
    setBusy(true)
    setError(null)
    try {
      const small = await shrinkImage(picked.blob)
      const meta = day === 0 ? null : placeholderAlignment(picked)
      setResult(await api.uploadCheckup(accessToken, id, small, day, meta))
    } catch (e) {
      if (e instanceof ApiError && e.code === 'CONSENT_REQUIRED') {
        setConsentDone(false)
        consents.reload()
      }
      const wait = e instanceof ApiError && e.retryAfter ? ` (${Math.ceil(e.retryAfter / 60)}분 뒤 가능)` : ''
      setError(e instanceof ApiError ? e.message + wait : '사진을 올리지 못했어요.')
    } finally {
      setBusy(false)
    }
  }

  const back = () => navigate(`/diary/${id}`)

  return (
    <main className="page">
      <section className="sheet-page">
        <button type="button" className="text-btn back-link" onClick={back}>
          <Icon icon={arrowLeft} width={18} aria-hidden="true" /> 다이어리
        </button>
        {(consents.loading || diary.loading) && <p className="muted hand">준비하는 중…</p>}
        {(consents.error || diary.error) && (
          <p className="msg error" role="alert">{(consents.error ?? diary.error)!.message}</p>
        )}

        {needsConsent ? (
          <ConsentPanel onDone={() => setConsentDone(true)} />
        ) : result ? (
          <CheckupResult result={result} onBack={back} />
        ) : consents.data && diary.data ? (
          <>
            <p className="date">{diary.data.title}</p>
            <h1 className="page-title">{label}</h1>
            {picked ? (
              <div className="preview">
                <img src={picked.url} alt="올릴 사진 미리보기" />
                {error && <p className="msg error" role="alert">{error}</p>}
                <div className="row-buttons">
                  <button type="button" className="secondary" onClick={() => setPicked(null)} disabled={busy}>
                    <Icon icon={refreshCw} width={16} aria-hidden="true" /> 다시 고르기
                  </button>
                  <button type="button" className="primary" onClick={send} disabled={busy}>
                    {busy ? '올리는 중…' : '이 사진 올리기'}
                  </button>
                </div>
              </div>
            ) : (
              <Capture ghostUrl={day === 0 ? null : d0} onPick={setPicked} />
            )}
          </>
        ) : null}
      </section>
    </main>
  )
}

function Capture({ ghostUrl, onPick }: { ghostUrl: string | null; onPick: (p: Picked) => void }) {
  const videoRef = useRef<HTMLVideoElement>(null)
  const fileRef = useRef<HTMLInputElement>(null)
  const [stream, setStream] = useState<MediaStream | null>(null)
  const [camError, setCamError] = useState<string | null>(null)
  const [ghostOn, setGhostOn] = useState(Boolean(ghostUrl))
  const [opacity, setOpacity] = useState(0.35)

  useEffect(() => {
    if (videoRef.current && stream) videoRef.current.srcObject = stream
    return () => stream?.getTracks().forEach((t) => t.stop())
  }, [stream])

  async function openCamera() {
    setCamError(null)
    if (!navigator.mediaDevices?.getUserMedia) {
      setCamError('이 브라우저는 카메라를 지원하지 않아요. 앨범에서 골라 주세요.')
      return
    }
    try {
      setStream(await navigator.mediaDevices.getUserMedia({
        video: { facingMode: 'user', width: { ideal: 1280 }, height: { ideal: 1600 } },
        audio: false,
      }))
    } catch (e) {
      const name = (e as Error).name
      setCamError(name === 'NotAllowedError'
        ? '카메라 권한이 꺼져 있어요. 브라우저 설정에서 허용하거나 앨범에서 골라 주세요.'
        : '카메라를 열 수 없어요. 앨범에서 골라 주세요.')
    }
  }

  function shoot() {
    const video = videoRef.current
    if (!video || !video.videoWidth) return
    const canvas = document.createElement('canvas')
    canvas.width = video.videoWidth
    canvas.height = video.videoHeight
    const ctx = canvas.getContext('2d')
    if (!ctx) return
    // 화면은 거울처럼(좌우 반전) 보여 주지만, 저장은 실제 방향으로 한다.
    ctx.drawImage(video, 0, 0)
    canvas.toBlob((blob) => {
      if (!blob) return
      onPick({ blob, url: URL.createObjectURL(blob), source: 'camera', ghostOn: ghostOn && Boolean(ghostUrl) })
      setStream(null)
    }, 'image/jpeg', 0.92)
  }

  function pickFile(file: File | undefined) {
    if (!file) return
    onPick({ blob: file, url: URL.createObjectURL(file), source: 'album', ghostOn: false })
  }

  return (
    <div className="capture">
      {stream ? (
        <>
          <div className="viewfinder">
            <video ref={videoRef} autoPlay playsInline muted aria-label="카메라 미리보기" />
            {ghostUrl && ghostOn && (
              <img className="ghost" src={ghostUrl} alt="" aria-hidden="true" style={{ opacity }} referrerPolicy="no-referrer" />
            )}
            <span className="face-guide" aria-hidden="true" />
          </div>
          {ghostUrl && (
            <div className="ghost-controls">
              <label className="check">
                <input type="checkbox" checked={ghostOn} onChange={(e) => setGhostOn(e.target.checked)} />
                <span>D-0 사진 겹쳐 보기 (고스트 가이드)</span>
              </label>
              {ghostOn && (
                <input type="range" min={0.1} max={0.7} step={0.05} value={opacity}
                  aria-label="고스트 가이드 진하기" onChange={(e) => setOpacity(Number(e.target.value))} />
              )}
            </div>
          )}
          <p className="muted small">D-0 사진의 얼굴 윤곽에 맞춰 같은 거리·각도로 찍으면 비교가 정확해져요.</p>
          <div className="row-buttons">
            <button type="button" className="secondary" onClick={() => setStream(null)}>닫기</button>
            <button type="button" className="primary shutter" onClick={shoot}>
              <Icon icon={camera} width={20} aria-hidden="true" /> 찍기
            </button>
          </div>
        </>
      ) : (
        <div className="capture-choices">
          <button type="button" className="big-choice" onClick={openCamera}>
            <Icon icon={camera} width={36} aria-hidden="true" />
            <strong>카메라로 찍기</strong>
            <span className="muted small">{ghostUrl ? 'D-0 사진을 흐리게 겹쳐서 구도를 맞춰요' : '정면, 밝은 곳에서 찍어 주세요'}</span>
          </button>
          <button type="button" className="big-choice" onClick={() => fileRef.current?.click()}>
            <Icon icon={imageIcon} width={36} aria-hidden="true" />
            <strong>앨범에서 고르기</strong>
            <span className="muted small">JPG, PNG, WEBP</span>
          </button>
          <input ref={fileRef} type="file" accept="image/jpeg,image/png,image/webp" hidden
            aria-label="앨범에서 사진 고르기" onChange={(e) => pickFile(e.target.files?.[0])} />
        </div>
      )}
      {camError && <p className="msg error" role="alert">{camError}</p>}
    </div>
  )
}

function CheckupResult({ result, onBack }: { result: Checkup; onBack: () => void }) {
  const v = result.vision_verdict
  return (
    <div className="result">
      <p className="date">{dayLabel(result.day_offset)} 사진을 저장했어요</p>
      {result.images.current_url && <img className="tl-photo big" src={result.images.current_url} alt="저장한 사진" referrerPolicy="no-referrer" />}
      {v && (
        <dl className="verdict-list">
          <div><dt>기록 메모</dt><dd>{v.embossing_status ?? '-'}</dd></div>
          {v.redness_relief_percent != null && <div><dt>붉은기 완화 기록</dt><dd>{v.redness_relief_percent}%</dd></div>}
          {v.match_rate_percent != null && <div><dt>D-0 구도 일치</dt><dd>{v.match_rate_percent}% (신뢰도 {v.confidence})</dd></div>}
          {v.care_precaution && <div><dt>일반 관리 수칙</dt><dd>{v.care_precaution}</dd></div>}
        </dl>
      )}
      <p className="muted small">모의 판독({v?.model_version ?? 'mock'})이며 의학적 진단이 아니에요.</p>
      <button type="button" className="primary wide" onClick={onBack}>다이어리로 돌아가기</button>
    </div>
  )
}
