const ALLOWED_TAGS = new Set(['B', 'I', 'U', 'S', 'UL', 'OL', 'LI', 'BR'])
const DROP_CONTENT_TAGS = new Set([
  'SCRIPT',
  'STYLE',
  'IFRAME',
  'OBJECT',
  'EMBED',
  'TEMPLATE',
  'SVG',
  'MATH',
  'NOSCRIPT',
  'TITLE',
  'TEXTAREA',
])

/**
 * Client-side whitelist sanitizer used before rendering card content with v-html.
 * The server already sanitizes on write; this is defence in depth for the view layer.
 */
export function sanitizeHtml(input: string | null | undefined): string {
  if (!input) return ''
  const parser = new DOMParser()
  const doc = parser.parseFromString(`<div>${input}</div>`, 'text/html')
  const root = doc.body.firstElementChild
  const out = document.createElement('div')
  if (!root) return ''

  const walk = (source: Node, target: Node): void => {
    source.childNodes.forEach((child) => {
      if (child.nodeType === Node.TEXT_NODE) {
        target.appendChild(document.createTextNode(child.textContent ?? ''))
        return
      }
      if (child.nodeType !== Node.ELEMENT_NODE) return
      const el = child as Element
      const tag = el.tagName.toUpperCase()
      if (DROP_CONTENT_TAGS.has(tag)) return
      if (!ALLOWED_TAGS.has(tag)) {
        walk(el, target)
        return
      }
      if (tag === 'BR') {
        target.appendChild(document.createElement('br'))
        return
      }
      const clone = document.createElement(tag.toLowerCase())
      walk(el, clone)
      target.appendChild(clone)
    })
  }

  walk(root, out)
  return out.innerHTML
}
