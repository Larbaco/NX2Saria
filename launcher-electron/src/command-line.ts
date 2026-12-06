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

export type ValueState = 'absent' | 'accepted' | 'invalid';
export type UpdateArguments = { continueUpdate: string | null; continueUpdateState: ValueState; rolledBack: string | null; rolledBackState: ValueState };

const versionText = /^v?\d+(?:\.\d+)*(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$/;

function versionValue(args: readonly string[], flag: string): { value: string | null; state: ValueState } {
  const values: (string | undefined)[] = [];
  args.forEach((arg, index) => {
    if (arg === flag) values.push(args[index + 1]);
    else if (arg.startsWith(`${flag}=`)) values.push(arg.slice(flag.length + 1));
  });
  if (!values.length) return { value: null, state: 'absent' };
  const [value] = values;
  const accepted = values.length === 1 && value !== undefined && value.length <= 64 && versionText.test(value);
  return { value: accepted ? value! : null, state: accepted ? 'accepted' : 'invalid' };
}

export function updateArguments(args: readonly string[]): UpdateArguments {
  const continued = versionValue(args, '--continue-update');
  const rolled = versionValue(args, '--rolled-back');
  return { continueUpdate: continued.value, continueUpdateState: continued.state, rolledBack: rolled.value, rolledBackState: rolled.state };
}

export type PlayWindowReason = 'no_game' | 'mods_build';
export type PlayWindowArgument = { reason: PlayWindowReason | null; state: ValueState };

export function playWindowArgument(args: readonly string[]): PlayWindowArgument {
  const values: (string | undefined)[] = [];
  args.forEach((arg, index) => {
    if (arg === '--play-window') values.push(args[index + 1]);
    else if (arg.startsWith('--play-window=')) values.push(arg.slice('--play-window='.length));
  });
  if (!values.length) return { reason: null, state: 'absent' };
  const [value] = values;
  const accepted = values.length === 1 && (value === 'no_game' || value === 'mods_build');
  return { reason: accepted ? value as PlayWindowReason : null, state: accepted ? 'accepted' : 'invalid' };
}
