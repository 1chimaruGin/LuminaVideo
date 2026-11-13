/**
 * Made with Lumina: real episodes, and how each was made — so "Make one like this" can make
 * another the same way, about the creator's own topic (`LikeSheet`).
 */

/** How an example was made: The Long Con, an Explainer told one way in one look, or a Story. */
export type Make =
  | { format: 'long_con' }
  | { format: 'explainer'; angle: string; look: string; host?: boolean }
  | { format: 'story'; kind: string; genre: string; look: string }

export type Example = {
  id: string
  title: string
  style: string
  blur: string
  /** None while its format is not built yet: it is shown, with no button. */
  make?: Make
}

export const EXAMPLES: Example[] = [
  {
    id: 'genie',
    title: "The Genie's Last Wish",
    style: 'Comedy · Anime',
    make: { format: 'story', kind: 'funny', genre: 'Comedy', look: 'anime' },
    blur: 'data:image/webp;base64,UklGRroAAABXRUJQVlA4IK4AAABwBACdASoQABwAPu1iqU2ppaOiMAgBMB2JbACdMoJY0AgtzuEEIdohlpuO4ADOOWsk4bbWtCPy//p05HQ/qnErDCmShIZcxdtEY2lYAU5EVSbTgise450y+a0F7ysDujf8z+cHRsfVoHVft4NrEAfjImc/nopuAfLjfw+J0v4Q6fNeF4gEjkSFw25ytaByE7fy3x/PWrQVHDNqjigdcadoyp4ucKvF7bJre5+rgAA=',
  },
  {
    id: 'noodles',
    title: 'Noodles',
    style: 'Paper Collage',
    make: { format: 'explainer', angle: 'origins', look: 'collage' },
    blur: 'data:image/webp;base64,UklGRoIAAABXRUJQVlA4IHYAAAAQBACdASoQABwAPu1iqk2ppaQiMAgBMB2JQBOgBDfxrS/DXELPId/Q4AD+1n7wG/LytFfuK2nEiLhKiJ4CsiPYSqENK0x/5Gdn/4DT/0PpJKbRtIj1ZHok/xS8gposmrn/DuGk9y1DCLPJNWQr037LKAYEAAAA',
  },
  {
    id: 'dog',
    title: 'The Dog Shogun',
    style: 'Historical Cartoon',
    make: { format: 'explainer', angle: 'survive', look: 'history', host: true },
    blur: 'data:image/webp;base64,UklGRr4AAABXRUJQVlA4ILIAAABQBACdASoQABwAPu1iqU2ppaOiMAgBMB2JYgC7AYwm7eEmbgM0h/E2z3YAAPlSJZv4AixTKQWdCSb64Z4WkA8PsmhvNq0QcbGkWOtgrwD3YfbynysszBFU0XNymd4/0t//MoeQeWPvVeOcX0CJTUxZOD/MCR6JbYSeA0iDJpzrp1GrozK+f7y/mOfJkO0Vd68Mgtcl3Bwighbr58I+EMGtl7qqv68DTD1Z/bqy1GRcAAAA',
  },
  {
    id: 'stone',
    title: 'The Stone Club',
    style: 'Prehistoric Cave',
    make: { format: 'explainer', angle: 'survive', look: 'cave', host: true },
    blur: 'data:image/webp;base64,UklGRsIAAABXRUJQVlA4ILYAAACQBACdASoQABwAPu1mqk2ppaQiMAgBMB2JagCdMoRwAc/UiyquPjYl4T7EwQAA1PUWa57BDJxYo08GZhRedANvpK0WVm+vZWVbyT4uMDYak2KjD66KkpfJmyjufv8VdChfbhVr8Tm7a1pWtwkrl4pu092hX3vVO3ErXfuUmdFQNJdRfvYopBcL/odpT5qT9GYR7+zsVwvG6+XA47gVYlgzXYG35oF3ltkBP77nd7l9qabjiTkAAA==',
  },
  {
    id: 'monkeys',
    title: 'The Temple Monkeys',
    style: '3D Clay · in Burmese',
    blur: 'data:image/webp;base64,UklGRrgAAABXRUJQVlA4IKwAAACwBACdASoQABwAPu1iqU2ppaOiMAgBMB2JbACdAywYYJocYm2zH3nknmJXhqdQAP6TXAWZFt8iYrAneBMNW5dJMMtmfwTt3wGb//boezWGgWs25VpzDtZ+p1YNio9ANgGT4L+cNzuDfLdvS1FanCYLvomMghbJvHpaF4O3etrSEqVpSiPKp39q0yR/xR246E9qnCGuSv0kASnKXS2rX64A5y/S5AQ67BxQoAAA',
  },
]

/** An example by its id, for a link back to it. */
export function exampleOf(id: string | null | undefined): Example | null {
  return EXAMPLES.find((x) => x.id === id) ?? null
}
