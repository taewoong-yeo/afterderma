import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import App from '../App'
import { guestAuth, memberAuth, withAuth } from '../test/fakeAuth'
import { errorResponse, mockFetch } from '../test/mockFetch'
import { DIARY_ID, diaryDetail, diaryList, settlement } from '../test/fixtures'
import { BeforeAfterSlider } from './BeforeAfterSlider'
import { DiaryListPage } from './DiaryListPage'
import { SettleForm, SettlementCard } from './Settle'
import { CheckupPage } from './CheckupPage'
import { placeholderAlignment } from './alignment'

beforeEach(() => window.history.replaceState(null, '', '/'))
afterEach(() => vi.unstubAllGlobals())

describe('다이어리 목록', () => {
  it('상태 칩에 개수를 보여 주고, 정산완료를 누르면 그 상태로 다시 불러온다', async () => {
    const calls = mockFetch({
      '/diaries?status=ALL': () => diaryList,
      '/diaries?status=SETTLED': () => ({ ...diaryList, items: [diaryList.items[1]] }),
    })
    render(<DiaryListPage />, { wrapper: withAuth(memberAuth()) })

    expect(await screen.findByText('울쎄라 300샷 + 쥬베룩 볼륨')).toBeInTheDocument()
    expect(screen.getByRole('tab', { name: /전체 2/ })).toHaveAttribute('aria-selected', 'true')
    expect(screen.getByRole('tab', { name: /회복중 1/ })).toBeInTheDocument()
    expect(screen.getByText('회복중 · D+4')).toBeInTheDocument()
    expect(screen.getByText('붉은기 완화 기록 72%')).toBeInTheDocument()

    await userEvent.click(screen.getByRole('tab', { name: /정산완료/ }))
    await waitFor(() => expect(screen.queryByText('울쎄라 300샷 + 쥬베룩 볼륨')).not.toBeInTheDocument())
    expect(screen.getByText('월 22만원')).toBeInTheDocument()
    expect(calls.at(-1)?.url).toContain('/api/v1/diaries?status=SETTLED')
  })

  it('게스트가 다이어리에 들어오면 로그인 안내를 보여 주고, 버튼을 누르면 이유가 적힌 로그인 창이 뜬다', async () => {
    window.history.replaceState(null, '', '/diary')
    mockFetch({})
    render(<App />, { wrapper: withAuth(guestAuth()) })
    expect(screen.getByRole('heading', { name: '예후 다이어리는 로그인 후 쓸 수 있어요' })).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: '로그인하고 다이어리 쓰기' }))
    const dialog = screen.getByRole('dialog', { name: '로그인 또는 회원가입' })
    expect(within(dialog).getByText(/로그인한 회원만 쓸 수 있어요/)).toBeInTheDocument()
  })
})

describe('전/후 비교 슬라이더', () => {
  const shots = [
    { dayOffset: 0, label: 'D-0', url: 'd0.png' },
    { dayOffset: 4, label: 'D+4', url: 'd4.png' },
    { dayOffset: 1, label: 'D+1', url: 'd1.png' },
  ]

  it('기본은 가장 처음(D-0)과 가장 최근 사진, 두 장을 골라 바꿀 수 있다', async () => {
    render(<BeforeAfterSlider shots={shots} />)
    expect(screen.getByRole('img', { name: 'D-0 사진' })).toHaveAttribute('src', 'd0.png')
    expect(screen.getByRole('img', { name: 'D+4 사진' })).toHaveAttribute('src', 'd4.png')

    await userEvent.selectOptions(screen.getByRole('combobox', { name: '비교할 앞 사진' }), '1')
    expect(screen.getByRole('img', { name: 'D+1 사진' })).toHaveAttribute('src', 'd1.png')
  })

  it('손잡이(range)를 움직이면 겹친 사진이 잘리는 위치가 바뀐다', () => {
    const { container } = render(<BeforeAfterSlider shots={shots} />)
    const frame = container.querySelector('.compare-frame') as HTMLElement
    expect(frame.style.getPropertyValue('--pos')).toBe('50%')
    fireEvent.change(screen.getByRole('slider', { name: '전/후 비교 위치' }), { target: { value: '20' } })
    expect(frame.style.getPropertyValue('--pos')).toBe('20%')
  })

  it('사진이 한 장뿐이면 안내만 보여 준다', () => {
    render(<BeforeAfterSlider shots={shots.slice(0, 1)} />)
    expect(screen.getByText(/두 장 이상 쌓이면/)).toBeInTheDocument()
    expect(screen.queryByRole('slider')).not.toBeInTheDocument()
  })
})

