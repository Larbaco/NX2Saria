import path from 'node:path';
import { closeSync, fsyncSync, openSync, renameSync, statSync, unlinkSync, writeSync } from 'node:fs';
import { absoluteRoot } from './discovery';

export type ReadyContent = 'ready' | 'busy';
export type ReadyResult = 'written' | 'busy' | 'invalid_path' | 'failed';
export type HandshakeOutcome = 'ok' | 'busy';

const nonceName = /^[0-9a-f]{32}$/;

function flavor(platform: NodeJS.Platform) {
  return platform === 'win32' ? path.win32 : path.posix;
}

export function readyMarkerPath(value: string | undefined, root: string, platform: NodeJS.Platform): string | null {
  if (!value || value.length > 4096 || !absoluteRoot(value, platform) || !absoluteRoot(root, platform)) return null;
  const kind = flavor(platform);
  const normal = platform === 'win32' ? (text: string) => kind.resolve(text).toLowerCase() : (text: string) => kind.resolve(text);
  const file = kind.resolve(value);
  if (!nonceName.test(kind.basename(file))) return null;
  return normal(kind.dirname(file)) === normal(kind.join(root, 'data', 'ready')) ? file : null;
}

export function writeReadyMarker(value: string | undefined, root: string, content: ReadyContent, platform: NodeJS.Platform = process.platform): ReadyResult {
  const file = readyMarkerPath(value, root, platform);
  if (!file) return 'invalid_path';
  const temporary = `${file}.marker.tmp`;
  let descriptor: number | null = null;
  try {
    descriptor = openSync(temporary, 'w', 0o600);
    writeSync(descriptor, `${content}\n`);
    fsyncSync(descriptor);
    closeSync(descriptor);
    descriptor = null;
    renameSync(temporary, file);
    return content === 'busy' ? 'busy' : 'written';
  } catch {
    if (descriptor !== null) {
      try { closeSync(descriptor); } catch {}
    }
    try { unlinkSync(temporary); } catch {}
    return 'failed';
  }
}

export type ConfirmationOptions = {
  file: string | undefined;
  platform: NodeJS.Platform;
  elapsedMs: () => number;
  log: (line: string) => void;
  write?: typeof writeReadyMarker;
};

export type Confirmation = {
  active: boolean;
  handshake(root: string, outcome: HandshakeOutcome): void;
  windowShown(): void;
  rendererReady(): void;
};

export function createConfirmation(options: ConfirmationOptions): Confirmation {
  const write = options.write ?? writeReadyMarker;
  let handshake: { root: string; outcome: HandshakeOutcome } | null = null;
  let shown = false;
  let rendered = false;
  let done = false;
  function settle() {
    if (done || !options.file || !handshake || !shown || !rendered) return;
    done = true;
    const { root, outcome } = handshake;
    let trial = 'none';
    try {
      if (statSync(path.join(root, 'data', 'update-trial.txt'), { throwIfNoEntry: false })?.isFile()) trial = 'present';
    } catch {}
    const result = write(options.file, root, outcome === 'busy' ? 'busy' : 'ready', options.platform);
    options.log(`confirmed trial=${trial} result=${result} ms=${Math.max(0, Math.round(options.elapsedMs()))}`);
  }
  return {
    active: Boolean(options.file),
    handshake(root, outcome) {
      if (!handshake || (handshake.outcome === 'busy' && outcome === 'ok')) handshake = { root, outcome };
      settle();
    },
    windowShown() { shown = true; settle(); },
    rendererReady() { rendered = true; settle(); },
  };
}
