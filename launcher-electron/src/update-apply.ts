const versionText = /^v?[0-9]+(?:\.[0-9]+)*(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$/;
const nonceText = /^[0-9a-f]{32}$/;

export const refusals = ['game_running', 'busy', 'recovery_pending', 'not_staged', 'failed', 'unavailable'] as const;
export type ApplyRefusal = typeof refusals[number];
export type ApplyResult = { status: ApplyRefusal | 'waiting' } | { status: 'applied'; version: string; old: string; nonce: string };
export type UpdateApplied = { version: string; old: string; nonce: string };
export type ApplyFailureReason = 'stage_failed' | 'apply_failed';
export type UpdateApplyFailed = { version: string; reason: ApplyFailureReason };

export function validVersion(value: unknown): value is string {
  return typeof value === 'string' && value.length <= 64 && versionText.test(value);
}

export function applyRequestVersion(value: unknown): string | null {
  return validVersion(value) ? value : null;
}

function record(input: unknown, what: string): Record<string, unknown> {
  if (!input || typeof input !== 'object' || Array.isArray(input)) throw new Error(`Invalid ${what}`);
  return input as Record<string, unknown>;
}

export function parseUpdateApplied(input: unknown): UpdateApplied {
  const value = record(input, 'update applied');
  if (!validVersion(value.version) || !validVersion(value.old) || typeof value.nonce !== 'string' || !nonceText.test(value.nonce)) {
    throw new Error('Invalid update applied');
  }
  return { version: value.version, old: value.old, nonce: value.nonce };
}

export function parseApplyResult(input: unknown): ApplyResult {
  const value = record(input, 'apply result');
  if (value.status === 'applied') return { status: 'applied', ...parseUpdateApplied(value) };
  if (value.status === 'waiting') return { status: 'waiting' };
  if ((refusals as readonly unknown[]).includes(value.status)) return { status: value.status as ApplyRefusal };
  throw new Error('Invalid apply result');
}

export function parseApplyFailure(input: unknown): UpdateApplyFailed {
  const value = record(input, 'apply failure');
  if (!validVersion(value.version) || (value.reason !== 'stage_failed' && value.reason !== 'apply_failed')) {
    throw new Error('Invalid apply failure');
  }
  return { version: value.version, reason: value.reason };
}

export const cardStates = ['preparing', 'ready', 'installing', 'waiting', 'restarting', 'rebuilding', 'failed', 'restart_failed'] as const;
export type CardState = typeof cardStates[number];

export function cardShown(state: unknown, version: unknown): { state: CardState; version: string } | null {
  if (!(cardStates as readonly unknown[]).includes(state) || (version !== '' && !validVersion(version))) return null;
  return { state: state as CardState, version: version as string };
}
