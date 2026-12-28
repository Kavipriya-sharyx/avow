import { describe, expect, it } from 'vitest';
import { isPublicAddress, publicFetch } from '../src/public-fetch.js';

describe('publicFetch', () => {
  it('refuses private, loopback, link-local and IPv4-embedding addresses', () => {
    for (const ip of ['127.0.0.1', '10.1.2.3', '172.16.0.1', '192.168.1.1', '169.254.169.254', '100.64.0.1', '0.0.0.0', '224.0.0.1', '255.255.255.255',
      '::1', '::', 'fe80::1', 'fd00::1', '::ffff:127.0.0.1', '64:ff9b::7f00:1', '2002:7f00:1::1', 'not-an-ip']) {
      expect(isPublicAddress(ip), ip).toBe(false);
    }
  });

  it('allows public addresses', () => {
    for (const ip of ['1.1.1.1', '8.8.8.8', '2606:4700:4700::1111']) expect(isPublicAddress(ip), ip).toBe(true);
  });

  it('refuses a name that resolves to loopback, at connect time', async () => {
    await expect(publicFetch('https://localhost/.well-known/avow/revoked.json')).rejects.toThrow(/non-public/);
  });

  it('refuses non-https URLs', async () => {
    await expect(publicFetch('http://example.com/')).rejects.toThrow(/refusing http/);
  });
});
