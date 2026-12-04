import { parseModsPage } from './mods-protocol';

export type GbFile = {
  id: number; name: string; size: number; version: string; added: number | null; description: string;
  checked_ok: boolean; checked: [string | null, string | null];
};
export type GbPage = {
  id: number; name: string; author: string; version: string; updated: number | null; url: string;
  gone: boolean; rated: boolean; elsewhere: boolean; files: GbFile[];
};
export type GbRoot = { path: string; name: string; what: string; has_code: boolean };
export type GbLayout = { file_id: number; roots: GbRoot[]; programs: number };
export type GbLookup = { status: 'ok'; page: GbPage; file_index: number; layout: GbLayout | null } |
  { status: 'error'; message: string };
export type GbFileResult = { status: 'ok'; layout: GbLayout } | { status: 'error'; message: string };
export type GbInstallResult = { status: 'started' } | { status: 'needs_confirmation'; reasons: ('code' | 'unchecked')[] } |
  { status: 'refused'; reason: string; detail?: string };
export type ModRemoveResult = { status: 'removed'; name: string; kept: string[]; page: ReturnType<typeof parseModsPage> | null } |
  { status: 'refused' | 'failed' | 'game_running'; name: string; detail?: string };
export type ModInstallEnd = {
  outcome: 'complete' | 'failed' | 'cancelled'; targets: string[]; code: boolean; detail?: string;
};

const MAX_FILES = 64;
const MAX_ROOTS = 128;
const MAX_TARGETS = 64;

function record(value: unknown): Record<string, unknown> {
  if (!value || typeof value !== 'object' || Array.isArray(value)) throw new Error('Invalid GameBanana data');
  return value as Record<string, unknown>;
}

function text(value: unknown, limit: number): string {
  if (typeof value !== 'string' || value.length > limit || value.includes('\0')) throw new Error('Invalid GameBanana text');
  return value;
}

function optionalText(value: unknown, limit: number): string | undefined {
  return value === undefined || value === null ? undefined : text(value, limit);
}

function integer(value: unknown): number {
  if (typeof value !== 'number' || !Number.isSafeInteger(value) || value < 0) throw new Error('Invalid GameBanana number');
  return value;
}

function epoch(value: unknown): number | null {
  return value === null || value === undefined ? null : integer(value);
}

function flag(value: unknown): boolean {
  if (typeof value !== 'boolean') throw new Error('Invalid GameBanana flag');
  return value;
}

function check(value: unknown): string | null {
  return value === null ? null : text(value, 64);
}

function list(value: unknown, limit: number): unknown[] {
  if (!Array.isArray(value) || value.length > limit) throw new Error('Invalid GameBanana list');
  return value;
}

function parseFile(value: unknown): GbFile {
  const file = record(value);
  const checked = list(file.checked, 2);
  if (checked.length !== 2) throw new Error('Invalid GameBanana check');
  return { id: integer(file.id), name: text(file.name, 256), size: integer(file.size), version: text(file.version, 64),
    added: epoch(file.added), description: text(file.description, 1024), checked_ok: flag(file.checked_ok),
    checked: [check(checked[0]), check(checked[1])] };
}

function parsePage(value: unknown): GbPage {
  const page = record(value);
  return { id: integer(page.id), name: text(page.name, 256), author: text(page.author, 128),
    version: text(page.version, 64), updated: epoch(page.updated), url: text(page.url, 512),
    gone: flag(page.gone), rated: flag(page.rated), elsewhere: flag(page.elsewhere),
    files: list(page.files, MAX_FILES).map(parseFile) };
}

export function parseGbLayout(value: unknown): GbLayout {
  const layout = record(value);
  return { file_id: integer(layout.file_id), programs: integer(layout.programs),
    roots: list(layout.roots, MAX_ROOTS).map(value => {
      const root = record(value);
      return { path: text(root.path, 512), name: text(root.name, 256), what: text(root.what, 256), has_code: flag(root.has_code) };
    }) };
}

function failure(result: Record<string, unknown>) {
  return { status: 'error' as const, message: text(result.message, 512) };
}

export function parseGbLookup(value: unknown): GbLookup {
  const result = record(value);
  if (result.status === 'error') return failure(result);
  if (result.status !== 'ok') throw new Error('Invalid GameBanana lookup');
  const page = parsePage(result.page);
  const index = integer(result.file_index);
  const layout = result.layout === null ? null : parseGbLayout(result.layout);
  if (page.files.length ? index >= page.files.length : index !== 0) throw new Error('Invalid GameBanana file');
  if (layout && layout.file_id !== page.files[index]?.id) throw new Error('Invalid GameBanana layout');
  return { status: 'ok', page, file_index: index, layout };
}

export function parseGbFile(value: unknown): GbFileResult {
  const result = record(value);
  if (result.status === 'error') return failure(result);
  if (result.status !== 'ok') throw new Error('Invalid GameBanana file');
  return { status: 'ok', layout: parseGbLayout(result.layout) };
}

export function parseGbInstall(value: unknown): GbInstallResult {
  const result = record(value);
  if (result.status === 'started') return { status: 'started' };
  if (result.status === 'needs_confirmation') {
    const reasons = list(result.reasons, 2);
    if (!reasons.length || !reasons.every(reason => reason === 'code' || reason === 'unchecked') ||
        new Set(reasons).size !== reasons.length) throw new Error('Invalid GameBanana warning');
    return { status: 'needs_confirmation', reasons: reasons as ('code' | 'unchecked')[] };
  }
  if (result.status === 'refused') {
    const reason = text(result.reason, 64);
    if (!/^[a-z_]{1,64}$/.test(reason)) throw new Error('Invalid GameBanana refusal');
    return { status: 'refused', reason, detail: optionalText(result.detail, 256) };
  }
  throw new Error('Invalid GameBanana install');
}

export function parseModRemove(value: unknown): ModRemoveResult {
  const result = record(value);
  const name = text(result.name, 255);
  if (result.status === 'removed') {
    const kept = result.kept === undefined ? [] : list(result.kept, 16).map(item => text(item, 255));
    return { status: 'removed', name, kept, page: result.page === null || result.page === undefined ? null : parseModsPage(result.page) };
  }
  if (result.status === 'refused' || result.status === 'failed' || result.status === 'game_running') {
    return { status: result.status, name, detail: optionalText(result.detail, 256) };
  }
  throw new Error('Invalid mod removal');
}

export function parseModInstallEnd(frame: Record<string, unknown>): ModInstallEnd {
  const outcome = frame.outcome;
  if (outcome !== 'complete' && outcome !== 'failed' && outcome !== 'cancelled') throw new Error('Invalid install outcome');
  const targets = frame.targets === undefined ? [] : list(frame.targets, MAX_TARGETS).map(item => text(item, 255));
  return { outcome, targets, code: frame.code === undefined ? false : flag(frame.code),
    detail: optionalText(frame.detail, 256) };
}
