import { app, BrowserWindow, clipboard, dialog, ipcMain } from 'electron';
import { readFileSync, statSync } from 'node:fs';
import path from 'node:path';
import { playWindowArgument, startupArguments, updateArguments, type PlayWindowReason } from './command-line';
import { createConfirmation } from './ready-marker';
import { localeChoice, systemLocale, translateMessage, type LanguageChoice } from './locale';
import { messageTables } from './messages';
import { parseAppearance, validAppearancePreference } from './appearance-protocol';
import { parseInstalledSettings, validLauncherChoice, validSetting } from './installed-settings';
import { parseModAction, parseModsPage } from './mods-protocol';
import { parseGbFile, parseGbInstall, parseGbLookup, parseModInstallEnd, parseModRemove, type GbLayout } from './gamebanana-protocol';
import { parseCrashOffer, parseReportsView, readReportPreview, readWorkerBytes } from './reports-protocol';
import { parseInspection, type Inspection } from './inspection';
import { parseJobReport, type JobView } from './job-protocol';
import { openWorker, WorkerRequestError, type WorkerClient, type WorkerStartup } from './worker-client';
import { parsePlayResult, parseUpdateCheck, type PlayResult } from './worker-protocol';
import { applyRequestVersion, cardShown, parseApplyResult, type UpdateApplied } from './update-apply';
import { relaunchPlan, startEntry, waitForWorkerExit, WORKER_EXIT_MS } from './update-relaunch';
import { defaultRoots, discoverRoot, explicitLauncherRoot, findDefaultRoot, queryWindowsRoots, type DiscoverySource } from './discovery';
import { InstallationRuntimeError, packageKind, runtimePaths } from './runtime-paths';
import { appUserModelId, windowIcon } from './window-identity';
import { createDevelopmentLog, type DevelopmentLog } from './dev-log';

const STEAM_REUSE_MS = 10_000;
const buildActions = ['install', 'rebuild'] as const;
type BuildAction = typeof buildActions[number];
type RunningTask = BuildAction | 'update';
const CARD_LINE_LIMIT = 24;

