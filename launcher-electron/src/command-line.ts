import { absoluteRoot } from './discovery';

export type StartupArguments = { uninstall: 'absent' | 'accepted' | 'invalid'; from: string | null; fromState: 'absent' | 'accepted' | 'invalid' };

export function startupArguments(args: readonly string[], platform: NodeJS.Platform): StartupArguments {
  const uninstall = args.filter(arg => arg === '--uninstall' || arg.startsWith('--uninstall='));
  const values: (string | undefined)[] = [];
  args.forEach((arg, index) => {
    if (arg === '--from') values.push(args[index + 1]);
    else if (arg.startsWith('--from=')) values.push(arg.slice('--from='.length));
  });
  const [value] = values;
  const folder = values.length === 1 && value && value.length <= 4096 && absoluteRoot(value, platform) ? value : null;
  return {
    uninstall: !uninstall.length ? 'absent' : uninstall.every(arg => arg === '--uninstall') ? 'accepted' : 'invalid',
    from: folder,
    fromState: !values.length ? 'absent' : folder ? 'accepted' : 'invalid',
  };
}
