import { describe, expect, it } from 'vitest';
import { rateLimiter } from '../src/limits.js';

describe('rateLimiter', () => {
  it('allows at most max calls in any window, including across a window boundary', () => {
    const allow = rateLimiter(3, 60);
    expect([allow('ip', 59), allow('ip', 59.5), allow('ip', 59.9)]).toEqual([true, true, true]);
    // A fixed window starting at 0 would reset at 60 and allow 3 more here: 6 calls in 2 seconds.
    expect(allow('ip', 60.1)).toBe(false);
    expect(allow('ip', 61)).toBe(false);
    expect(allow('ip', 119.1)).toBe(true); // the call at 59 has left the window
    expect(allow('ip', 119.2)).toBe(false);
  });

  it('counts keys separately', () => {
    const allow = rateLimiter(1, 60);
    expect(allow('a', 0)).toBe(true);
    expect(allow('b', 0)).toBe(true);
    expect(allow('a', 1)).toBe(false);
  });

  it('never allows more than max in any 60-second span under steady pressure', () => {
    const allow = rateLimiter(10, 60);
    const ok: number[] = [];
    for (let t = 0; t < 600; t += 0.7) if (allow('x', t)) ok.push(t);
    for (const t of ok) expect(ok.filter((u) => u > t - 60 && u <= t).length).toBeLessThanOrEqual(10);
    expect(ok.length).toBeGreaterThanOrEqual(90);
  });
});