describe('D+28 정산', () => {
  it('만족도를 고르지 않으면 보내지 않고, 고르면 입력값 그대로 보낸다', async () => {
    const calls = mockFetch({ [`POST /diaries/${DIARY_ID}/settle`]: () => settlement })
    const onSettled = vi.fn()
    render(<SettleForm diaryId={DIARY_ID} dayOffset={28} onSettled={onSettled} />, { wrapper: withAuth(memberAuth()) })
    const user = userEvent.setup()

    await user.click(screen.getByRole('button', { name: /정산하고/ }))
    expect(screen.getByRole('alert')).toHaveTextContent('만족도를 골라 주세요')
    expect(calls).toHaveLength(0)

    await user.click(screen.getByText('4점'))
    await user.clear(screen.getByLabelText('기대 유지 기간 (개월)'))
    await user.type(screen.getByLabelText('기대 유지 기간 (개월)'), '9')
    await user.type(screen.getByLabelText('실제 다운타임 (일)'), '3')
    await user.click(screen.getByRole('button', { name: '#볼패임없음' }))
    await user.type(screen.getByLabelText('태그 직접 입력'), '광채{Enter}')
    await user.click(screen.getByRole('button', { name: /정산하고/ }))

    await waitFor(() => expect(onSettled).toHaveBeenCalledWith(settlement))
    expect(calls[0].body).toEqual({
      satisfaction_score: 4, expected_duration_months: 9, actual_downtime_days: 3, reaction_tags: ['#볼패임없음', '#광채'],
    })
  })

  it('정산 결과(ROI)를 영수증처럼 보여 준다', () => {
    render(<SettlementCard s={settlement} />)
    expect(screen.getByText('200,000원')).toBeInTheDocument()
    expect(screen.getByText('3,000원')).toBeInTheDocument()
    expect(screen.getByText('1.15')).toBeInTheDocument()
    expect(screen.getByText('지난 슈링크 대비 월 비용 25% 낮음')).toBeInTheDocument()
  })
})

