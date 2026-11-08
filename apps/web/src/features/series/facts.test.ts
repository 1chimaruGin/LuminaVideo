import { describe, expect, it } from 'vitest'

import { pageName, parse, print } from './facts'

const SHEET = `- Today: Jeans have a small pocket above the right front pocket.
- The question: why is there a tiny pocket on jeans?
- A line with no tag at all

Never say: that it is the "fifth pocket".
Never say: that Levi Strauss invented denim.`

describe('the fact sheet as rows', () => {
  it('reads tags, facts and what is never said', () => {
    const s = parse(SHEET)
    expect(s.rows.map((r) => r.tag)).toEqual(['Today', 'The question', ''])
    expect(s.rows[1]!.text).toBe('Why is there a tiny pocket on jeans?')
    expect(s.never).toEqual(['that it is the "fifth pocket".', 'that Levi Strauss invented denim.'])
  })

  it('writes back what was changed and dropped, and keeps the rest', () => {
    const s = parse(SHEET)
    s.rows = s.rows.filter((r) => r.tag !== 'Today')
    s.never = s.never.slice(1)
    expect(print(s)).toBe(
      '- The question: Why is there a tiny pocket on jeans?\n- A line with no tag at all\n\n' +
        'Never say: that Levi Strauss invented denim.',
    )
    expect(parse(print(parse(SHEET)))).toEqual(parse(SHEET))
  })
})

describe('a source by name', () => {
  it('reads a page name from its address', () => {
    expect(pageName('https://www.levistrauss.com/2017/01/12/pockets-full-history/')).toBe(
      'Pockets full history',
    )
    expect(pageName('https://example.org/wp-content/History-of-Levis-501-Jeans.pdf')).toBe(
      'History of Levis Jeans (PDF)',
    )
    expect(pageName('https://en.wikipedia.org/wiki/Jeans')).toBe('Jeans')
  })

  it('falls back to the site when the address has no words', () => {
    expect(pageName('https://renohistorical.org/items/show/48')).toBeNull()
    expect(pageName('nih.gov')).toBeNull()
  })
})
