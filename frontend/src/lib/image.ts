// 사진을 올리기 전에 브라우저에서 줄인다.
// 이유: 휴대폰 원본은 5~12MB 인데, Vercel 서버 함수는 요청 본문이 4.5MB 를 넘으면 받지 못한다.
// 긴 변 1600px JPEG 로 줄이면 보통 0.3~1MB 라 안전하고, 업로드도 빠르다.
// (EXIF 위치 정보 제거는 서버가 다시 한 번 확실히 한다)
export const MAX_SIDE = 1600

export async function shrinkImage(file: Blob, maxSide = MAX_SIDE): Promise<Blob> {
  if (typeof createImageBitmap !== 'function' || typeof document === 'undefined') return file
  try {
    const bitmap = await createImageBitmap(file, { imageOrientation: 'from-image' })
    const scale = Math.min(1, maxSide / Math.max(bitmap.width, bitmap.height))
    const canvas = document.createElement('canvas')
    canvas.width = Math.round(bitmap.width * scale)
    canvas.height = Math.round(bitmap.height * scale)
    const ctx = canvas.getContext('2d')
    if (!ctx) return file
    ctx.drawImage(bitmap, 0, 0, canvas.width, canvas.height)
    bitmap.close()
    const blob = await new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, 'image/jpeg', 0.88))
    return blob ?? file
  } catch {
    return file
  }
}
