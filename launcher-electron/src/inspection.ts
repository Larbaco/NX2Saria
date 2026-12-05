import { parseUpdateInfo, type UpdateInfo } from './worker-protocol';
type Recovery = { state: 'alive' | 'interrupted' | 'unverified'; kind: 'install' | 'rebuild' | 'update' | 'other' };
type FirstRunPreferences = { channel: 'stable' | 'preview'; auto_check: boolean; desktop_shortcut: boolean | null };
type FirstRunRequirements = { status: string; message?: string };
type WriteWatch = { verdict: 'old' | 'refused'; release: string; required: string; reason: string };
type RolledBack = { version: string; current: string };
export type Inspection = { write_watch?: WriteWatch; rolled_back?: RolledBack; status: string; reason?: string; rebuild_required?: true; build_version?: string; app_version?: string; root?: string; game_dir?: string | null; job_marker_present?: boolean; game_running?: true | null; hide_while_playing?: boolean | null; recovery?: Recovery; first_run_preferences?: FirstRunPreferences; first_run_requirements?: FirstRunRequirements; update_info?: UpdateInfo; update_apply?: true; update_job?: true };
const statuses = new Set(['ready', 'not_ready', 'not_configured', 'inspection_error']);
export function parseInspection(data: unknown): Inspection {
  if (!data || typeof data !== 'object') throw new Error();
  const value = data as Record<string, unknown>;
  if (typeof value.status !== 'string' || !statuses.has(value.status) || typeof value.root !== 'string' || typeof value.job_marker_present !== 'boolean' || (value.game_running !== null && value.game_running !== true) || (value.hide_while_playing !== null && typeof value.hide_while_playing !== 'boolean') || (value.game_dir !== null && typeof value.game_dir !== 'string')) throw new Error();
  if (value.rebuild_required !== undefined && (value.rebuild_required !== true || value.status !== 'ready')) throw new Error();
  const version = /^v?\d+(?:\.\d+)*(?:-[0-9A-Za-z.-]+)?$/;
  const built = value.build_version;
  const app = value.app_version;
  if ((built !== undefined || app !== undefined) &&
      (value.rebuild_required !== true || typeof built !== 'string' || typeof app !== 'string' ||
        built.length > 64 || app.length > 64 || !version.test(built) || !version.test(app))) throw new Error();
  let recovery: Recovery | undefined;
  if (value.recovery !== undefined) {
    const result = value.recovery as Record<string, unknown> | null;
    if (!result || (result.state !== 'alive' && result.state !== 'interrupted' && result.state !== 'unverified') ||
        (result.kind !== 'install' && result.kind !== 'rebuild' && result.kind !== 'update' && result.kind !== 'other')) {
      throw new Error();
    }
    recovery = { state: result.state, kind: result.kind };
  }
  let preferences: FirstRunPreferences | undefined;
  if (value.first_run_preferences !== undefined) {
    const result = value.first_run_preferences as Record<string, unknown> | null;
    if (!result || (result.channel !== 'stable' && result.channel !== 'preview') ||
        typeof result.auto_check !== 'boolean' || (result.desktop_shortcut !== null && typeof result.desktop_shortcut !== 'boolean')) {
      throw new Error();
    }
    preferences = { channel: result.channel, auto_check: result.auto_check, desktop_shortcut: result.desktop_shortcut };
  }
  let requirements: FirstRunRequirements | undefined;
  if (value.first_run_requirements !== undefined) {
    const result = value.first_run_requirements as Record<string, unknown> | null;
    if (!result || typeof result.status !== 'string' || !['ready', 'runtime_zstd_missing', 'linux_tools_missing',
        'linux_check_failed'].includes(result.status)) throw new Error();
    if (result.status === 'linux_tools_missing' && (typeof result.message !== 'string' || result.message.length > 4096)) {
      throw new Error();
    }
    requirements = { status: result.status, ...(result.status === 'linux_tools_missing' && typeof result.message === 'string'
      ? { message: result.message } : {}) };
  }
  const updateInfo = value.update_info === undefined || value.status !== 'ready' ? undefined : parseUpdateInfo(value.update_info);
  let writeWatch: WriteWatch | undefined;
  if (value.write_watch !== undefined) {
    const result = value.write_watch as Record<string, unknown> | null;
    if (!result || (result.verdict !== 'old' && result.verdict !== 'refused') ||
        typeof result.release !== 'string' || result.release.length > 64 ||
        typeof result.required !== 'string' || !version.test(result.required) ||
        typeof result.reason !== 'string' || result.reason.length > 128) throw new Error();
    writeWatch = { verdict: result.verdict, release: result.release, required: result.required, reason: result.reason };
  }
  let rolledBack: RolledBack | undefined;
  if (value.rolled_back !== undefined) {
    const result = value.rolled_back as Record<string, unknown> | null;
    if (!result || typeof result.version !== 'string' || typeof result.current !== 'string' ||
        result.version.length > 64 || result.current.length > 64 ||
        !version.test(result.version) || !version.test(result.current)) throw new Error();
    rolledBack = { version: result.version, current: result.current };
  }
  return { ...(writeWatch ? { write_watch: writeWatch } : {}), ...(rolledBack ? { rolled_back: rolledBack } : {}), status: value.status, root: value.root, game_dir: value.game_dir as string | null, job_marker_present: value.job_marker_present as boolean, game_running: value.game_running as true | null, hide_while_playing: value.hide_while_playing as boolean | null, ...(typeof value.reason === 'string' ? { reason: value.reason } : {}), ...(value.rebuild_required === true ? { rebuild_required: true as const } : {}), ...(typeof built === 'string' && typeof app === 'string' ? { build_version: built, app_version: app } : {}), ...(recovery ? { recovery } : {}), ...(preferences ? { first_run_preferences: preferences } : {}), ...(requirements ? { first_run_requirements: requirements } : {}), ...(updateInfo ? { update_info: updateInfo } : {}) };
}
