import path from 'node:path';
import { spawn } from 'node:child_process';
import { realpathSync, statSync } from 'node:fs';
import type { PlayWindowReason } from './command-line';
import { absoluteRoot } from './discovery';
import { validVersion } from './update-apply';

export const WORKER_EXIT_MS = 10_000;
const KILL_GRACE_MS = 2_000;

const entryNames: Record<string, readonly string[]> = {
  win32: ['nx2saria.exe', 'nx2navi.exe'],
  linux: ['nx2saria-launcher'],
};

export type RelaunchPlan = { ok: true; entry: string; args: string[]; resolved?: true } |
  { ok: false; reason: 'no_entry' | 'bad_entry' | 'bad_version' };

export type RelaunchOptions = {
  entry: string | undefined;
  root: string | null;
  platform: NodeJS.Platform;
  old: string;
  playWindow?: PlayWindowReason | null;
  isFile?: (file: string) => boolean;
  realpath?: (folder: string) => string;
};

function regularFile(file: string): boolean {
  try { return statSync(file, { throwIfNoEntry: false })?.isFile() === true; } catch { return false; }
}

function sameFolder(first: string, second: string, options: RelaunchOptions): 'text' | 'resolved' | null {
  const kind = options.platform === 'win32' ? path.win32 : path.posix;
  const normal = (text: string) => options.platform === 'win32' ? kind.resolve(text).toLowerCase() : kind.resolve(text);
  if (normal(first) === normal(second)) return 'text';
  const realpath = options.realpath ?? realpathSync.native;
  try { return normal(realpath(first)) === normal(realpath(second)) ? 'resolved' : null; } catch { return null; }
}

export function relaunchPlan(options: RelaunchOptions): RelaunchPlan {
  const { entry, root, platform, old } = options;
  if (!entry) return { ok: false, reason: 'no_entry' };
  if (!validVersion(old)) return { ok: false, reason: 'bad_version' };
  const names = entryNames[platform];
  if (!names || !root || entry.length > 4096 || !absoluteRoot(entry, platform) || !absoluteRoot(root, platform)) {
    return { ok: false, reason: 'bad_entry' };
  }
  const kind = platform === 'win32' ? path.win32 : path.posix;
  const file = kind.resolve(entry);
  const name = platform === 'win32' ? kind.basename(file).toLowerCase() : kind.basename(file);
  const match = sameFolder(kind.dirname(file), root, options);
  if (!names.includes(name) || !match || !(options.isFile ?? regularFile)(file)) {
    return { ok: false, reason: 'bad_entry' };
  }
  const play = options.playWindow === 'mods_build' || options.playWindow === 'no_game' ? ['--play-window', options.playWindow] : [];
  return { ok: true, entry: file, args: ['--continue-update', old, ...play], ...(match === 'resolved' ? { resolved: true as const } : {}) };
}

export function relaunchEnvironment(env: NodeJS.ProcessEnv): NodeJS.ProcessEnv {
  const clean = { ...env };
  delete clean.NX2SARIA_READY_FILE;
  delete clean.NX2SARIA_ENTRY;
  return clean;
}

type Spawner = (command: string, args: string[], options: Record<string, unknown>) => {
  once(event: 'spawn' | 'error', listener: () => void): unknown;
  unref(): void;
};

export function startEntry(plan: Extract<RelaunchPlan, { ok: true }>, env: NodeJS.ProcessEnv, spawner: Spawner = spawn as unknown as Spawner): Promise<'spawned' | 'failed'> {
  return new Promise(resolve => {
    let child: ReturnType<Spawner>;
    try {
      child = spawner(plan.entry, plan.args, { detached: true, stdio: 'ignore', cwd: path.dirname(plan.entry), env: relaunchEnvironment(env) });
    } catch {
      resolve('failed');
      return;
    }
    child.once('error', () => resolve('failed'));
    child.once('spawn', () => {
      child.unref();
      resolve('spawned');
    });
  });
}

export type Stoppable = { closed(): Promise<void>; kill(): void };

export async function waitForWorkerExit(worker: Stoppable, limitMs = WORKER_EXIT_MS): Promise<'exited' | 'killed'> {
  let timer: NodeJS.Timeout | undefined;
  const expired = new Promise<'killed'>(resolve => { timer = setTimeout(() => resolve('killed'), limitMs); });
  const outcome = await Promise.race([worker.closed().then(() => 'exited' as const), expired]);
  clearTimeout(timer);
  if (outcome === 'killed') {
    worker.kill();
    let last: NodeJS.Timeout | undefined;
    await Promise.race([worker.closed(), new Promise<void>(resolve => { last = setTimeout(resolve, KILL_GRACE_MS); })]);
    clearTimeout(last);
  }
  return outcome;
}
