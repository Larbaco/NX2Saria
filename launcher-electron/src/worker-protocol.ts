import { validVersion } from './update-apply';

export const PROTOCOL_VERSION = 1;

export type WorkerHandshake = {
  protocol: number;
  version: string;
  lock: 'held' | 'unavailable';
  capabilities: string[];
  update_waiting: boolean;
  continueUpdate?: string;
};

export function parseHandshake(input: unknown): WorkerHandshake {
  if (!input || typeof input !== 'object' || Array.isArray(input)) throw new Error('Invalid worker handshake');
  const value = input as Record<string, unknown>;
  if (value.protocol !== PROTOCOL_VERSION || typeof value.version !== 'string' || !value.version ||
      (value.lock !== 'held' && value.lock !== 'unavailable') || !Array.isArray(value.capabilities) ||
      !value.capabilities.every(item => typeof item === 'string') || typeof value.update_waiting !== 'boolean') {
    throw new Error('Invalid worker handshake');
  }
  if (value.continue_update !== undefined && !validVersion(value.continue_update)) throw new Error('Invalid worker handshake');
  return { protocol: PROTOCOL_VERSION, version: value.version, lock: value.lock,
    capabilities: value.capabilities, update_waiting: value.update_waiting,
    ...(value.continue_update !== undefined ? { continueUpdate: value.continue_update as string } : {}) };
}

export type PlayResult = { status: 'started' | 'not_built' | 'rebuild_required' | 'own_game' | 'external_game' | 'rebuild' | 'building' | 'declined' } |
  { status: 'memory'; attempt: number; memory: { remaining: number; need: number | null; unbounded: boolean; ram?: number; commit?: boolean } };

export function parsePlayResult(input: unknown): PlayResult {
  if (!input || typeof input !== 'object' || Array.isArray(input)) throw new Error('Invalid Play result');
  const value = input as Record<string, unknown>;
  if (['started', 'not_built', 'rebuild_required', 'own_game', 'external_game', 'rebuild', 'building', 'declined'].includes(value.status as string)) {
    return { status: value.status } as PlayResult;
  }
  if (value.status !== 'memory' || !Number.isSafeInteger(value.attempt) || (value.attempt as number) < 1 ||
      !value.memory || typeof value.memory !== 'object' || Array.isArray(value.memory)) throw new Error('Invalid Play result');
  const memory = value.memory as Record<string, unknown>;
  if (typeof memory.remaining !== 'number' || !Number.isFinite(memory.remaining) || memory.remaining < 0 ||
      typeof memory.unbounded !== 'boolean' ||
      (memory.unbounded ? memory.need !== null : typeof memory.need !== 'number' || !Number.isFinite(memory.need))) {
    throw new Error('Invalid Play result');
  }
  const view = { remaining: memory.remaining, need: memory.need as number | null, unbounded: memory.unbounded };
  if (memory.ram === undefined && memory.commit === undefined) {
    return { status: 'memory', attempt: value.attempt as number, memory: view };
  }
  if (typeof memory.ram !== 'number' || !Number.isFinite(memory.ram) || memory.ram <= 0 || typeof memory.commit !== 'boolean') {
    throw new Error('Invalid physical memory warning');
  }
  return { status: 'memory', attempt: value.attempt as number, memory: { ...view, ram: memory.ram, commit: memory.commit } };
}

export type UpdateCheck = { status: 'available' | 'up_to_date'; version: string; notes: string[]; held?: true } |
  { status: 'no_release' | 'failed' | 'superseded' };

export function parseUpdateCheck(value: unknown): UpdateCheck {
  if (!value || typeof value !== 'object') throw new Error('Invalid update result');
  const result = value as Record<string, unknown>;
  const status = result.status;
  if (status === 'no_release' || status === 'failed' || status === 'superseded') return { status };
  if ((status !== 'available' && status !== 'up_to_date') || typeof result.version !== 'string' ||
      result.version.length > 64 || !/^v?[0-9]+(?:\.[0-9]+)*(?:-[0-9A-Za-z.-]+)?$/.test(result.version) ||
      !Array.isArray(result.notes) || result.notes.length > 20 ||
      !result.notes.every(line => typeof line === 'string' && line.length <= 512) ||
      (result.held !== undefined && (result.held !== true || status !== 'available'))) throw new Error('Invalid update result');
  return { status, version: result.version, notes: result.notes, ...(result.held ? { held: true as const } : {}) };
}

export type UpdateInfo = { staged: string | null; last: { update: UpdateCheck; age: number; channel: 'stable' | 'preview' } | null };

export function parseUpdateInfo(value: unknown): UpdateInfo {
  if (!value || typeof value !== 'object' || Array.isArray(value)) throw new Error('Invalid update info');
  const info = value as Record<string, unknown>;
  const label = /^v?[0-9]+(?:\.[0-9]+)*(?:-[0-9A-Za-z.-]+)?$/;
  if (info.staged !== null && (typeof info.staged !== 'string' || info.staged.length > 64 || !label.test(info.staged))) {
    throw new Error('Invalid update info');
  }
  let last: UpdateInfo['last'] = null;
  if (info.last !== null) {
    const entry = info.last as Record<string, unknown> | undefined;
    if (!entry || typeof entry !== 'object' || !Number.isSafeInteger(entry.age) || (entry.age as number) < 0 ||
        (entry.channel !== 'stable' && entry.channel !== 'preview')) throw new Error('Invalid update info');
    last = { update: parseUpdateCheck(entry.update), age: entry.age as number, channel: entry.channel };
  }
  return { staged: info.staged as string | null, last };
}
