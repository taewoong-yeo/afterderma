type MaybeAuthError = { code?: string; message?: string; status?: number } | null | undefined

const BY_CODE: Record<string, string> = {
  provider_disabled: '이 로그인 방식은 아직 준비 중이에요. 다른 방법으로 계속해 주세요.',
  email_provider_disabled: '이메일 로그인이 아직 열려 있지 않아요. 다른 방법으로 계속해 주세요.',
  phone_provider_disabled: '휴대 전화 로그인은 아직 준비 중이에요. 다른 방법으로 계속해 주세요.',
  sms_send_failed: '문자를 보내지 못했어요. 번호를 확인하고 잠시 후 다시 시도해 주세요.',
  otp_expired: '코드가 만료되었거나 맞지 않아요. 코드를 다시 받아 주세요.',
  otp_disabled: '이 방식의 코드 로그인이 꺼져 있어요.',
  over_email_send_rate_limit: '메일을 너무 자주 요청했어요. 잠시 후 다시 시도해 주세요.',
  over_sms_send_rate_limit: '문자를 너무 자주 요청했어요. 잠시 후 다시 시도해 주세요.',
  over_request_rate_limit: '요청이 많아요. 잠시 후 다시 시도해 주세요.',
  email_address_invalid: '이메일 주소를 다시 확인해 주세요.',
  validation_failed: '입력한 내용을 다시 확인해 주세요.',
  signup_disabled: '지금은 새 가입을 받지 않고 있어요.',
}

export const NOT_CONFIGURED = '로그인 서버 설정이 아직 끝나지 않았어요. (Supabase 환경 변수 확인)'
export const GENERIC = '문제가 생겼어요. 잠시 후 다시 시도해 주세요.'

export function toKoreanAuthError(error: MaybeAuthError): string {
  if (!error) return GENERIC
  if (error.code && BY_CODE[error.code]) return BY_CODE[error.code]
  const msg = (error.message ?? '').toLowerCase()
  if (msg.includes('provider is not enabled') || msg.includes('unsupported provider'))
    return BY_CODE.provider_disabled
  if (msg.includes('phone') && (msg.includes('unsupported') || msg.includes('disabled')))
    return BY_CODE.phone_provider_disabled
  if (msg.includes('expired') || msg.includes('invalid') && msg.includes('token'))
    return BY_CODE.otp_expired
  if (msg.includes('rate limit')) return BY_CODE.over_request_rate_limit
  if (msg.includes('failed to fetch') || msg.includes('network'))
    return '네트워크에 연결할 수 없어요. 인터넷 연결을 확인해 주세요.'
  return GENERIC
}
