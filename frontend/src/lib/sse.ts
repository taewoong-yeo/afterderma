// POST 로 여는 SSE(Server-Sent Events) 읽기.
// 브라우저 EventSource 는 GET 만 되고 Authorization 헤더도 못 붙여서, fetch + ReadableStream 으로 직접 읽는다.
// 형식: "event: 이름\ndata: {json}\n\n" 이 반복된다. ":" 로 시작하는 줄은 keep-alive 주석이라 버린다.

export type SseEvent = { event: string; data: unknown }

/** 텍스트 조각들을 받아 완성된 이벤트를 꺼내 준다 (조각이 이벤트 중간에서 끊겨도 된다). */
export class SseParser {
  private buffer = ''

  push(chunk: string): SseEvent[] {
    this.buffer += chunk.replace(/\r\n/g, '\n')
    const out: SseEvent[] = []
    let idx: number
    while ((idx = this.buffer.indexOf('\n\n')) !== -1) {
      const block = this.buffer.slice(0, idx)
      this.buffer = this.buffer.slice(idx + 2)
      let event = 'message'
      const data: string[] = []
      for (const line of block.split('\n')) {
        if (!line || line.startsWith(':')) continue
        const colon = line.indexOf(':')
        const field = colon === -1 ? line : line.slice(0, colon)
        const value = colon === -1 ? '' : line.slice(colon + 1).replace(/^ /, '')
        if (field === 'event') event = value
        else if (field === 'data') data.push(value)
      }
      if (data.length === 0) continue
      try {
        out.push({ event, data: JSON.parse(data.join('\n')) })
      } catch {
        out.push({ event, data: data.join('\n') })
      }
    }
    return out
  }
}

export async function* readSse(res: Response): AsyncGenerator<SseEvent> {
  if (!res.body) return
  const reader = res.body.getReader()
  const decoder = new TextDecoder()
  const parser = new SseParser()
  try {
    while (true) {
      const { value, done } = await reader.read()
      if (done) break
      for (const ev of parser.push(decoder.decode(value, { stream: true }))) yield ev
    }
    for (const ev of parser.push(decoder.decode() + '\n\n')) yield ev
  } finally {
    reader.releaseLock()
  }
}
