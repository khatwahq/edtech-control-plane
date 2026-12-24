import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';
import { AUDIT_ACTION_AR } from './auditActions';

const catalog = readFileSync(resolve(import.meta.dirname, '../../../backend/audit/catalog.py'), 'utf8');
const keys = [...catalog.matchAll(/_register\(\s*"([^"]+)"/g)].map((m) => m[1] as string);

// Keys whose backend PR is not in this branch's catalog yet (CPB #238 and #239). Their Arabic is here ahead of the merge;
// delete an entry once the key is in the catalog (the test then checks it like the rest).
const PENDING = new Set(['features.powered_by_set', 'client.server_marked_live']);

describe('AUDIT_ACTION_AR', () => {
  it('finds the catalog keys', () => {
    expect(keys.length).toBeGreaterThan(200);
  });
  it('has an entry for every registered action', () => {
    expect(keys.filter((k) => !(k in AUDIT_ACTION_AR))).toEqual([]);
  });
  it('has no extra keys', () => {
    const set = new Set(keys);
    expect(Object.keys(AUDIT_ACTION_AR).filter((k) => !set.has(k) && !PENDING.has(k))).toEqual([]);
  });
  it('has non-empty Arabic text for every key', () => {
    for (const [k, v] of Object.entries(AUDIT_ACTION_AR)) {
      expect(v.trim(), k).not.toBe('');
      expect(/[\u0600-\u06FF]/.test(v), k).toBe(true);
    }
  });
});
