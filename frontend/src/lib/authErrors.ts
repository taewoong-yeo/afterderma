type MaybeAuthError = { code?: string; message?: string; status?: number } | null | undefined

const BY_CODE: Record<string, string> = {
  provider_disabled: '이 로그인 방식은 아직 준비 중이에요. 다른 방법으로 계속해 주세요.',
  email_provider_disabled: '이메일 로그인이 아직 열려 있지 않아요. 다른 방법으로 계속해 주세요.',
  otp_expired: '링크나 코드가 만료되었거나 맞지 않아요. 메일을 다시 받아 주세요.',
  flow_state_not_found: '로그인 링크는 메일을 요청한 같은 브라우저에서 열어 주세요.',
  flow_state_expired: '로그인 링크가 만료되었어요. 메일을 다시 받아 주세요.',
  over_email_send_rate_limit: '메일을 너무 자주 요청했어요. 잠시 후 다시 시도해 주세요.',
  over_request_rate_limit: '요청이 많아요. 잠시 후 다시 시도해 주세요.',
  email_address_invalid: '이메일 주소를 다시 확인해 주세요.',
  validation_failed: '입력한 내용을 다시 확인해 주세요.',
  signup_disabled: '지금은 새 가입을 받지 않고 있어요.',
  anonymous_provider_disabled: '게스트 둘러보기가 아직 열려 있지 않아요. 로그인 후 이용해 주세요.',
  manual_linking_disabled: '계정 연결이 아직 열려 있지 않아요. 로그인으로 다시 시도해 주세요.',
  identity_already_exists: '이미 다른 계정에 연결된 로그인이에요. 그 계정으로 로그인해 주세요.',
  email_exists: '이미 가입된 이메일이에요. 그 이메일로 로그인 링크를 받아 주세요.',
}

export const NOT_CONFIGURED = '로그인 서버 설정이 아직 끝나지 않았어요. (Supabase 환경 변수 확인)'
export const GENERIC = '문제가 생겼어요. 잠시 후 다시 시도해 주세요.'

export function toKoreanAuthError(error: MaybeAuthError): string {
  if (!error) return GENERIC
  if (error.code && BY_CODE[error.code]) return BY_CODE[error.code]
  const msg = (error.message ?? '').toLowerCase()
  if (msg.includes('provider is not enabled') || msg.includes('unsupported provider'))
    return BY_CODE.provider_disabled
  if (msg.includes('expired') || (msg.includes('invalid') && msg.includes('token')))
    return BY_CODE.otp_expired
  if (msg.includes('rate limit')) return BY_CODE.over_request_rate_limit
  if (msg.includes('failed to fetch') || msg.includes('network'))
    return '네트워크에 연결할 수 없어요. 인터넷 연결을 확인해 주세요.'
  return GENERIC
}
