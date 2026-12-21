/**
 * A sliding-window rate limiter, per key (IP or issuer): at most `max` calls in ANY window of
 * `windowSeconds`, so a burst at the end of one window cannot be followed by another at the start
 * of the next. Keeps up to `max` timestamps per key. Enough for one registry node; use a shared
 * store for several.
 */
export function rateLimiter(max: number, windowSeconds: number) {
  const hits = new Map<string, number[]>();
  return (key: string, now = Date.now() / 1000): boolean => {
    const from = now - windowSeconds;
    let h = hits.get(key);
    if (h) {
      let i = 0;
      while (i < h.length && h[i] <= from) i++;
      if (i) h.splice(0, i);
    } else {
      if (hits.size >= 50_000) for (const [k, v] of hits) if (!v.length || v[v.length - 1] <= from) hits.delete(k);
      h = [];
      hits.set(key, h);
    }
    if (h.length >= max) return false;
    h.push(now);
    return true;
  };
}
