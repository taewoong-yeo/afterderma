// doodle-icons(MIT) 중 실제로 쓰는 아이콘만 골라 src/icons/doodle.ts 로 만든다.
// 아이콘을 추가하려면 NAMES 에 이름을 넣고 `npm run icons` 를 실행.
import { readFileSync, writeFileSync } from 'node:fs'
import { createRequire } from 'node:module'

const NAMES = [
  'pencil', 'mail', 'user', 'x', 'send', 'arrow-left',
  'camera', 'image', 'notebook', 'chat', 'plus', 'check', 'chevron-right', 'shield-check',
  'paperclip', 'receipt', 'layers', 'warning', 'calendar', 'refresh-cw', 'info', 'trash',
]
const require = createRequire(import.meta.url)
const set = JSON.parse(readFileSync(require.resolve('@iconify-json/doodle-icons/icons.json'), 'utf8'))

const toKey = (n) => n.replace(/-(\w)/g, (_, c) => c.toUpperCase())
let out = '// 자동 생성 파일 (scripts/build-icons.mjs). 직접 수정하지 마세요.\n'
out += '// Oreo Doodle Icons by Nicole Tang, MIT License.\n'
out += "import type { IconifyIcon } from '@iconify/react'\n\n"
for (const name of NAMES) {
  const icon = set.icons[name]
  if (!icon) throw new Error(`doodle-icons 에 ${name} 아이콘이 없습니다`)
  const data = { body: icon.body, width: icon.width ?? set.width ?? 24, height: icon.height ?? set.height ?? 24 }
  out += `export const ${toKey(name)}: IconifyIcon = ${JSON.stringify(data)}\n`
}
writeFileSync(new URL('../src/icons/doodle.ts', import.meta.url), out)
console.log(`wrote ${NAMES.length} icons`)