describe('경과 사진 촬영', () => {
  it('동의가 없으면 별도 동의 화면부터 보여 주고, 두 항목을 모두 체크해야 진행된다', async () => {
    const calls = mockFetch({
      '/users/me/consents': () => ({ items: [] }),
      [`/diaries/${DIARY_ID}`]: () => diaryDetail,
      'POST /users/me/consents': (_u, init) => ({ ...JSON.parse(String(init.body)), recorded_at: '2026-12-29T22:00:00+09:00' }),
    })
    render(<CheckupPage id={DIARY_ID} day={4} />, { wrapper: withAuth(memberAuth()) })
    const agree = await screen.findByRole('button', { name: '동의하고 계속' })
    expect(screen.getByText(/국외 이전 안내/)).toBeInTheDocument()
    expect(agree).toBeDisabled()

    await userEvent.click(screen.getByRole('checkbox', { name: /민감정보/ }))
    expect(agree).toBeDisabled()
    await userEvent.click(screen.getByRole('checkbox', { name: /얼굴 경과 사진/ }))
    await userEvent.click(agree)

    expect(await screen.findByRole('button', { name: /카메라로 찍기/ })).toBeInTheDocument()
    const posted = calls.filter((c) => c.method === 'POST').map((c) => (c.body as { consent_type: string }).consent_type)
    expect(posted).toEqual(['SENSITIVE_HEALTH', 'FACE_PHOTO'])
  })

  it('앨범 사진을 올리면 alignment_meta(자리표시 점수)와 함께 보내고 판독 결과를 보여 준다', async () => {
    let form: FormData | null = null
    mockFetch({
      '/users/me/consents': () => ({ items: [
        { consent_type: 'FACE_PHOTO', policy_version: '2026-12', granted: true, recorded_at: '' },
        { consent_type: 'SENSITIVE_HEALTH', policy_version: '2026-12', granted: true, recorded_at: '' },
      ] }),
      [`POST /diaries/${DIARY_ID}/checkups`]: (_u, init) => {
        form = init.body as FormData
        return diaryDetail.checkpoints[2].latest_checkup
      },
      [`/diaries/${DIARY_ID}`]: () => diaryDetail,
    })
    vi.stubGlobal('URL', Object.assign(URL, { createObjectURL: () => 'blob:preview', revokeObjectURL: () => {} }))
    render(<CheckupPage id={DIARY_ID} day={4} />, { wrapper: withAuth(memberAuth()) })
    await screen.findByRole('button', { name: /앨범에서 고르기/ })
    const file = new File(['x'], 'face.jpg', { type: 'image/jpeg' })
    await userEvent.upload(screen.getByLabelText('앨범에서 사진 고르기'), file)
    await userEvent.click(screen.getByRole('button', { name: '이 사진 올리기' }))

    expect(await screen.findByText('D+4 사진을 저장했어요')).toBeInTheDocument()
    expect(screen.getByText('72%')).toBeInTheDocument()
    expect(form!.get('day_offset')).toBe('4')
    expect(JSON.parse(String(form!.get('alignment_meta')))).toEqual({ ghost_guide_on: false, landmark_match_score: 0.6, yaw_diff_deg: 0 })
  })

  it('한도 초과(429)면 서버 문구와 대기 시간을 보여 준다', async () => {
    mockFetch({
      '/users/me/consents': () => ({ items: [
        { consent_type: 'FACE_PHOTO', policy_version: '2026-12', granted: true, recorded_at: '' },
        { consent_type: 'SENSITIVE_HEALTH', policy_version: '2026-12', granted: true, recorded_at: '' },
      ] }),
      [`POST /diaries/${DIARY_ID}/checkups`]: () => errorResponse(429, 'RATE_LIMITED', '사진은 1시간에 30장까지 올릴 수 있어요.', { 'Retry-After': '600' }),
      [`/diaries/${DIARY_ID}`]: () => diaryDetail,
    })
    vi.stubGlobal('URL', Object.assign(URL, { createObjectURL: () => 'blob:preview', revokeObjectURL: () => {} }))
    render(<CheckupPage id={DIARY_ID} day={0} />, { wrapper: withAuth(memberAuth()) })
    await userEvent.upload(await screen.findByLabelText('앨범에서 사진 고르기'), new File(['x'], 'a.png', { type: 'image/png' }))
    await userEvent.click(screen.getByRole('button', { name: '이 사진 올리기' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('1시간에 30장까지 올릴 수 있어요. (10분 뒤 가능)')
  })

  it('구도 점수 자리표시값: 카메라+고스트 0.9, 카메라 0.7, 앨범 0.6', () => {
    expect(placeholderAlignment({ source: 'camera', ghostOn: true }).landmark_match_score).toBe(0.9)
    expect(placeholderAlignment({ source: 'camera', ghostOn: false }).landmark_match_score).toBe(0.7)
    expect(placeholderAlignment({ source: 'album', ghostOn: false })).toEqual({ ghost_guide_on: false, landmark_match_score: 0.6, yaw_diff_deg: 0 })
  })
})
