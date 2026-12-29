import { describe, expect, it } from 'vitest'
import { readSse, SseParser } from './sse'
import { sseResponse } from '../test/fixtures'

describe('SSE 읽기', () => {
  it('조각이 이벤트 중간에서 끊겨도 완성된 이벤트만 꺼내고, 주석(keep-alive)은 버린다', () => {
    const p = new SseParser()
    expect(p.push('event: message_delta\ndata: {"te')).toEqual([])
    expect(p.push('xt":"안녕"}\n\n: keep-alive\n\nevent: done\r\ndata: {"session_id":"s"}\r\n\r\n')).toEqual([
      { event: 'message_delta', data: { text: '안녕' } },
      { event: 'done', data: { session_id: 's' } },
    ])
  })

  it('fetch 응답 본문(ReadableStream)을 끝까지 읽는다', async () => {
    const res = sseResponse([['session_init', { session_id: 's', turn_index: 1 }], ['message_delta', { text: '한글 조각' }], ['done', { session_id: 's', draft_report_id: null }]], 5)
    const got = []
    for await (const ev of readSse(res)) got.push(ev.event)
    expect(got).toEqual(['session_init', 'message_delta', 'done'])
  })
})
