import { describe, expect, it } from 'vitest'

import { sanitizeHtml } from '../sanitize'

describe('sanitizeHtml', () => {
  it('keeps whitelisted formatting tags only', () => {
    const out = sanitizeHtml('<b>粗</b><i>斜</i><u>下</u><s>删</s>')
    expect(out).toBe('<b>粗</b><i>斜</i><u>下</u><s>删</s>')
    expect(sanitizeHtml('<ul><li>一</li><li>二</li></ul><ol><li>甲</li></ol>')).toBe(
      '<ul><li>一</li><li>二</li></ul><ol><li>甲</li></ol>',
    )
  })

  it('drops script/style content and strips attributes', () => {
    const out = sanitizeHtml(
      '<b onclick="alert(1)" class="x">hi</b><script>alert("xss")</script><style>body{display:none}</style>',
    )
    expect(out).toBe('<b>hi</b>')
    expect(out).not.toContain('script')
    expect(out).not.toContain('onclick')
  })

  it('removes images and unwraps unknown tags', () => {
    expect(sanitizeHtml('<img src=x onerror=alert(1)>text')).toBe('text')
    expect(sanitizeHtml('<div><span>嵌套</span>文本</div>')).toBe('嵌套文本')
  })

  it('handles plain text, br and empty input', () => {
    expect(sanitizeHtml('a<br>b')).toBe('a<br>b')
    expect(sanitizeHtml('')).toBe('')
    expect(sanitizeHtml(null)).toBe('')
    expect(sanitizeHtml('<p>hello</p>')).toBe('hello')
  })
})