const startedAt = new Date();
let build = 'unknown';
try { build = readFileSync(path.join(__dirname, 'build-id.txt'), 'utf8').trim(); } catch {}
if (process.platform === 'win32') app.setAppUserModelId(appUserModelId);
app.whenReady().then(() => {
  const detectedLocale = systemLocale(app.isPackaged || !process.env.NX2SARIA_TEST_LOCALE
    ? app.getPreferredSystemLanguages() : [process.env.NX2SARIA_TEST_LOCALE]);
  let currentLocale = detectedLocale;
  function tr(message: string, values: Record<string, string | number | undefined> = {}) {
    return translateMessage(messageTables[currentLocale], message, values);
  }
  function languageState(choice: LanguageChoice, writable: boolean) {
    currentLocale = choice === 'automatic' ? detectedLocale : choice;
    return { choice, writable, locale: currentLocale, messages: messageTables[currentLocale] };
  }
  const window = new BrowserWindow({ width: 1040, height: 720, minWidth: 720, minHeight: 500, webPreferences: { preload: path.join(__dirname, 'preload.js'), contextIsolation: true, sandbox: true, nodeIntegration: false } });
  let worker: WorkerClient | null = null;
  let state: Inspection | null = null;
  let playing = false;
  let uninstalling = false;
  let buildAction: RunningTask | null = null;
  let selectedRoot: string | null = null;
  let updateJobOwner: WorkerClient | null = null;
  let applying: { version: string; old: string; root: string | null; playWindow: PlayWindowReason | null; trying: boolean } | null = null;
  let applyPending = false;
  const cardLogged = new Set<string>();
  let modTask: 'mod_install' | 'mod_update' | null = null;
  let modOffers: { owner: WorkerClient; files: Map<string, Set<number>> } | null = null;
  let gbLookedUp: { owner: WorkerClient; modId: number; fileIds: Set<number>; roots: Map<number, Set<string>> } | null = null;
  let lastJob: { task: string; failed: boolean; shown: boolean } | null = null;
  let gameSpawned = false;
  let hidden = false;
  let shown = window.isVisible();
  let log: DevelopmentLog | null = null;
  let logRoot: string | null = null;
  let messageSequence = 0;
  let pendingPlayMessage: number | null = null;
  let questionOwner: WorkerClient | null = null;
  let crashOwner: WorkerClient | null = null;
  let closingReport = false;
  let viewLines = 0;
  let windowLoaded = false;
  let layoutLoggedFor: DevelopmentLog | null = null;
  let packageLoggedFor: DevelopmentLog | null = null;
  const kind = packageKind(app.isPackaged, process.resourcesPath);
  const commandLine = startupArguments(process.argv.slice(app.isPackaged ? 1 : 2), process.platform);
  if (commandLine.from) {
    let folder = false;
    try { folder = statSync(commandLine.from).isDirectory(); } catch {}
    if (!folder) {
      commandLine.from = null;
      commandLine.fromState = 'invalid';
    }
  }
  const updateLine = updateArguments(process.argv.slice(app.isPackaged ? 1 : 2));
  const playWindowLine = playWindowArgument(process.argv.slice(app.isPackaged ? 1 : 2));
  let playWindowReason: string | null = playWindowLine.reason;
  let playWindowOutcome = false;
  let playWindowOwed = commandLine.uninstall === 'accepted' ? null : playWindowLine.reason;
  let pendingStartup: WorkerStartup | null = updateLine.continueUpdate || updateLine.rolledBack
    ? { continueUpdate: updateLine.continueUpdate, rolledBack: updateLine.rolledBack } : null;
  const confirmation = createConfirmation({
    file: process.env.NX2SARIA_READY_FILE,
    platform: process.platform,
    elapsedMs: () => process.uptime() * 1000,
    log: line => log?.write('launcher', line),
  });
  let argumentsLoggedFor: DevelopmentLog | null = null;
  let updateArgumentsLoggedFor: DevelopmentLog | null = null;
  let playWindowLoggedFor: DevelopmentLog | null = null;
  let sourceLoggedFor: DevelopmentLog | null = null;
  let identityLoggedFor: DevelopmentLog | null = null;
  function applyWindowIdentity(appFolder: string) {
    if (process.platform !== 'win32') return;
    const icon = windowIcon(appFolder);
    if (icon) window.setIcon(icon);
    if (!log || identityLoggedFor === log) return;
    identityLoggedFor = log;
    log.write('window', `identity app_id=${appUserModelId} icon=${icon ? 'set' : 'missing'}`);
  }
  let uninstallPending = commandLine.uninstall === 'accepted';
  let commandUninstall = false;
  let screen = 'home';
  let modsJob = false;
  const screenNames = ['first_run', 'uninstall'];
  const noticesLogged = new Set<string>();
  const viewNames = ['home', 'saves', 'mods', 'steam', 'appearance', 'settings'];
  const viewSources = ['mouse', 'key', 'pad'];
  const viewLineLimit = 40;
  function logPackage() {
    if (!log || packageLoggedFor === log) return;
    packageLoggedFor = log;
    log.write('window', `package=${kind}`);
  }
  function logLayout() {
    if (!log || !windowLoaded || layoutLoggedFor === log) return;
    layoutLoggedFor = log;
    log.write('window', 'layout=views');
  }
  function logArguments() {
    if (!log) return;
    if (argumentsLoggedFor !== log && (commandLine.uninstall !== 'absent' || commandLine.fromState !== 'absent')) {
      argumentsLoggedFor = log;
      log.write('args', `uninstall=${commandLine.uninstall} from=${commandLine.fromState}`);
    }
    if (updateArgumentsLoggedFor !== log && (updateLine.continueUpdateState !== 'absent' || updateLine.rolledBackState !== 'absent')) {
      updateArgumentsLoggedFor = log;
      const shown = (value: string | null, state: string) => state === 'accepted' ? value : state;
      log.write('args', `continue_update=${shown(updateLine.continueUpdate, updateLine.continueUpdateState)} rolled_back=${shown(updateLine.rolledBack, updateLine.rolledBackState)}`);
    }
    if (playWindowLoggedFor !== log && playWindowLine.state !== 'absent') {
      playWindowLoggedFor = log;
      log.write('args', `play_window=${playWindowLine.reason ?? playWindowLine.state}`);
    }
  }
  function logSource(kind: string) {
    if (!log || sourceLoggedFor === log) return;
    sourceLoggedFor = log;
    log.write('launcher', `source=${kind}`);
  }
  window.webContents.once('did-finish-load', () => {
    windowLoaded = true;
    logPackage();
    logLayout();
  });
  window.once('ready-to-show', () => confirmation.windowShown());
  window.once('show', () => {
    if (!shown) log?.write('window', 'shown');
    shown = true;
  });
  function attachLog(root: string) {
    if (logRoot !== root) {
      log = null;
      logRoot = root;
    }
    if (!log && findDefaultRoot([root])) {
      log = createDevelopmentLog(root, process.platform, build, startedAt);
      if (shown) log?.write('window', 'shown');
      logPackage();
      logLayout();
      logArguments();
      noticesLogged.clear();
    }
  }
  function restoreWindow() {
    if (!window.isDestroyed() && hidden) {
      window.show();
      window.focus();
      log?.write('window', window.isVisible() ? 'restored' : 'restore_failed');
    }
    hidden = false;
  }
  function expectPlayMessage(): number {
    pendingPlayMessage = ++messageSequence;
    return pendingPlayMessage;
  }
  function notifyPlayEnded(result: object) {
    if (!window.isDestroyed()) window.webContents.send('play-ended', { ...result, messageId: expectPlayMessage() });
  }
  async function finishBuild(active: WorkerClient, outcome: string) {
    const action = buildAction;
    if (!action) return;
    if (worker === active) {
      let refreshed: Inspection | null = null;
      try { refreshed = parseInspection(await active.request('inspect')); } catch {}
      if (worker !== active) return;
      state = refreshed;
    }
    log?.write(action === 'update' ? 'update' : action, `${action === 'update' ? 'job ' : ''}ended outcome=${outcome}`);
    buildAction = null;
    playing = false;
    if (!window.isDestroyed()) window.webContents.send('build-ended', { action, outcome, state: settingsView(state) });
  }
  async function finishModInstall(active: WorkerClient, frame: Record<string, unknown>) {
    const task = modTask;
    if (!task) return;
    let ended: ReturnType<typeof parseModInstallEnd> = { outcome: frame.outcome === 'cancelled' ? 'cancelled' : 'failed', targets: [], code: false };
    try { ended = parseModInstallEnd(frame); } catch {}
    if (worker === active) {
      let refreshed: Inspection | null = null;
      try { refreshed = parseInspection(await active.request('inspect')); } catch {}
      if (worker !== active) return;
      state = refreshed;
    }
    const kind = task === 'mod_update' ? 'update' : 'install';
    log?.write('mods', `gamebanana ${kind} ended outcome=${ended.outcome} targets=${ended.targets.length} code=${ended.code ? 'yes' : 'no'}`);
    modTask = null;
    playing = false;
    if (!window.isDestroyed()) window.webContents.send('mod-install-ended', { ...ended, task, state: settingsView(state) });
  }
  function firstRunAvailable(selected: Inspection | null) {
    return selected?.status === 'not_configured' || selected?.status === 'not_ready';
  }
  function settingsView(result: Inspection | null): Inspection | null {
    if (!result) return null;
    const editable = worker?.handshake.lock === 'held' && !result.job_marker_present;
    return { ...result, hide_while_playing: editable ? result.hide_while_playing : null,
      first_run_preferences: editable ? result.first_run_preferences : undefined,
      ...(worker?.handshake.capabilities.includes('apply_update') ? { update_apply: true as const } : {}),
      ...(buildAction === 'update' ? { update_job: true as const } : {}) };
  }
  function playRefused(error: string) {
    return { error, messageId: expectPlayMessage() };
  }
  async function rebuildRefusal(active: WorkerClient) {
    playing = false;
    if (!state?.rebuild_required || state.build_version) {
      try { state = parseInspection(await active.request('inspect')); } catch {}
    }
    return { error: 'rebuild_required', state: settingsView(state) };
  }
  async function answerMemory(active: WorkerClient, result: Extract<PlayResult, { status: 'memory' }>): Promise<PlayResult> {
    const memory = result.memory;
    const estimate = memory.unbounded ? tr("ilimitada") : `${memory.need} MiB`;
    const ramNotice = memory.ram
      ? tr("Este PC tem {value1} GB de RAM. O jogo usa cerca de 12 GB de RAM enquanto você joga. Fechar outros programas ajuda. Mais RAM reduz o risco de falha.", { value1: (memory.ram / 1024).toFixed(1) }) : '';
    const commitNotice = memory.commit === false ? '' :
      tr("Disponível: {value1} MiB de memória comprometida (RAM e arquivo de paginação). Estimativa do jogo: {value2}. Feche programas que usam muita memória e ative ou aumente o arquivo de paginação do Windows. Para 16 GB de RAM, use 32 GB fixos (32768 MB) e reinicie o Windows. Para não mostrar este aviso novamente, desative o aviso de memória em Configurações ou ajuste mem_need_mb = 0 em nx2saria.ini.", { value1: Math.trunc(memory.remaining), value2: estimate });
    let answer: { accept: boolean } | { dialog_error: true };
    try {
      const response = await dialog.showMessageBox(window, { type: 'warning', buttons: [tr("Cancelar"), tr("Jogar")], defaultId: 1, cancelId: 0,
        message: tr("A memória disponível pode ser insuficiente."), detail: [ramNotice, commitNotice].filter(Boolean).join('\n\n') });
      answer = { accept: response.response === 1 };
    } catch { answer = { dialog_error: true }; }
    return parsePlayResult(await active.request('memory_response', { attempt: result.attempt, ...answer }));
  }
  function applyCapable(active: WorkerClient | null) {
    return Boolean(active?.handshake.capabilities.includes('apply_update'));
  }
  async function spawnRelaunch(): Promise<'spawned' | 'failed'> {
    const pending = applying;
    if (!pending || pending.trying) return 'failed';
    pending.trying = true;
    const plan = relaunchPlan({ entry: process.env.NX2SARIA_ENTRY, root: pending.root, platform: process.platform, old: pending.old, playWindow: pending.playWindow });
    let result: 'spawned' | 'failed' = 'failed';
    let reason = plan.ok ? '' : plan.reason;
    if (plan.ok) {
      result = await startEntry(plan, process.env);
      if (result === 'failed') reason = 'spawn_error';
    }
    pending.trying = false;
    const resolved = plan.ok && plan.resolved ? ' entry=resolved' : '';
    const play = pending.playWindow ? ` play_window=${pending.playWindow}` : '';
    log?.write('update', `relaunch result=${result} old=${pending.old} new=${pending.version}${play}${resolved}${reason ? ` reason=${reason}` : ''}`);
    if (result === 'spawned') app.quit();
    else if (!window.isDestroyed()) window.webContents.send('update-restart', { phase: 'failed', version: pending.version });
    return result;
  }
  async function beginRelaunch(active: WorkerClient, info: UpdateApplied) {
    if (applying) return;
    applying = { version: info.version, old: info.old, root: selectedRoot, playWindow: playWindowOwed, trying: false };
    applyPending = false;
    playing = true;
    const { version, old } = applying;
    if (!window.isDestroyed()) window.webContents.send('update-restart', { phase: 'restarting', version });
    const began = Date.now();
    const ended = await waitForWorkerExit(active, WORKER_EXIT_MS);
    log?.write('update', `applied old=${old} new=${version} worker=${ended} ms=${Date.now() - began}`);
    await spawnRelaunch();
  }
  async function selectRoot(root: string, origin: DiscoverySource | 'manual'): Promise<Inspection> {
    const previous = worker;
    worker = null;
    selectedRoot = root;
    state = null;
    pendingPlayMessage = null;
    screen = 'home';
    commandUninstall = false;
    modsJob = false;
    if (previous) await previous.close();
    attachLog(root);
    let current: WorkerClient | null = null;
    function inspected(result: Inspection, outcome: string): Inspection {
      attachLog(root);
      const name = path.basename(root).toLowerCase();
      const brand = name === 'nx2saria' ? 'NX2Saria' : name === 'nx2navi' ? 'NX2navi' : 'other';
      const version = current?.handshake.version ?? '';
      const installedVersion = /^v?\d+(?:\.\d+)+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$/.test(version) && version.length <= 40
        ? version : 'unknown';
      log?.write('root', `picked origin=${origin} brand=${brand} installed_version=${installedVersion}`);
      if (current && !current.updateLogged) {
        current.updateLogged = true;
        log?.write('update', `apply=${applyCapable(current) ? 'on' : 'off'} entry=${process.env.NX2SARIA_ENTRY ? 'set' : 'unset'} continue=${current.handshake.continueUpdate ? 'yes' : 'no'}`);
      }
      log?.write('inspection', `${outcome} source=${origin === 'manual' ? 'picked' : origin}`);
      return result;
    }
    try {
      const { source, sourceKind, python, installed, suppressReports } = runtimePaths(app.isPackaged, process.resourcesPath, __dirname, process.env, process.platform, root);
      applyWindowIdentity(installed?.app ?? source);
      logSource(sourceKind);
      const startup = pendingStartup ?? {};
      current = await openWorker(root, python, source, installed, suppressReports, startup);
      if (!current.handshake.capabilities.includes('inspect') || !current.handshake.capabilities.includes('play')) throw new Error('Unsupported worker');
      pendingStartup = null;
      confirmation.handshake(root, 'ok');
      const active = current;
      worker = active;
      active.on('disconnect', () => {
        if (worker !== active) return;
        worker = null;
        if (applying) return;
        applyPending = false;
        if (uninstalling) return;
        if (buildAction) {
          state = null;
          void finishBuild(active, 'worker_disconnected');
          return;
        }
        if (modTask) {
          state = null;
          void finishModInstall(active, { outcome: 'failed' });
          return;
        }
        playing = false;
        restoreWindow();
        log?.write('play', 'worker_disconnected');
        windowOutcome('worker_disconnected');
        notifyPlayEnded({ error: 'worker_disconnected', outcome: gameSpawned ? 'monitor_lost' : undefined });
        gameSpawned = false;
      });
      active.on('event', async frame => {
        if (worker !== active) return;
        if (frame.event === 'update_checked') {
          const channel = frame.channel === 'preview' ? 'preview' : 'stable';
          log?.write('update', `check result=${frame.update.status} channel=${channel}`);
          if (!window.isDestroyed()) window.webContents.send('update-checked', { ...frame.update, age: 0, channel });
        } else if (frame.event === 'mod_updates_checked') {
          log?.write('mods', `gamebanana updates checked count=${frame.count}`);
          if (frame.count && !window.isDestroyed()) window.webContents.send('mod-updates-checked');
        } else if (frame.event === 'recovery_changed') {
          state = frame.inspection;
          log?.write('recovery', `state=${state?.recovery?.state ?? 'none'}`);
          if (!window.isDestroyed()) window.webContents.send('recovery-changed', settingsView(state));
        } else if (frame.event === 'update_applied') {
          void beginRelaunch(active, frame.applied);
        } else if (frame.event === 'update_apply_failed') {
          const failure = frame.failure as { version: string; reason: string };
          log?.write('update', `apply failed version=${failure.version} reason=${failure.reason}`);
          if (applyPending) {
            applyPending = false;
            playing = false;
          }
          if (!window.isDestroyed()) window.webContents.send('update-apply-failed', failure);
        } else if (frame.event === 'job_started') {
          if (!buildAction && !modTask && frame.session === 1 && active.handshake.continueUpdate && updateJobOwner !== active) {
            updateJobOwner = active;
            buildAction = 'update';
            playing = true;
            log?.write('update', `job started from=${active.handshake.continueUpdate}`);
          }
          modsJob = !buildAction;
          lastJob = { task: buildAction ?? modTask ?? 'mods', failed: false, shown: false };
          if (!window.isDestroyed()) window.webContents.send('job-status', { status: 'running', task: lastJob.task });
        } else if (frame.event === 'job_progress') {
          const view: JobView | undefined = modTask ? undefined : frame.view;
          if (view && lastJob && !lastJob.shown) {
            lastJob.shown = true;
            log?.write('job', `view shown task=${lastJob.task} steps=${view.steps.length}`);
          }
          if (!window.isDestroyed()) window.webContents.send('job-status', { status: 'running', task: buildAction ?? modTask ?? 'mods', fraction: frame.fraction, view });
        } else if (frame.event === 'job_ended') {
          modsJob = false;
          const view: JobView | undefined = modTask ? undefined : frame.view;
          const task = lastJob?.task ?? buildAction ?? modTask ?? 'mods';
          lastJob = { task, failed: frame.result === 'failed', shown: true };
          if (view) {
            const done = view.steps.filter(step => step.state === 'done' || step.state === 'skipped').length;
            log?.write('job', `view ended task=${task} result=${frame.result} done=${done} steps=${view.steps.length} last_step=${view.step}`);
          }
          if (!window.isDestroyed()) window.webContents.send('job-status', { status: frame.outcome === 'resume' ? 'resuming' : frame.outcome, task, view });
          if (buildAction) {
            await finishBuild(active, frame.outcome);
            return;
          }
          if (modTask) {
            await finishModInstall(active, frame);
            return;
          }
          log?.write('play', `job_ended outcome=${frame.outcome}`);
          if (frame.outcome !== 'resume') windowOutcome(`job_${frame.outcome}`);
          if (frame.outcome !== 'resume') {
            playing = false;
            try { state = parseInspection(await active.request('inspect')); } catch { state = null; }
            notifyPlayEnded({ state: settingsView(state), error: frame.outcome === 'failed' ? 'job_failed' : 'job_cancelled' });
          }
        } else if (frame.event === 'memory_required') {
          try {
            const decision = parsePlayResult(frame.decision);
            if (decision.status !== 'memory') throw new Error('Invalid decision');
            const result = await answerMemory(active, decision);
            log?.write('play', `resumed result=${result.status}`);
            windowOutcome(`resumed_${result.status}`);
            if (result.status !== 'started') {
              playing = false;
              notifyPlayEnded(result.status === 'rebuild_required' ? await rebuildRefusal(active) : { error: result.status });
            }
          } catch {
            playing = false;
            log?.write('play', 'resumed result=worker_failed');
            windowOutcome('resumed_worker_failed');
            notifyPlayEnded({ error: 'worker_failed' });
          }
        } else if (frame.event === 'play_failed') {
          playing = false;
          const needsRebuild = frame.reason === 'rebuild_required';
          log?.write('play', needsRebuild ? 'resumed result=rebuild_required' : 'resumed result=play_failed');
          windowOutcome(needsRebuild ? 'resumed_rebuild_required' : 'resumed_play_failed');
          notifyPlayEnded(needsRebuild ? await rebuildRefusal(active) : { error: 'play_failed' });
        } else if (frame.event === 'game_started') {
          gameSpawned = true;
          playWindowOwed = null;
          windowOutcome('started');
        } else if (frame.event === 'game_window_ready' && !window.isDestroyed()) {
          log?.write('play', 'window_ready');
          window.webContents.send('game-window-ready');
          if (state?.hide_while_playing && window.isVisible() && !window.isMinimized()) {
            window.hide();
            hidden = true;
            log?.write('window', window.isVisible() ? 'hide_failed' : 'hidden_for_game');
          }
        } else if (frame.event === 'game_ended') {
          restoreWindow();
          playing = false;
          gameSpawned = false;
          log?.write('play', `game_ended code=${frame.code ?? 'unknown'} alarm=${Boolean(frame.alarm)}`);
          try { state = parseInspection(await active.request('inspect')); } catch { state = null; }
          notifyPlayEnded({ state: settingsView(state), code: frame.code, alarm: frame.alarm, message: frame.message, outcome: 'game_ended' });
          if (frame.update_waiting && !applyCapable(active) && !window.isDestroyed()) void dialog.showMessageBox(window, { type: 'info', message: tr("Há uma atualização esperando. Abra o launcher instalado para aplicá-la.") });
        }
      });
      state = parseInspection(await active.request('inspect'));
      if (active.handshake.lock === 'unavailable' && !window.isDestroyed()) void dialog.showMessageBox(window, { type: 'warning', message: tr("Não foi possível bloquear a instalação. Evite abrir outro launcher ao mesmo tempo.") });
      if (active.handshake.update_waiting && !applyCapable(active) && !window.isDestroyed()) void dialog.showMessageBox(window, { type: 'info', message: tr("Há uma atualização esperando. Abra o launcher instalado para aplicá-la.") });
      return inspected(settingsView(state)!, `result=${state.rebuild_required ? "rebuild_required" : state.status}`);
    } catch (error) {
      if (current) await current.close();
      if (worker === current) worker = null;
      if (error instanceof InstallationRuntimeError || (error instanceof WorkerRequestError && error.code === 'runtime_incompatible')) {
        return inspected({ status: 'inspection_error', reason: error.code }, `result=${error.code}`);
      }
      const reason = error instanceof WorkerRequestError && error.code === 'busy' ? 'worker_busy' : 'worker_failed';
      if (reason === 'worker_busy') {
        log?.write('window', 'second_instance_refused');
        confirmation.handshake(root, 'busy');
      }
      return inspected({ status: 'inspection_error', reason }, `result=${reason}`);
    }
  }
  ipcMain.handle('discover-installation', async event => {
    if (event.sender !== window.webContents || playing) throw new Error('Unavailable');
    return discoverRoot({
      explicitRoot: explicitLauncherRoot(process.argv.slice(app.isPackaged ? 1 : 2), process.platform),
      defaultRoot: () => findDefaultRoot(defaultRoots(process.platform, app.getPath('home'), process.env)),
      registryRoots: async () => {
        if (process.platform !== 'win32' || !app.isPackaged) return [];
        const registry = await queryWindowsRoots(process.env.SystemRoot);
        log?.write('inspection', `registry outcome=${registry.outcome} roots=${registry.roots.length} ms=${registry.ms}`);
        return registry.roots.filter(root => {
          try {
            runtimePaths(true, process.resourcesPath, __dirname, process.env, process.platform, root);
            return true;
          } catch { return false; }
        });
      },
      inspect: selectRoot,
    });
  });
  ipcMain.handle('select-installation', async event => {
    if (event.sender !== window.webContents || playing) throw new Error('Unavailable');
    const chosen = await dialog.showOpenDialog(window, { properties: ['openDirectory'], title: tr("Selecionar pasta do launcher NX2Saria") });
    if (!chosen.canceled && chosen.filePaths[0]) {
      playWindowOwed = null;
      return selectRoot(chosen.filePaths[0], 'manual');
    }
    log?.write('inspection', 'selection_cancelled source=picked');
    return null;
  });
  ipcMain.handle('install-destination', async (event, pick) => {
    if (event.sender !== window.webContents || !worker || playing || typeof pick !== 'boolean' ||
        !firstRunAvailable(state)) throw new Error('Unavailable');
    const active = worker;
    let options = {};
    if (pick) {
      const chosen = await dialog.showOpenDialog(window, { properties: ['openDirectory'], title: tr("Escolher pasta do jogo") });
      if (chosen.canceled || !chosen.filePaths[0]) return null;
      options = { folder: chosen.filePaths[0] };
    }
    if (worker !== active || playing) throw new Error('Unavailable');
    const result = await active.request('install_destination', options);
    if (worker !== active || typeof result?.folder !== 'string' || !path.isAbsolute(result.folder) ||
        !['default', 'saved', 'selected'].includes(result.source) ||
        !Number.isSafeInteger(result.available_gb) || result.available_gb < 0 ||
        !Number.isSafeInteger(result.required_gb) || result.required_gb <= 0 ||
        typeof result.complete_image !== 'boolean' || typeof result.path_too_long !== 'boolean') {
      throw new Error('Unavailable');
    }
    return { folder: result.folder, available: result.available_gb, required: result.required_gb,
      completeImage: result.complete_image, pathTooLong: result.path_too_long };
  });
  ipcMain.handle('install-dump', async (event, pick) => {
    if (event.sender !== window.webContents || !worker || playing || typeof pick !== 'boolean' ||
        !firstRunAvailable(state)) throw new Error('Unavailable');
    const active = worker;
    let options = {};
    if (pick) {
      const chosen = await dialog.showOpenDialog(window, {
        properties: ['openFile'], title: tr("Escolher dump do jogo"),
        filters: [{ name: tr("Dump do jogo"), extensions: ['nup'] }, { name: tr("Todos os arquivos"), extensions: ['*'] }],
      });
      if (chosen.canceled || !chosen.filePaths[0]) return null;
      options = { file: chosen.filePaths[0] };
    }
    if (worker !== active || playing) throw new Error('Unavailable');
    const result = await active.request('install_dump', options);
    if (worker !== active || (result?.file !== null && (typeof result?.file !== 'string' ||
        !path.isAbsolute(result.file)))) throw new Error('Unavailable');
    return result.file;
  });
  ipcMain.handle('search-install-dump', async event => {
    if (event.sender !== window.webContents || !worker || playing || !firstRunAvailable(state)) throw new Error('Unavailable');
    const active = worker;
    const result = await active.request('search_install_dump', commandLine.from ? { from: commandLine.from } : {});
    if (worker !== active || !['searching', 'complete'].includes(result?.status) ||
        (result.file !== null && (typeof result.file !== 'string' || !path.isAbsolute(result.file)))) {
      throw new Error('Unavailable');
    }
    return { status: result.status, file: result.file };
  });
  for (const action of buildActions) ipcMain.handle(action, async event => {
    if (event.sender !== window.webContents) return 'unavailable';
    log?.write(action, 'requested');
    const eligible = action === 'install' ? firstRunAvailable(state) : state?.status === 'ready';
    if (!worker?.handshake.capabilities.includes(action) || playing || state?.job_marker_present || !eligible) {
      log?.write(action, 'result=unavailable');
      return 'unavailable';
    }
    const active = worker;
    playing = true;
    buildAction = action;
    let status = 'unavailable';
    try {
      const response = await active.request(action);
      if (['building', 'choose_source', 'invalid_dump', 'invalid_destination', 'path_too_long',
        'already_installed', 'not_built', 'game_running', 'need_space'].includes(response?.status)) status = response.status;
    } catch {}
    if (status !== 'building') {
      playing = false;
      buildAction = null;
    }
    log?.write(action, `result=${status}`);
    return status;
  });
  ipcMain.handle('first-run-preference', async (event, key, value) => {
    const valid = (key === 'channel' && (value === 'stable' || value === 'preview')) ||
      (key === 'auto_check' && typeof value === 'boolean') ||
      (key === 'desktop_shortcut' && process.platform === 'win32' && typeof value === 'boolean');
    const preferences = state?.first_run_preferences;
    if (event.sender !== window.webContents || !valid || playing || !worker ||
        worker.handshake.lock !== 'held' || state?.job_marker_present || !preferences ||
        !firstRunAvailable(state)) throw new Error('Unavailable');
    const active = worker;
    try {
      const changed = await active.request('first_run_preference', { key, value });
      if (worker !== active || changed?.key !== key || changed?.value !== value) throw new Error('Save unsuccessful');
      if (state) state.first_run_preferences = { ...preferences, [key]: value };
      log?.write('settings', `first_run key=${key} result=saved`);
      return value;
    } catch {
      log?.write('settings', `first_run key=${key} result=save_failed`);
      throw new Error('Save unsuccessful');
    }
  });
  ipcMain.handle('recover-build', async (event, action) => {
    if (event.sender !== window.webContents || !worker?.handshake.capabilities.includes('recovery') ||
        playing || !state?.job_marker_present || (action !== 'wait' && action !== 'stop' && action !== 'confirm')) {
      return 'unavailable';
    }
    const active = worker;
    if (action !== 'wait') {
      const stopping = action === 'stop';
      if (state.recovery?.state !== (stopping ? 'alive' : 'unverified')) return 'unavailable';
      const answer = await dialog.showMessageBox(window, { type: 'warning',
        buttons: [tr("Voltar"), stopping ? tr("Parar compilação") : tr("Sei que nenhuma compilação está rodando")],
        defaultId: 0, cancelId: 0,
        message: stopping ? tr("Parar a compilação anterior?") : tr("Confirmar que a compilação anterior terminou?"),
        detail: stopping ? tr("Você poderá retomar a compilação depois que ela parar.") :
          tr("Confirme somente se você verificou que a compilação parou. Se tiver dúvida, reinicie o computador.") });
      if (answer.response !== 1 || worker !== active) return 'cancelled';
    }
    let status = 'unavailable';
    try {
      const result = await active.request('recover_build', { action });
      if (worker !== active) return status;
      if (result?.status === 'finished') {
        state = parseInspection(result.inspection);
        if (!window.isDestroyed()) window.webContents.send('recovery-changed', settingsView(state));
        status = 'finished';
      } else if (result?.status === 'waiting' || result?.status === 'stopping') {
        status = result.status;
      }
    } catch {}
    log?.write('recovery', `${action} result=${status}`);
    return status;
  });
  function gameWorker(event: Electron.IpcMainInvokeEvent, capability: 'saves' | 'mods' | 'steam') {
    if (event.sender !== window.webContents || !worker?.handshake.capabilities.includes(capability) ||
        worker.handshake.lock !== 'held' || state?.status !== 'ready' || state.job_marker_present ||
        (playing && !gameSpawned)) throw new Error('Game action unavailable');
    return worker;
  }
  async function saveOptions(active: WorkerClient) {
    const result = await active.request('saves_info');
    if (active !== worker || typeof result?.destination !== 'string' || !path.isAbsolute(result.destination) ||
        typeof result.with_log !== 'boolean' || typeof result.waiting !== 'boolean' ||
        typeof result.pending !== 'boolean') throw new Error('Saves unavailable');
    return { destination: result.destination, with_log: result.with_log, waiting: result.waiting, pending: result.pending };
  }
  ipcMain.handle('saves-info', event => saveOptions(gameWorker(event, 'saves')));
  ipcMain.handle('choose-save-export', async event => {
    const active = gameWorker(event, 'saves');
    const options = await saveOptions(active);
    const picked = await dialog.showOpenDialog(window, { title: tr("Escolher pasta de exportação"),
      properties: ['openDirectory'], defaultPath: options.destination });
    const destination = picked.filePaths[0];
    if (picked.canceled || !destination) return null;
    if (gameWorker(event, 'saves') !== active || !path.isAbsolute(destination)) throw new Error('Saves unavailable');
    const changed = await active.request('save_preference', { key: 'save_export_dir', value: destination });
    if (worker !== active || changed?.key !== 'save_export_dir' || changed?.value !== destination) {
      throw new Error('Save unsuccessful');
    }
    log?.write('saves', 'destination saved');
    return destination;
  });
  ipcMain.handle('set-save-report', async (event, value) => {
    const active = gameWorker(event, 'saves');
    if (typeof value !== 'boolean') throw new Error('Invalid preference');
    const changed = await active.request('save_preference', { key: 'export_with_log', value });
    if (worker !== active || changed?.key !== 'export_with_log' || changed?.value !== value) throw new Error('Save unsuccessful');
    log?.write('saves', `report=${value ? 'on' : 'off'}`);
    return value;
  });
  ipcMain.handle('export-save', async event => {
    const active = gameWorker(event, 'saves');
    const result = await active.request('export_save', {}, null);
    if (worker !== active) throw new Error('Saves unavailable');
    if (result?.status === 'no_save' || result?.status === 'failed') {
      log?.write('saves', `export result=${result.status}`);
      return { status: result.status };
    }
    if (result?.status !== 'ok' || typeof result.name !== 'string' || path.basename(result.name) !== result.name ||
        !/^NX2Saria-(?:save|log)-[0-9() _-]+(?:bug-report)?[0-9() _-]*\.zip$/.test(result.name) ||
        !Number.isSafeInteger(result.files) || result.files < 0 || typeof result.included_log !== 'boolean') {
      throw new Error('Export unsuccessful');
    }
    log?.write('saves', `export result=ok files=${result.files} report=${result.included_log}`);
    return { status: 'ok', name: result.name, files: result.files, included_log: result.included_log };
  });
  ipcMain.handle('import-save', async (event, kind) => {
    const active = gameWorker(event, 'saves');
    if (playing || state?.game_running || (kind !== 'archive' && kind !== 'folder')) throw new Error('Import unavailable');
    const options = await saveOptions(active);
    let choice: { source: string; path?: string } = { source: 'waiting' };
    if (kind === 'folder' || !options.waiting) {
      const picked = await dialog.showOpenDialog(window, {
        title: kind === 'folder' ? tr("Escolher pasta do save") : tr("Escolher o save"),
        defaultPath: options.destination,
        properties: kind === 'folder' ? ['openDirectory'] : ['openFile'],
        ...(kind === 'archive' ? { filters: [{ name: tr("Save do NX2Saria"), extensions: ['zip'] },
          { name: tr("Todos os arquivos"), extensions: ['*'] }] } : {}),
      });
      const selected = picked.filePaths[0];
      if (picked.canceled || !selected) return null;
      if (!path.isAbsolute(selected)) throw new Error('Import unavailable');
      choice = { source: kind, path: selected };
    }
    if (gameWorker(event, 'saves') !== active || playing) throw new Error('Import unavailable');
    const result = await active.request('import_save', choice, null);
    if (worker !== active) throw new Error('Import unavailable');
    if (['game_running', 'invalid_source', 'invalid_save', 'failed'].includes(result?.status) &&
        (result.detail === undefined || (typeof result.detail === 'string' && result.detail.length <= 520))) {
      log?.write('saves', `import result=${result.status}`);
      return { status: result.status, detail: result.detail };
    }
    if (result?.status !== 'ok' || !Number.isSafeInteger(result.files) || result.files < 1 ||
        !(result.slot === null || (typeof result.slot === 'string' && /^slot_[0-9]{2}$/.test(result.slot))) ||
        !(result.backup === null || (typeof result.backup === 'string' && /^backup [0-9 .()-]+$/.test(result.backup)))) {
      throw new Error('Invalid import result');
    }
    log?.write('saves', `import result=ok files=${result.files} backup=${Boolean(result.backup)}`);
    return { status: 'ok', files: result.files, slot: result.slot, backup: result.backup };
  });
  ipcMain.handle('open-saves-dir', async event => {
    const active = gameWorker(event, 'saves');
    const result = await active.request('open_saves_dir');
    if (worker !== active || result?.status !== 'ok') throw new Error('Could not open saves folder');
    log?.write('saves', 'folder opened');
  });
  async function modAction(active: WorkerClient, method: string, args: Record<string, unknown>, timeout?: number | null) {
    const result = parseModAction(await active.request(method, args, timeout));
    if (worker !== active) throw new Error('Mods unavailable');
    log?.write('mods', `${method} result=${result.status}`);
    return result;
  }
  ipcMain.handle('mods-list', async (event, page) => {
    const active = gameWorker(event, 'mods');
    if (!Number.isSafeInteger(page) || page < 0) throw new Error('Invalid page');
    const result = parseModsPage(await active.request('mods_list', { page }));
    if (worker !== active) throw new Error('Mods unavailable');
    rememberOffers(active, result);
    return { ...result, gamebanana: active.handshake.capabilities.includes('gamebanana') };
  });
  ipcMain.handle('mod-add', async (event, kind) => {
    const active = gameWorker(event, 'mods');
    if (kind !== 'archive' && kind !== 'folder') throw new Error('Invalid mod source');
    const picked = await dialog.showOpenDialog(window, {
      title: kind === 'folder' ? tr("Escolher pasta do mod") : tr("Escolher arquivo do mod"),
      defaultPath: app.getPath('downloads'),
      properties: kind === 'folder' ? ['openDirectory'] : ['openFile'],
      ...(kind === 'archive' ? { filters: [{ name: tr("Mods"), extensions: ['zip', '7z', 'rar'] },
        { name: tr("Todos os arquivos"), extensions: ['*'] }] } : {}),
    });
    const selected = picked.filePaths[0];
    if (picked.canceled || !selected) return null;
    if (gameWorker(event, 'mods') !== active || !path.isAbsolute(selected)) throw new Error('Mods unavailable');
    return modAction(active, 'mod_add', { path: selected }, null);
  });
  ipcMain.handle('mod-enabled', (event, name, value) => {
    if (typeof name !== 'string' || name.length > 255 || typeof value !== 'boolean') throw new Error('Invalid mod setting');
    return modAction(gameWorker(event, 'mods'), 'mod_enabled', { name, value });
  });
  ipcMain.handle('mod-move', (event, name, direction) => {
    if (typeof name !== 'string' || name.length > 255 || (direction !== -1 && direction !== 1)) {
      throw new Error('Invalid load order');
    }
    return modAction(gameWorker(event, 'mods'), 'mod_move', { name, direction });
  });
  ipcMain.handle('open-mods-dir', event => modAction(gameWorker(event, 'mods'), 'open_mods_dir', {}));
  function rememberOffers(active: WorkerClient, page: ReturnType<typeof parseModsPage>) {
    if (modOffers?.owner !== active) modOffers = { owner: active, files: new Map() };
    for (const mod of page.items) {
      if (mod.update?.files.length) modOffers.files.set(mod.name, new Set(mod.update.files.map(file => file.id)));
      else modOffers.files.delete(mod.name);
    }
  }
  function gamebananaWorker(event: Electron.IpcMainInvokeEvent) {
    const active = gameWorker(event, 'mods');
    if (!active.handshake.capabilities.includes('gamebanana')) throw new Error('GameBanana unavailable');
    return active;
  }
  ipcMain.handle('mod-remove', async (event, name, page) => {
    const active = gamebananaWorker(event);
    if (typeof name !== 'string' || !name || name.length > 255 || name.includes('\0') || !Number.isSafeInteger(page) || page < 0) {
      throw new Error('Invalid mod name');
    }
    if (playing || state?.game_running) {
      log?.write('mods', 'remove result=game_running');
      return { status: 'game_running', name };
    }
    const result = parseModRemove(await active.request('mod_remove', { name, page }));
    if (worker !== active) throw new Error('Mods unavailable');
    if (result.status === 'removed' && result.page) rememberOffers(active, result.page);
    log?.write('mods', `remove result=${result.status}`);
    return result;
  });
  function gbLayoutKnown(active: WorkerClient, modId: number, layout: GbLayout | null) {
    if (!gbLookedUp || gbLookedUp.owner !== active || gbLookedUp.modId !== modId || !layout) return;
    gbLookedUp.roots.set(layout.file_id, new Set(layout.roots.map(root => root.path)));
  }
  ipcMain.handle('gb-lookup', async (event, text) => {
    const active = gamebananaWorker(event);
    if (typeof text !== 'string' || text.length > 512 || text.includes('\0') || !text.trim()) throw new Error('Invalid GameBanana reference');
    let result;
    try { result = parseGbLookup(await active.request('gb_lookup', { text: text.trim() }, 120000)); }
    catch (error) {
      log?.write('mods', 'gamebanana lookup result=worker_failed');
      throw error;
    }
    if (worker !== active) throw new Error('Mods unavailable');
    if (result.status === 'ok') {
      gbLookedUp = { owner: active, modId: result.page.id, fileIds: new Set(result.page.files.map(file => file.id)), roots: new Map() };
      gbLayoutKnown(active, result.page.id, result.layout);
    }
    log?.write('mods', `gamebanana lookup result=${result.status}`);
    return result;
  });
  ipcMain.handle('gb-file', async (event, modId, fileId) => {
    const active = gamebananaWorker(event);
    if (!Number.isSafeInteger(modId) || !Number.isSafeInteger(fileId) || gbLookedUp?.owner !== active ||
        gbLookedUp.modId !== modId || !gbLookedUp.fileIds.has(fileId)) throw new Error('Invalid GameBanana file');
    let result;
    try { result = parseGbFile(await active.request('gb_file', { mod_id: modId, file_id: fileId }, 120000)); }
    catch (error) {
      log?.write('mods', 'gamebanana file result=worker_failed');
      throw error;
    }
    if (worker !== active) throw new Error('Mods unavailable');
    if (result.status === 'ok') {
      if (result.layout.file_id !== fileId) throw new Error('Invalid GameBanana layout');
      gbLayoutKnown(active, modId, result.layout);
    }
    log?.write('mods', `gamebanana file result=${result.status}`);
    return result;
  });
  ipcMain.handle('gb-install', async (event, modId, fileId, chosen, confirmed) => {
    const active = gamebananaWorker(event);
    const known = gbLookedUp?.owner === active && gbLookedUp.modId === modId ? gbLookedUp.roots.get(fileId) : undefined;
    if (!Number.isSafeInteger(modId) || !Number.isSafeInteger(fileId) || !known || typeof confirmed !== 'boolean' ||
        !Array.isArray(chosen) || !chosen.length || chosen.length > known.size ||
        !chosen.every(item => typeof item === 'string' && known.has(item)) || new Set(chosen).size !== chosen.length) {
      throw new Error('Invalid GameBanana install');
    }
    const tag = `confirmed=${confirmed ? 'yes' : 'no'}`;
    if (playing || state?.game_running) {
      log?.write('mods', `gamebanana install result=game_running ${tag}`);
      return { status: 'refused', reason: 'game_running' };
    }
    modTask = 'mod_install';
    playing = true;
    let result: ReturnType<typeof parseGbInstall> = { status: 'refused', reason: 'unavailable' };
    try { result = parseGbInstall(await active.request('gb_install', { mod_id: modId, file_id: fileId, chosen, confirmed }, null)); } catch {}
    if (result.status !== 'started' && modTask) {
      modTask = null;
      playing = false;
    }
    log?.write('mods', `gamebanana install result=${result.status} ${tag}`);
    return result;
  });
  ipcMain.handle('package-kind', event => {
    if (event.sender !== window.webContents) throw new Error('Package kind unavailable');
    return kind;
  });
  ipcMain.handle('mod-update', async (event, name, fileId, confirmed) => {
    const active = gamebananaWorker(event);
    if (!active.handshake.capabilities.includes('mod_updates') || typeof name !== 'string' || !name || name.length > 255 ||
        !Number.isSafeInteger(fileId) || typeof confirmed !== 'boolean' || modOffers?.owner !== active ||
        !modOffers.files.get(name)?.has(fileId)) {
      throw new Error('Invalid mod update');
    }
    const tag = `confirmed=${confirmed ? 'yes' : 'no'}`;
    if (playing || state?.game_running) {
      log?.write('mods', `gamebanana update result=game_running ${tag}`);
      return { status: 'refused', reason: 'game_running' };
    }
    modTask = 'mod_update';
    playing = true;
    let result: ReturnType<typeof parseGbInstall> = { status: 'refused', reason: 'unavailable' };
    try { result = parseGbInstall(await active.request('mod_update', { name, file_id: fileId, confirmed }, null)); } catch {}
    if (result.status !== 'started' && modTask) {
      modTask = null;
      playing = false;
    }
    log?.write('mods', `gamebanana update result=${result.status} ${tag}`);
    return result;
  });
  ipcMain.handle('language-info', async event => {
    if (event.sender !== window.webContents) throw new Error('Language unavailable');
    const active = worker;
    if (!active?.handshake.capabilities.includes('language')) return languageState('automatic', false);
    const response = await active.request('language_info');
    if (worker !== active) return languageState('automatic', false);
    return languageState(localeChoice(response?.locale), active.handshake.lock === 'held');
  });
  ipcMain.handle('language-preference', async (event, value) => {
    const active = worker;
    const choice = localeChoice(value);
    if (event.sender !== window.webContents || !active?.handshake.capabilities.includes('language') ||
        active.handshake.lock !== 'held' || !state || state.job_marker_present ||
        (playing && !gameSpawned) || (value !== 'automatic' && choice !== value)) return null;
    try {
      const response = await active.request('language_preference', { value: choice });
      if (worker !== active || response?.locale !== choice) return null;
      log?.write('settings', `language choice=${choice} result=saved`);
      return languageState(choice, true);
    } catch {
      log?.write('settings', `language choice=${choice} result=failed`);
      return null;
    }
  });
  function appearanceWorker(event: Electron.IpcMainInvokeEvent, write = false) {
    if (event.sender !== window.webContents || !state || state.status === 'inspection_error' ||
        !worker?.handshake.capabilities.includes('appearance') ||
        (write && (worker.handshake.lock !== 'held' || state.job_marker_present || (playing && !gameSpawned)))) {
      return null;
    }
    return worker;
  }
  ipcMain.handle('appearance-info', async event => {
    const active = appearanceWorker(event);
    if (!active) return null;
    const result = parseAppearance(await active.request('appearance_info'));
    if (worker !== active) return null;
    log?.write('appearance', `theme=${result.theme} read`);
    return { ...result, writable: active.handshake.lock === 'held' };
  });
  ipcMain.handle('appearance-preference', async (event, key, value) => {
    const active = appearanceWorker(event, true);
    if (!active || !validAppearancePreference(key, value)) return null;
    try {
      const result = parseAppearance(await active.request('appearance_preference', { key, value }));
      if (worker !== active) return null;
      log?.write('appearance', `key=${key} result=saved`);
      return { ...result, writable: true };
    } catch {
      log?.write('appearance', `key=${key} result=failed`);
      return null;
    }
  });
  ipcMain.handle('appearance-image', async event => {
    const active = appearanceWorker(event);
    if (!active) return null;
    const first = await active.request('appearance_image', { offset: 0 });
    if (!first || worker !== active) return null;
    const { bytes } = await readWorkerBytes(offset => offset === 0
      ? Promise.resolve(first) : active.request('appearance_image', { offset }));
    return worker === active && bytes.subarray(0, 8).equals(Buffer.from('89504e470d0a1a0a', 'hex'))
      ? `data:image/png;base64,${bytes.toString('base64')}` : null;
  });
  ipcMain.handle('appearance-background', async (event, choose) => {
    const active = appearanceWorker(event, true);
    if (!active || typeof choose !== 'boolean') return null;
    let source: string | null = null;
    if (choose) {
      const picked = await dialog.showOpenDialog(window, { title: tr("Escolher imagem de fundo"),
        defaultPath: app.getPath('pictures'), properties: ['openFile'],
        filters: [{ name: tr("Imagens"), extensions: ['png', 'jpg', 'jpeg', 'webp', 'bmp', 'gif', 'tif', 'tiff'] },
          { name: tr("Todos os arquivos"), extensions: ['*'] }] });
      if (picked.canceled || !picked.filePaths[0]) return null;
      source = picked.filePaths[0];
      if (!path.isAbsolute(source) || appearanceWorker(event, true) !== active) return null;
    }
    const result = await active.request('appearance_background', { path: source });
    if (worker !== active || !['ok', 'invalid_picture', 'failed'].includes(result?.status)) return null;
    log?.write('appearance', `background ${choose ? 'choose' : 'remove'} result=${result.status}`);
    return { status: result.status,
      appearance: result.status === 'ok' ? { ...parseAppearance(result.appearance), writable: true } : null };
  });
  ipcMain.handle('appearance-assets', async event => {
    const active = appearanceWorker(event);
    if (!active) return null;
    let assets = await active.request('appearance_assets');
    while (worker === active && assets?.status === 'loading') {
      await new Promise(resolve => setTimeout(resolve, 150));
      assets = await active.request('appearance_assets');
    }
    if (worker !== active || assets?.status !== 'ready' || typeof assets.title !== 'boolean' ||
        !Array.isArray(assets.effects) || assets.effects.some((effect: unknown) => effect !== 'select' && effect !== 'back')) {
      return null;
    }
    const mediaWorker = active;
    async function readAsset(asset: 'title' | 'select' | 'back') {
      const first = await mediaWorker.request('appearance_asset', { asset, offset: 0 });
      if (!first || worker !== active) return null;
      const { bytes } = await readWorkerBytes(offset => offset === 0 ? Promise.resolve(first) :
        mediaWorker.request('appearance_asset', { asset, offset }), asset === 'title' ? 16 * 1024 * 1024 : 4 * 1024 * 1024);
      return worker === active ? bytes.toString('base64') : null;
    }
    const [title, select, back] = await Promise.all([
      assets.title ? readAsset('title') : null,
      assets.effects.includes('select') ? readAsset('select') : null,
      assets.effects.includes('back') ? readAsset('back') : null,
    ]);
    if (worker !== active) return null;
    log?.write('appearance', `assets title=${Boolean(title)} effects=${Number(Boolean(select)) + Number(Boolean(back))}`);
    return { title, select, back };
  });
  const steamStatuses = ['added', 'available', 'not_found', 'flatpak_unsupported', 'unavailable'];
  async function steamStatus(active: WorkerClient) {
    const result = await active.request('steam_info');
    if (worker !== active || !steamStatuses.includes(result?.status) || typeof result.running !== 'boolean') {
      throw new Error('Steam unavailable');
    }
    return { status: result.status, running: result.running, linux: process.platform === 'linux' };
  }
  let steamSeen: { at: number; worker: WorkerClient; result: Awaited<ReturnType<typeof steamStatus>> } | null = null;
  ipcMain.handle('steam-info', async event => {
    const active = gameWorker(event, 'steam');
    if (steamSeen && steamSeen.worker === active && Date.now() - steamSeen.at < STEAM_REUSE_MS) return steamSeen.result;
    const result = await steamStatus(active);
    steamSeen = { at: Date.now(), worker: active, result };
    log?.write('steam', `detection=${result.status} running=${result.running}`);
    return result;
  });
  ipcMain.handle('steam-add', async event => {
    steamSeen = null;
    const active = gameWorker(event, 'steam');
    let result = await active.request('steam_add');
    while (worker === active && result?.status === 'adding') {
      await new Promise(resolve => setTimeout(resolve, 200));
      result = await active.request('steam_result');
    }
    if (worker !== active || !['ok', 'failed', 'not_built', ...steamStatuses].includes(result?.status)) {
      throw new Error('Steam unavailable');
    }
    log?.write('steam', `add result=${result.status}`);
    const detail = typeof result.detail === 'string' ? result.detail.slice(0, 256) : undefined;
    return { status: result.status, detail, view: await steamStatus(active) };
  });
  function settingsWorker(event: Electron.IpcMainInvokeEvent, write = false) {
    if (event.sender !== window.webContents || !worker?.handshake.capabilities.includes('settings') ||
        state?.status !== 'ready' || (write && (worker.handshake.lock !== 'held' || playing || state.job_marker_present))) {
      throw new Error('Settings unavailable');
    }
    return worker;
  }
  ipcMain.handle('settings-info', async event => {
    const active = settingsWorker(event);
    const result = parseInstalledSettings(await active.request('settings_info'));
    if (active !== worker) throw new Error('Settings unavailable');
    return { ...result, dump: result.dump ? path.basename(result.dump) : '', writable: active.handshake.lock === 'held',
      uninstall_available: result.uninstall_available && active.handshake.capabilities.includes('uninstall'),
      system: process.platform };
  });
  function uninstallWorker(event: Electron.IpcMainInvokeEvent) {
    if (!commandUninstall || state?.status === 'ready') return settingsWorker(event, true);
    if (event.sender !== window.webContents || !worker?.handshake.capabilities.includes('settings') ||
        worker.handshake.lock !== 'held' || playing || state?.job_marker_present ||
        (state?.status !== 'not_ready' && state?.status !== 'not_configured')) {
      throw new Error('Settings unavailable');
    }
    return worker;
  }
  ipcMain.handle('uninstall-request', async event => {
    if (event.sender !== window.webContents || !uninstallPending || !worker || playing ||
        (state?.status !== 'ready' && state?.status !== 'not_ready' && state?.status !== 'not_configured')) return null;
    uninstallPending = false;
    commandUninstall = true;
    const active = worker;
    let available = false;
    let hasGame = false;
    try {
      if (!state.job_marker_present && active.handshake.lock === 'held' && active.handshake.capabilities.includes('uninstall')) {
        const result = parseInstalledSettings(await active.request('settings_info'));
        available = result.uninstall_available;
        hasGame = Boolean(result.game_dir);
      }
    } catch {}
    if (worker !== active) return null;
    log?.write('uninstall', `request=command_line result=${available ? 'dialog' : 'unavailable'}`);
    return { available, hasGame, system: process.platform };
  });
  ipcMain.handle('uninstall', async (event, removeGame) => {
    if (uninstalling || typeof removeGame !== 'boolean') return 'busy';
    const active = uninstallWorker(event);
    if (!active.handshake.capabilities.includes('uninstall')) return 'unsupported';
    uninstalling = true;
    let status = 'failed';
    try {
      const response = await active.request('uninstall', { remove_game: removeGame });
      if (['scheduled', 'busy', 'unsafe_game', 'unsupported'].includes(response?.status)) status = response.status;
    } catch {}
    log?.write('uninstall', `remove_game=${removeGame} result=${status}`);
    if (status === 'scheduled') {
      await active.close();
      if (!window.isDestroyed()) window.close();
    } else {
      uninstalling = false;
    }
    return status;
  });
  ipcMain.on('uninstall-cancelled', event => {
    if (event.sender === window.webContents) log?.write('uninstall', 'result=cancelled');
  });
  ipcMain.handle('settings-preference', async (event, key, value) => {
    const active = settingsWorker(event, true);
    if (!validSetting(key, value, process.platform)) throw new Error('Invalid launcher preference');
    try {
      const result = await active.request('settings_preference', { key, value });
      if (active !== worker || result?.key !== key || result?.value !== value) throw new Error('Save unsuccessful');
      log?.write('settings', `key=${key} result=saved`);
      return value;
    } catch {
      log?.write('settings', `key=${key} result=save_failed`);
      throw new Error('Save unsuccessful');
    }
  });
  ipcMain.handle('settings-launcher', async (event, value) => {
    const active = settingsWorker(event, true);
    if (!validLauncherChoice(value)) throw new Error('Invalid launcher choice');
    try {
      const result = await active.request('launcher_ui', { value });
      if (active !== worker || result?.value !== value) throw new Error('Save unsuccessful');
      log?.write('settings', `launcher ui=${value} result=saved applies=next_start`);
      return value;
    } catch {
      log?.write('settings', `launcher ui=${value} result=save_failed`);
      throw new Error('Save unsuccessful');
    }
  });
  ipcMain.handle('settings-udmabuf', async (event, action) => {
    const active = settingsWorker(event, true);
    if (process.platform !== 'linux' || (action !== 'apply' && action !== 'remove')) throw new Error('Invalid device action');
    const current = parseInstalledSettings(await active.request('settings_info'));
    if (current.udmabuf_action !== action || settingsWorker(event, true) !== active) throw new Error('Device action unavailable');
    const title = action === 'apply' ? tr('Aplicar correção do udmabuf') : tr('Remover correção do udmabuf');
    const change = action === 'apply'
      ? tr('Instala uma regra de acesso ao dispositivo e define o limite de 1024 MB agora e na inicialização.')
      : tr('Remove a regra de acesso ao dispositivo e o limite de 1024 MB configurado na inicialização.');
    const confirm = await dialog.showMessageBox(window, {
      type: 'question', title, message: change,
      detail: tr('O sistema pedirá autorização de administrador se você continuar.'),
      buttons: [tr('Continuar'), tr('Cancelar')], defaultId: 1, cancelId: 1,
    });
    if (settingsWorker(event, true) !== active) throw new Error('Device action unavailable');
    const result = await active.request('settings_udmabuf', { action, confirmed: confirm.response === 0 }, 70000);
    if (active !== worker || !['applied', 'removed', 'cancelled', 'failed', 'module_absent', 'no_access', 'low_limit',
      'busy', 'unavailable'].includes(result?.status) ||
        (result.action !== null && result.action !== 'apply' && result.action !== 'remove')) throw new Error('Invalid device response');
    log?.write('settings', `udmabuf action=${action} result=${result.status}`);
    return result;
  });
  ipcMain.handle('settings-discord', async (event, value) => {
    const active = settingsWorker(event, true);
    if (typeof value !== 'boolean') throw new Error('Invalid game preference');
    try {
      const result = await active.request('settings_discord', { value });
      if (active !== worker || result?.enabled !== value) throw new Error('Save unsuccessful');
      log?.write('settings', `discord enabled=${value} result=saved`);
      return value;
    } catch {
      log?.write('settings', `discord enabled=${value} result=save_failed`);
      throw new Error('Save unsuccessful');
    }
  });
  ipcMain.handle('settings-dump', async event => {
    const active = settingsWorker(event, true);
    const current = parseInstalledSettings(await active.request('settings_info'));
    if (settingsWorker(event, true) !== active) throw new Error('Settings unavailable');
    const chosen = await dialog.showOpenDialog(window, {
      defaultPath: path.isAbsolute(current.dump) ? path.dirname(current.dump) : app.getPath('home'),
      title: tr("Escolher dump do jogo"), properties: ['openFile'],
      filters: [{ name: tr("Dump do jogo"), extensions: ['nup'] }, { name: tr("Todos os arquivos"), extensions: ['*'] }],
    });
    if (chosen.canceled || !chosen.filePaths[0]) return null;
    const picked = chosen.filePaths[0];
    if (settingsWorker(event, true) !== active || !path.isAbsolute(picked)) throw new Error('Settings unavailable');
    try {
      const result = await active.request('settings_dump', { file: picked });
      if (active !== worker) throw new Error('Settings unavailable');
      if (result?.status === 'invalid_dump') {
        log?.write('settings', 'dump result=invalid_dump');
        return { status: 'invalid_dump' };
      }
      if (result?.file !== picked) throw new Error('Save unsuccessful');
      log?.write('settings', 'dump result=saved');
      return { status: 'ok', name: path.basename(picked) };
    } catch {
      log?.write('settings', 'dump result=failed');
      return { status: 'failed' };
    }
  });
  ipcMain.handle('settings-open', async (event, target) => {
    const active = settingsWorker(event);
    if (target !== 'game' && target !== 'logs') throw new Error('Invalid launcher folder');
    try {
      const result = await active.request('settings_open', { target });
      if (active !== worker || result?.status !== 'ok') throw new Error('Open unsuccessful');
      log?.write('settings', `open target=${target} result=ok`);
    } catch {
      log?.write('settings', `open target=${target} result=failed`);
      throw new Error('Open unsuccessful');
    }
  });
  function reportsWorker(event: Electron.IpcMainInvokeEvent) {
    if (event.sender !== window.webContents || state?.status !== 'ready' || playing ||
        !worker?.handshake.capabilities.includes('reports') || worker.handshake.lock !== 'held') return null;
    return worker;
  }
  async function reportState(active: WorkerClient, method: string, fields: Record<string, unknown> = {}) {
    const state = parseReportsView(await active.request(method, fields));
    if (active !== worker) throw new Error('Reports unavailable');
    questionOwner = state.question ? active : null;
    return state;
  }
  ipcMain.handle('reports-home', async (event, after) => {
    const active = reportsWorker(event);
    if (!active || (after !== '' && after !== 'installation' && after !== 'update')) return null;
    const result = await reportState(active, 'reports_home', { after });
    if (result.question) log?.write('reports', `question countdown=${result.seconds !== null}`);
    return result;
  });
  ipcMain.handle('reports-status', event => {
    const active = reportsWorker(event);
    return active ? reportState(active, 'reports_status') : null;
  });
  ipcMain.handle('reports-touch', event => {
    const active = reportsWorker(event);
    return active ? reportState(active, 'reports_touch') : null;
  });
  ipcMain.handle('reports-answer', async (event, answer) => {
    const active = reportsWorker(event);
    if (!active || (answer !== 'send' && answer !== "don't send" && answer !== 'closed')) return null;
    const result = await reportState(active, 'reports_answer', { answer });
    log?.write('reports', `question answer=${answer === "don't send" ? 'declined' : answer}`);
    return result;
  });
  ipcMain.handle('reports-consent', async (event, value) => {
    const active = reportsWorker(event);
    if (!active || typeof value !== 'boolean') return null;
    const result = await reportState(active, 'reports_consent', { value });
    log?.write('reports', `consent=${result.consent}`);
    return result;
  });
  ipcMain.handle('reports-preview', async event => {
    const active = reportsWorker(event);
    if (!active) return null;
    const result = await readReportPreview(offset => active.request('reports_preview', { offset }));
    if (active !== worker) return null;
    log?.write('reports', `preview example=${result.example}`);
    return result;
  });
  async function reportSubmission(active: WorkerClient, method: string, statusMethod: string,
                                  args: Record<string, unknown>) {
    let result = await active.request(method, args);
    while (worker === active && result?.status === 'sending') {
      await new Promise(resolve => setTimeout(resolve, 200));
      result = await active.request(statusMethod);
    }
    return worker === active ? result : null;
  }
  ipcMain.handle('reports-comment', async (event, text, attach) => {
    const active = reportsWorker(event);
    if (!active || typeof text !== 'string' || text.length > 8000 || [...text].length > 4000 ||
        typeof attach !== 'boolean') return { status: 'failed' };
    const result = await reportSubmission(active, 'reports_comment', 'reports_comment_status', { text, attach });
    if (result?.status !== 'ok' && result?.status !== 'failed') return { status: 'failed' };
    log?.write('reports', `comment result=${result.status} attachment=${attach}`);
    return { status: result.status, reason: typeof result.reason === 'string' ? result.reason.slice(0, 240) : undefined };
  });
  ipcMain.handle('reports-crash-open', async event => {
    const active = reportsWorker(event);
    if (!active) return null;
    const offer = parseCrashOffer(await active.request('reports_crash_open'));
    if (worker !== active) return null;
    crashOwner = offer ? active : null;
    if (offer) log?.write('reports', `crash offer=shown send_enabled=${offer.can_send}`);
    return offer;
  });
  ipcMain.handle('reports-crash-preview', async event => {
    const active = reportsWorker(event);
    if (!active || active !== crashOwner) return null;
    const result = await readReportPreview(offset => active.request('reports_crash_preview', { offset }));
    if (worker !== active || crashOwner !== active) return null;
    log?.write('reports', 'crash preview=shown');
    return result;
  });
  ipcMain.handle('reports-crash-preference', async (event, value) => {
    const active = reportsWorker(event);
    if (!active || typeof value !== 'boolean') return null;
    const result = await reportState(active, 'reports_crash_preference', { value });
    log?.write('reports', `crash ask=${value ? 'on' : 'off'}`);
    return result;
  });
  ipcMain.handle('reports-crash-answer', async (event, answer) => {
    const active = reportsWorker(event);
    if (!active || active !== crashOwner || !['send', 'decline', 'closed', 'comment'].includes(answer)) {
      return { status: 'none' };
    }
    const result = await reportSubmission(active, 'reports_crash_answer', 'reports_crash_status', { answer });
    if (!result || !['ok', 'failed', 'none', 'declined', 'comment', 'guarded', 'disabled'].includes(result.status)) {
      return { status: 'none' };
    }
    if (result.status !== 'guarded' && result.status !== 'disabled') crashOwner = null;
    log?.write('reports', `crash answer=${answer} result=${result.status}`);
    return { status: result.status, reason: typeof result.reason === 'string' ? result.reason.slice(0, 240) : undefined };
  });
  ipcMain.handle('check-updates', async (event, automatic: unknown) => {
    if (event.sender !== window.webContents || !worker?.handshake.capabilities.includes('check_updates') ||
        worker.handshake.lock !== 'held' || !state || state.job_marker_present) return 'unavailable';
    if (automatic !== undefined && automatic !== 'home' && automatic !== 'installed' && automatic !== 'minute') return 'unavailable';
    let status = 'unavailable';
    let detail = '';
    try {
      const active = worker;
      const response = await active.request('check_updates', { automatic });
      if (worker === active && (response?.status === 'checking' || response?.status === 'recent_check' || response?.status === 'idle')) {
        status = response.status;
      } else if (worker === active && response?.status === 'last_result') {
        const age = response.age;
        const view = { ...parseUpdateCheck(response.update), age: Number.isSafeInteger(age) && age >= 0 && age < 3600 ? age : 0,
          channel: response.channel === 'preview' ? 'preview' : 'stable' };
        status = 'last_result';
        detail = ` age=${view.age} channel=${view.channel} result=${view.status}`;
        if (!window.isDestroyed()) window.webContents.send('update-checked', view);
      }
    } catch {}
    if (!automatic || status === 'checking') log?.write('update', `check request=${status}${detail}`);
    return status;
  });
  ipcMain.handle('update-apply', async (event, version) => {
    const requested = applyRequestVersion(version);
    const active = worker;
    if (event.sender !== window.webContents || !requested || !active || !applyCapable(active) ||
        active.handshake.lock !== 'held' || state?.status !== 'ready' || applying || applyPending) return { status: 'unavailable' };
    let status: string = 'unavailable';
    if (playing || state.job_marker_present) {
      status = gameSpawned || state.game_running ? 'game_running' : 'busy';
      log?.write('update', `apply requested version=${requested} result=${status}`);
      return { status };
    }
    applyPending = true;
    playing = true;
    let result: ReturnType<typeof parseApplyResult> | null = null;
    try { result = parseApplyResult(await active.request('apply_update', { version: requested }, 60_000)); } catch {}
    status = result?.status ?? 'unavailable';
    log?.write('update', `apply requested version=${requested} result=${status}`);
    if (result?.status === 'applied') {
      void beginRelaunch(active, result);
    } else if (status !== 'waiting' && applyPending) {
      applyPending = false;
      playing = false;
    }
    return { status };
  });
  ipcMain.handle('update-relaunch-retry', async event => {
    if (event.sender !== window.webContents || !applying || applying.trying) return 'unavailable';
    return spawnRelaunch();
  });
  ipcMain.handle('update-info', async event => {
    const active = worker;
    if (event.sender !== window.webContents || !active || !applyCapable(active) || playing || applying || state?.status !== 'ready') return null;
    try {
      const next = parseInspection(await active.request('inspect'));
      if (worker !== active || playing || applying) return null;
      state = next;
      return next.update_info ?? null;
    } catch { return null; }
  });
  ipcMain.on('update-card-shown', (event, name, version) => {
    const shown = cardShown(name, version);
    const key = shown ? `${shown.state} ${shown.version}` : '';
    if (event.sender !== window.webContents || !shown || cardLogged.has(key) || cardLogged.size >= CARD_LINE_LIMIT) return;
    cardLogged.add(key);
    log?.write('update', `card state=${shown.state}${shown.version ? ` version=${shown.version}` : ''}`);
  });
  function windowOutcome(outcome: string, last = true) {
    if (!playWindowOutcome) return;
    if (last) playWindowOutcome = false;
    log?.write('play', `window outcome=${outcome}`);
  }
  ipcMain.handle('play-window', event => {
    if (event.sender !== window.webContents) return { reason: null };
    const reason = playWindowReason;
    playWindowReason = null;
    return { reason };
  });
  ipcMain.on('play-window-action', (event, reason, action) => {
    if (event.sender !== window.webContents) return;
    if ((reason !== 'no_game' && reason !== 'mods_build') || (action !== 'build_then_play' && action !== 'home' && action !== 'after_update')) return;
    log?.write('play', `window reason=${reason} action=${action}`);
    playWindowOutcome = action === 'build_then_play';
  });
  ipcMain.handle('play', async event => {
    if (event.sender !== window.webContents) return { error: 'unavailable' };
    log?.write('play', 'requested');
    if (!worker || playing) {
      log?.write('play', 'result=unavailable');
      windowOutcome('unavailable');
      return playRefused('unavailable');
    }
    const active = worker;
    playing = true;
    gameSpawned = false;
    try {
      state = parseInspection(await active.request('inspect'));
      if (state.status !== 'ready' || state.job_marker_present || state.game_running) throw new Error('Not ready');
      let result: PlayResult = state.rebuild_required && !state.build_version ? { status: 'rebuild_required' }
        : parsePlayResult(await active.request('play'));
      if (result.status === 'memory') result = await answerMemory(active, result);
      log?.write('play', `result=${result.status}`);
      windowOutcome(result.status, result.status !== 'building');
      if (result.status === 'rebuild_required') return rebuildRefusal(active);
      if (result.status === 'building') return { started: true, building: true };
      if (result.status !== 'started') { playing = false; return playRefused(result.status); }
      return { started: true };
    } catch { playing = false; log?.write('play', 'result=unavailable'); windowOutcome('unavailable'); return playRefused('unavailable'); }
  });
  ipcMain.handle('cancel-job', async event => {
    if (event.sender !== window.webContents || !worker || !playing) return { error: 'unavailable' };
    try { await worker.request('cancel_job'); return { cancelling: true }; }
    catch { return { error: 'unavailable' }; }
  });
  ipcMain.handle('copy-job-report', async event => {
    if (event.sender !== window.webContents || !worker || !lastJob?.failed) return { error: 'unavailable' };
    const active = worker;
    const action = lastJob.task;
    try {
      const text = parseJobReport(await active.request('job_report'));
      if (worker !== active) throw new Error('Worker changed');
      clipboard.writeText(text);
      log?.write('job', `report copied action=${action}`);
      return { copied: true };
    } catch {
      log?.write('job', `report failed action=${action}`);
      return { error: 'unavailable' };
    }
  });
  ipcMain.handle('set-hide-while-playing', async (event, value) => {
    if (event.sender !== window.webContents || typeof value !== 'boolean' || playing || !worker ||
        worker.handshake.lock !== 'held' || state?.job_marker_present || typeof state?.hide_while_playing !== 'boolean') throw new Error('Unavailable');
    const active = worker;
    try {
      const result = await active.request('set_hide_while_playing', { value });
      if (result?.hide_while_playing !== value || worker !== active) throw new Error('Save unsuccessful');
      if (state) state.hide_while_playing = value;
      log?.write('settings', `hide_while_playing=${value ? 'on' : 'off'}`);
      return value;
    } catch {
      log?.write('settings', 'hide_while_playing=save_failed');
      throw new Error('Save unsuccessful');
    }
  });
  const padText = (info: unknown) => {
    const pad = info as { id?: unknown; mapping?: unknown; buttons?: unknown; axes?: unknown; layout?: unknown } | null;
    if (!pad || typeof pad.id !== 'string' || !['standard', 'none', ''].includes(String(pad.mapping)) ||
        !Number.isSafeInteger(pad.buttons) || !Number.isSafeInteger(pad.axes) || !['standard', 'raw'].includes(String(pad.layout))) {
      return null;
    }
    const id = pad.id.replace(/[^A-Za-z0-9 _.+=-]/g, '_').slice(0, 60);
    return `id=${id} mapping=${pad.mapping || 'none'} buttons=${pad.buttons} axes=${pad.axes} layout=${pad.layout}`;
  };
  let padConnections = 0;
  let padInputs = 0;
  ipcMain.on('controller-used', (event, info) => {
    if (event.sender !== window.webContents || !window.isFocused()) return;
    const text = padText(info);
    log?.write('input', text ? `controller=${String((info as { layout: string }).layout)} ${text}` : 'controller=unknown');
  });
  ipcMain.on('controller-connected', (event, info) => {
    if (event.sender !== window.webContents || padConnections >= 8) return;
    const text = padText(info);
    if (!text) return;
    padConnections += 1;
    log?.write('input', `connected ${text}`);
  });
  ipcMain.on('controller-input', (event, activity) => {
    const pad = activity as { buttons?: unknown; axes?: unknown } | null;
    if (event.sender !== window.webContents || padInputs >= 12 || !pad || typeof pad.buttons !== 'string' ||
        typeof pad.axes !== 'string' || !/^(none|[0-9+]{1,60})$/.test(pad.buttons) ||
        !/^(none|[0-9:+.-]{1,90})$/.test(pad.axes)) return;
    padInputs += 1;
    log?.write('input', `pad buttons=${pad.buttons} axes=${pad.axes}`);
  });
  ipcMain.on('view-opened', (event, name, source) => {
    if (event.sender !== window.webContents || !viewNames.includes(name) || !viewSources.includes(source)) return;
    if (name !== 'steam') steamSeen = null;
    if (!log) return;
    if (viewLines < viewLineLimit) {
      viewLines++;
      log.write('view', `open=${name} input=${source}`);
    } else if (viewLines === viewLineLimit) {
      viewLines++;
      log.write('view', `limit=${viewLineLimit} more not logged`);
    }
  });
  const notesLogged = new Set<string>();
  ipcMain.on('update-notes-shown', (event, version, lines, scrolls) => {
    if (event.sender !== window.webContents || typeof version !== 'string' || version.length > 64 ||
        !/^v?[0-9]+(?:\.[0-9]+)*(?:-[0-9A-Za-z.-]+)?$/.test(version) || !Number.isSafeInteger(lines) || lines < 0 || lines > 20 ||
        typeof scrolls !== 'boolean' || notesLogged.has(version) || notesLogged.size >= 20) return;
    notesLogged.add(version);
    log?.write('update', `notes version=${version} lines=${lines} scroll=${scrolls ? 'yes' : 'no'}`);
  });
  ipcMain.on('play-message-shown', (event, id, kind, characters) => {
    if (event.sender !== window.webContents || pendingPlayMessage === null || id !== pendingPlayMessage ||
        !['could_not_start', 'ended_with_error', 'game_ended', 'monitor_lost'].includes(kind) ||
        !Number.isSafeInteger(characters) || characters < 0 || characters > 1024) return;
    pendingPlayMessage = null;
    log?.write('window', `message_shown kind=${kind}${characters ? ` full_chars=${characters}` : ''}`);
  });
  ipcMain.on('renderer-ready', event => {
    if (event.sender === window.webContents) confirmation.rendererReady();
  });
  ipcMain.on('screen-shown', (event, name) => {
    if (event.sender === window.webContents && (viewNames.includes(name) || screenNames.includes(name))) screen = name;
  });
  ipcMain.on('notice-shown', (event, name) => {
    if (event.sender !== window.webContents || !log || noticesLogged.has(name)) return;
    if (name === 'write_watch' && state?.write_watch) {
      noticesLogged.add(name);
      log.write('window', `notice=write_watch verdict=${state.write_watch.verdict}`);
    } else if (name === 'rolled_back' && state?.rolled_back && worker) {
      noticesLogged.add(name);
      const { version, current } = state.rolled_back;
      const target = log;
      void worker.request('rolled_back_seen').then(() => 'saved', () => 'save_failed')
        .then(result => target.write('window', `notice=rolled_back from=${version} to=${current} result=${result}`));
    }
  });
  function closedLine() {
    const shownScreen = questionOwner ? 'consent' : crashOwner ? 'crash_offer' : screen;
    const cancelled = buildAction ?? (modsJob ? (modTask ?? 'mods') : null);
    return `closed screen=${shownScreen} seconds=${Math.round((Date.now() - startedAt.getTime()) / 1000)}` +
      (cancelled ? ` cancelled=${cancelled}` : '') + (gameSpawned ? ' game=running' : '');
  }
  let closingScreen: string | null = null;
  window.on('close', event => {
    const active = questionOwner ?? crashOwner;
    if (!active || active !== worker) return;
    event.preventDefault();
    if (closingReport) return;
    closingReport = true;
    closingScreen = questionOwner ? 'consent' : 'crash_offer';
    const action = questionOwner ? 'question' : 'crash';
    void active.request('reports_close').then(() => {
      log?.write('reports', `${action} answer=closed`);
    }).catch(() => {
      log?.write('reports', `${action} answer=close_failed`);
    }).finally(() => {
      questionOwner = crashOwner = null;
      closingReport = false;
      if (!window.isDestroyed()) window.close();
    });
  });
  window.on('closed', () => {
    if (closingScreen) screen = closingScreen;
    log?.write('window', closedLine());
    if (worker) void worker.close();
  });
  app.once('quit', (_, code) => log?.write('exit', `code=${code} play_active=${playing}`));
  window.loadFile(path.join(__dirname, 'index.html'));
});
app.on('window-all-closed', () => app.quit());
