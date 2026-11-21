/** Seeded randomness. Nothing in the engine calls Math.random: same seed, same frames. */

/** FNV-1a, so a crowd's id can perturb the shot seed. */
export function hashString(s: string): number {
  let h = 0x811c9dc5
  for (let i = 0; i < s.length; i++) {
    h ^= s.charCodeAt(i)
    h = Math.imul(h, 0x01000193)
  }
  return h >>> 0
}

export interface Rng {
  /** [0, 1) */
  next(): number
  /** [a, b) */
  range(a: number, b: number): number
  /** index picked by weight */
  pick(weights: number[]): number
}

/** mulberry32 */
export function rng(seed: number, salt = ''): Rng {
  let a = (seed ^ hashString(salt)) >>> 0
  const next = () => {
    a = (a + 0x6d2b79f5) >>> 0
    let t = a
    t = Math.imul(t ^ (t >>> 15), t | 1)
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61)
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
  return {
    next,
    range: (lo, hi) => lo + (hi - lo) * next(),
    pick: (weights) => {
      const total = weights.reduce((s, w) => s + w, 0)
      let r = next() * total
      for (let i = 0; i < weights.length; i++) {
        r -= weights[i]!
        if (r < 0) return i
      }
      return weights.length - 1
    },
  }
}
