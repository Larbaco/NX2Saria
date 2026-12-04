import { statSync } from 'node:fs';
import path from 'node:path';

export const appUserModelId = 'NX2Saria.Launcher';

export function windowIcon(appFolder: string): string | null {
  const file = path.join(appFolder, 'runtime', 'nx2saria.ico');
  return statSync(file, { throwIfNoEntry: false })?.isFile() ? file : null;
}
