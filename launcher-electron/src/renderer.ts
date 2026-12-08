type FirstRunPreferences = { channel: 'stable' | 'preview'; auto_check: boolean; desktop_shortcut: boolean | null };
type Result = { update_info?: UpdateInfoView; status: string; root?: string; game_dir?: string | null; reason?: string; rebuild_required?: true; build_version?: string; app_version?: string; job_marker_present?: boolean; game_running?: true | null; hide_while_playing?: boolean | null; recovery?: { state: 'alive' | 'interrupted' | 'unverified'; kind: string }; first_run_preferences?: FirstRunPreferences; first_run_requirements?: { status: string; message?: string }; write_watch?: { verdict: 'old' | 'refused'; release: string; required: string; reason: string }; rolled_back?: { version: string; current: string }; update_apply?: true; update_job?: true };
type UninstallRequest = { available: boolean; hasGame: boolean; system: string };
type PlayFeedback = { error?: string; messageId?: number; outcome?: 'game_ended' | 'monitor_lost'; code?: number | null; alarm?: boolean; message?: string; state?: Result | null };
type SaveOptions = { destination: string; with_log: boolean; waiting: boolean; pending: boolean };
type SaveImport = { status: string; files?: number; slot?: string | null; backup?: string | null; detail?: string };
type SaveExport = { status: string; name?: string; files?: number; included_log?: boolean };
type ModUpdateFile = { id: number; label: string; version: string; size: number; checked: [string | null, string | null] };
type ModUpdate = { why: 'new_file' | 'changed' | 'choose' | 'gone' | 'no_files'; author: string; url: string; files: ModUpdateFile[] };
type ModRow = {
  name: string; enabled: boolean; usable: boolean; waiting: boolean; files: number;
  patches: number; cheats: boolean; other_version: number; problem: string;
  overlaps: { name: string; files: number; wins: boolean }[]; update?: ModUpdate;
};
type ModPage = { page: number; pages: number; count: number; items: ModRow[]; gamebanana?: boolean };
type ModAction = { status: string; name?: string; problem?: string; detail?: string; page?: number };
type GbFile = { id: number; name: string; size: number; version: string; added: number | null; description: string; checked_ok: boolean; checked: [string | null, string | null] };
type GbPage = { id: number; name: string; author: string; version: string; updated: number | null; url: string; gone: boolean; rated: boolean; elsewhere: boolean; files: GbFile[] };
type GbRoot = { path: string; name: string; what: string; has_code: boolean };
type GbLayout = { file_id: number; roots: GbRoot[]; programs: number };
type GbLookup = { status: 'ok'; page: GbPage; file_index: number; layout: GbLayout | null } | { status: 'error'; message: string };
type GbInstall = { status: 'started' } | { status: 'needs_confirmation'; reasons: ('code' | 'unchecked')[] } | { status: 'refused'; reason: string; detail?: string };
type ModRemove = { status: 'removed'; name: string; kept: string[]; page: ModPage | null } | { status: 'refused' | 'failed' | 'game_running'; name: string; detail?: string };
type ModInstallEnd = { outcome: 'complete' | 'failed' | 'cancelled'; targets: string[]; code: boolean; detail?: string; task: 'mod_install' | 'mod_update'; state: Result | null };
type SteamView = { status: string; running: boolean; linux: boolean };
type InstalledKey = 'channel' | 'auto_check' | 'auto_install' | 'keep_cache' | 'warn_low_commit' | 'desktop_shortcut';
type UdmabufAction = 'apply' | 'remove';
type InstalledSettings = { game_dir: string; dump: string; channel: 'stable' | 'preview'; auto_check: boolean;
  auto_install: boolean; keep_cache: boolean; warn_low_commit: boolean | null; desktop_shortcut: boolean | null; writable: boolean; uninstall_available: boolean; discord_status: boolean | null; udmabuf_action: UdmabufAction | null; launcher_ui: 'auto' | 'tk' | null; system: string };
type BuildAction = 'install' | 'rebuild';
type RecoveryAction = 'wait' | 'stop' | 'confirm';
type BuildFeedback = { action: BuildAction | 'update'; outcome: string; state: Result | null };
type InstallDestination = { folder: string; available: number; required: number; completeImage: boolean; pathTooLong: boolean };
interface Window { launcher: { packageKind(): Promise<PackageKind>; viewOpened(name: string, source: string): void; languageInfo(): Promise<LanguageView>; languagePreference(value: string): Promise<LanguageView | null>; controllerUsed(info: unknown): void; controllerConnected(info: unknown): void; controllerInput(activity: unknown): void; discoverInstallation(): Promise<Result | null>; selectInstallation(): Promise<Result | null>; installDestination(pick: boolean): Promise<InstallDestination | null>; installDump(pick: boolean): Promise<string | null>; searchInstallDump(): Promise<{ status: 'searching' | 'complete'; file: string | null }>; install(): Promise<string>; rebuild(): Promise<string>; recoverBuild(action: RecoveryAction): Promise<string>; onRecoveryChanged(callback: (state: Result | null) => void): void; onBuildEnded(callback: (result: BuildFeedback) => void): void; setFirstRunPreference(key: keyof FirstRunPreferences, value: string | boolean): Promise<string | boolean>; setHideWhilePlaying(value: boolean): Promise<boolean>; play(): Promise<{ started?: boolean; building?: boolean; error?: string; messageId?: number; state?: Result | null }>; playWindow(): Promise<{ reason: 'no_game' | 'mods_build' | null }>; playWindowAction(reason: string, action: 'build_then_play' | 'home' | 'after_update'): void; cancelJob(): Promise<unknown>; onJobStatus(callback: (result: JobStatusFrame) => void): void; onGameWindowReady(callback: () => void): void; savesInfo(): Promise<SaveOptions>; chooseSaveExport(): Promise<string | null>; setSaveReport(value: boolean): Promise<boolean>; exportSave(): Promise<SaveExport>; importSave(source: 'archive' | 'folder'): Promise<SaveImport | null>; openSavesDir(): Promise<void>; modsList(page: number): Promise<ModPage>; modAdd(kind: 'archive' | 'folder'): Promise<ModAction | null>; modEnabled(name: string, value: boolean): Promise<ModAction>; modMove(name: string, direction: -1 | 1): Promise<ModAction>; openModsDir(): Promise<ModAction>; modRemove(name: string, page: number): Promise<ModRemove>; gbLookup(text: string): Promise<GbLookup>; gbFile(modId: number, fileId: number): Promise<{ status: 'ok'; layout: GbLayout } | { status: 'error'; message: string }>; gbInstall(modId: number, fileId: number, chosen: string[], confirmed: boolean): Promise<GbInstall>; modUpdate(name: string, fileId: number, confirmed: boolean): Promise<GbInstall>; onModUpdatesChecked(callback: () => void): void; onModInstallEnded(callback: (result: ModInstallEnd) => void): void; appearanceInfo(): Promise<AppearanceState | null>; appearancePreference(key: string, value: string | number | boolean): Promise<AppearanceState | null>; appearanceImage(): Promise<string | null>; appearanceAssets(): Promise<{ title: string | null; select: string | null; back: string | null } | null>; appearanceBackground(choose: boolean): Promise<{ status: string; appearance: AppearanceState | null } | null>; steamInfo(): Promise<SteamView>; steamAdd(): Promise<{ status: string; detail?: string; view: SteamView }>; settingsInfo(): Promise<InstalledSettings>; settingsDiscord(value: boolean): Promise<boolean>; settingsLauncher(value: string): Promise<'auto' | 'tk'>; settingsUdmabuf(action: UdmabufAction): Promise<{ status: string; action: UdmabufAction | null }>; uninstall(removeGame: boolean): Promise<string>; uninstallCancelled(): void; settingsPreference(key: InstalledKey, value: string | boolean): Promise<string | boolean>; settingsDump(): Promise<{ status: string; name?: string } | null>; settingsOpen(target: 'game' | 'logs'): Promise<void>; reportsHome(after: string): Promise<ReportsState | null>; reportsStatus(): Promise<ReportsState | null>; reportsTouch(): Promise<ReportsState | null>; reportsAnswer(answer: string): Promise<ReportsState | null>; reportsConsent(value: boolean): Promise<ReportsState | null>; reportsPreview(): Promise<{ text: string; example: boolean } | null>; reportsComment(text: string, attach: boolean): Promise<{ status: string; reason?: string }>; reportsCrashOpen(): Promise<CrashOffer | null>; reportsCrashPreview(): Promise<{ text: string; example: boolean } | null>; reportsCrashPreference(value: boolean): Promise<ReportsState | null>; reportsCrashAnswer(answer: string): Promise<{ status: string; reason?: string }>; checkUpdates(automatic?: AutomaticUpdateCheck): Promise<string>; updateApply(version: string): Promise<{ status: string }>; updateRelaunchRetry(): Promise<string>; updateInfo(): Promise<UpdateInfoView | null>; updateCardShown(state: string, version: string): void; onUpdateRestart(callback: (result: { phase: 'restarting' | 'failed'; version: string }) => void): void; onUpdateApplyFailed(callback: (result: { version: string; reason: string }) => void): void; updateNotesShown(version: string, lines: number, scrolls: boolean): void; onUpdateChecked(callback: (update: UpdateView) => void): void; onPlayEnded(callback: (result: PlayFeedback) => void): void; playMessageShown(id: number, kind: string, characters: number): void; screenShown(name: string): void; noticeShown(name: 'write_watch' | 'rolled_back'): void; rendererReady(): void; uninstallRequest(): Promise<UninstallRequest | null>; copyJobReport(): Promise<{ copied?: boolean; error?: string }> } }
const statusElement = document.querySelector<HTMLElement>('#status')!;
const detail = document.querySelector<HTMLElement>('#detail')!;
const button = document.querySelector<HTMLButtonElement>('#select')!;
const rebuildButton = document.querySelector<HTMLButtonElement>('#rebuild')!;
const playButton = document.querySelector<HTMLButtonElement>('#play')!;
const cancelJob = document.querySelector<HTMLButtonElement>('#cancel-job')!;
const hideWhilePlaying = document.querySelector<HTMLInputElement>('#hide-while-playing')!;
const railNav = document.querySelector<HTMLElement>('#views')!;
const homeButton = document.querySelector<HTMLButtonElement>('#home-button')!;
const viewHome = document.querySelector<HTMLElement>('#view-home')!;
const savesControl = document.querySelector<HTMLElement>('#saves-control')!;
const savesButton = document.querySelector<HTMLButtonElement>('#saves-button')!;
const savesPanel = document.querySelector<HTMLElement>('#saves-panel')!;
const saveDestination = document.querySelector<HTMLElement>('#save-export-destination')!;
const chooseSaveExport = document.querySelector<HTMLButtonElement>('#choose-save-export')!;
const includeSaveReport = document.querySelector<HTMLInputElement>('#include-save-report')!;
const exportSaveButton = document.querySelector<HTMLButtonElement>('#export-save')!;
const saveResult = document.querySelector<HTMLElement>('#save-result')!;
const importSaveButton = document.querySelector<HTMLButtonElement>('#import-save')!;
const importSaveFolder = document.querySelector<HTMLButtonElement>('#import-save-folder')!;
const openSavesDir = document.querySelector<HTMLButtonElement>('#open-saves-dir')!;
const pendingSaveImport = document.querySelector<HTMLElement>('#pending-save-import')!;
const modsControl = document.querySelector<HTMLElement>('#mods-control')!;
const modsButton = document.querySelector<HTMLButtonElement>('#mods-button')!;
const modsPanel = document.querySelector<HTMLElement>('#mods-panel')!;
const modsList = document.querySelector<HTMLOListElement>('#mods-list')!;
const modsEmpty = document.querySelector<HTMLElement>('#mods-empty')!;
const openModsDir = document.querySelector<HTMLButtonElement>('#open-mods-dir')!;
const addModFolder = document.querySelector<HTMLButtonElement>('#add-mod-folder')!;
const addModArchive = document.querySelector<HTMLButtonElement>('#add-mod-archive')!;
const addModGamebanana = document.querySelector<HTMLButtonElement>('#add-mod-gamebanana')!;
const gbPanel = document.querySelector<HTMLElement>('#gb-panel')!;
const gbBack = document.querySelector<HTMLButtonElement>('#gb-back')!;
const gbRef = document.querySelector<HTMLInputElement>('#gb-ref')!;
const gbSearch = document.querySelector<HTMLButtonElement>('#gb-search')!;
const gbMessage = document.querySelector<HTMLElement>('#gb-message')!;
const gbResult = document.querySelector<HTMLElement>('#gb-result')!;
const gbName = document.querySelector<HTMLElement>('#gb-name')!;
const gbAuthor = document.querySelector<HTMLElement>('#gb-author')!;
const gbNotes = document.querySelector<HTMLElement>('#gb-notes')!;
const gbFileRow = document.querySelector<HTMLElement>('#gb-file-row')!;
const gbFile = document.querySelector<HTMLSelectElement>('#gb-file')!;
const gbFileInfo = document.querySelector<HTMLElement>('#gb-file-info')!;
const gbVariants = document.querySelector<HTMLFieldSetElement>('#gb-variants')!;
const gbVariantList = document.querySelector<HTMLElement>('#gb-variant-list')!;
const gbInstall = document.querySelector<HTMLButtonElement>('#gb-install')!;
const modRemoveDialog = document.querySelector<HTMLDialogElement>('#mod-remove-dialog')!;
const modRemoveHeading = document.querySelector<HTMLElement>('#mod-remove-heading')!;
const modRemoveCancel = document.querySelector<HTMLButtonElement>('#mod-remove-cancel')!;
const modRemoveConfirm = document.querySelector<HTMLButtonElement>('#mod-remove-confirm')!;
const gbWarningDialog = document.querySelector<HTMLDialogElement>('#gb-warning-dialog')!;
const gbWarningText = document.querySelector<HTMLElement>('#gb-warning-text')!;
const gbWarningTitle = document.querySelector<HTMLElement>('#gb-warning-heading span')!;
const gbWarningCancel = document.querySelector<HTMLButtonElement>('#gb-warning-cancel')!;
const gbWarningConfirm = document.querySelector<HTMLButtonElement>('#gb-warning-confirm')!;
const modsPagination = document.querySelector<HTMLElement>('#mods-pagination')!;
const previousModPage = document.querySelector<HTMLButtonElement>('#previous-mod-page')!;
const nextModPage = document.querySelector<HTMLButtonElement>('#next-mod-page')!;
const modsPageNumber = document.querySelector<HTMLElement>('#mods-page-number')!;
const modsResult = document.querySelector<HTMLElement>('#mods-result')!;
const steamControl = document.querySelector<HTMLElement>('#steam-control')!;
const steamButton = document.querySelector<HTMLButtonElement>('#steam-button')!;
const steamPanel = document.querySelector<HTMLElement>('#steam-panel')!;
const steamStatus = document.querySelector<HTMLElement>('#steam-status')!;
const steamRequirement = document.querySelector<HTMLElement>('#steam-requirement')!;
const steamAdd = document.querySelector<HTMLButtonElement>('#steam-add')!;
const steamResult = document.querySelector<HTMLElement>('#steam-result')!;
const settingsControl = document.querySelector<HTMLElement>('#settings-control')!;
const settingsButton = document.querySelector<HTMLButtonElement>('#settings-button')!;
const settingsPanel = document.querySelector<HTMLElement>('#settings-panel')!;
const settingsFields = document.querySelector<HTMLFieldSetElement>('#settings-fields')!;
const settingsChannel = document.querySelector<HTMLSelectElement>('#settings-channel')!;
const settingsChecks = {
  auto_check: document.querySelector<HTMLInputElement>('#settings-auto-check')!,
  auto_install: document.querySelector<HTMLInputElement>('#settings-auto-install')!,
  keep_cache: document.querySelector<HTMLInputElement>('#settings-keep-cache')!,
  warn_low_commit: document.querySelector<HTMLInputElement>('#settings-warn-commit')!,
  desktop_shortcut: document.querySelector<HTMLInputElement>('#settings-desktop')!,
};
const settingsDesktopOption = document.querySelector<HTMLElement>('#settings-desktop-option')!;
const gameEndNotice = document.querySelector<HTMLElement>('#game-end-notice')!;
const gameEndMessage = document.querySelector<HTMLElement>('#game-end-message')!;
const rolledBackNotice = document.querySelector<HTMLElement>('#rolled-back-notice')!;
const rolledBackMessage = document.querySelector<HTMLElement>('#rolled-back-message')!;
const kernelNotice = document.querySelector<HTMLElement>('#kernel-notice')!;
const kernelHeading = document.querySelector<HTMLElement>('#kernel-heading')!;
const kernelMessage = document.querySelector<HTMLElement>('#kernel-message')!;
const uninstallRemoveOption = document.querySelector<HTMLElement>('#uninstall-remove-option')!;
const settingsUdmabuf = document.querySelector<HTMLButtonElement>('#settings-udmabuf')!;
const settingsDiscordOption = document.querySelector<HTMLElement>('#settings-discord-option')!;
const settingsDiscord = document.querySelector<HTMLInputElement>('#settings-discord')!;
const settingsLauncherOption = document.querySelector<HTMLElement>('#settings-launcher-option')!;
const settingsLauncherUnavailable = document.querySelector<HTMLElement>('#settings-launcher-unavailable')!;
const settingsLauncher = document.querySelector<HTMLSelectElement>('#settings-launcher')!;
const settingsCommitOption = document.querySelector<HTMLElement>('#settings-commit-option')!;
const settingsGameDir = document.querySelector<HTMLElement>('#settings-game-dir')!;
const settingsDumpName = document.querySelector<HTMLElement>('#settings-dump-name')!;
const settingsDump = document.querySelector<HTMLButtonElement>('#settings-dump')!;
const settingsOpenGame = document.querySelector<HTMLButtonElement>('#settings-open-game')!;
const settingsOpenLogs = document.querySelector<HTMLButtonElement>('#settings-open-logs')!;
const settingsResult = document.querySelector<HTMLElement>('#settings-result')!;
const uninstallOpen = document.querySelector<HTMLButtonElement>('#uninstall-open')!;
const uninstallDialog = document.querySelector<HTMLDialogElement>('#uninstall-dialog')!;
const uninstallLinuxNote = document.querySelector<HTMLElement>('#uninstall-linux-note')!;
const uninstallRemoveGame = document.querySelector<HTMLInputElement>('#uninstall-remove-game')!;
const uninstallGameChoice = document.querySelector<HTMLElement>('#uninstall-game-choice')!;
const uninstallCancel = document.querySelector<HTMLButtonElement>('#uninstall-cancel')!;
const uninstallConfirm = document.querySelector<HTMLButtonElement>('#uninstall-confirm')!;
const uninstallResult = document.querySelector<HTMLElement>('#uninstall-result')!;
const settingError = document.querySelector<HTMLElement>('#setting-error')!;
const installButton = document.querySelector<HTMLButtonElement>('#begin-install')!;
const recoveryControls = document.querySelector<HTMLElement>('#recovery-controls')!;
const waitBuild = document.querySelector<HTMLButtonElement>('#wait-build')!;
const confirmRecovery = document.querySelector<HTMLButtonElement>('#confirm-recovery')!;
const stopBuild = document.querySelector<HTMLButtonElement>('#stop-build')!;
const firstRunRequirements = document.querySelector<HTMLElement>('#first-run-requirements')!;
const firstRun = document.querySelector<HTMLElement>('#first-run')!;
const heroEyebrow = document.querySelector<HTMLElement>('#hero-eyebrow')!;
const heroTitle = document.querySelector<HTMLElement>('#hero-title')!;
const heroIntro = document.querySelector<HTMLElement>('#hero-intro')!;
const packageTag = document.querySelector<HTMLElement>('#package-tag')!;
const privateNote = document.querySelector<HTMLElement>('#private-note')!;
const gameFolderSpace = document.querySelector<HTMLElement>('#game-folder-space')!;
const gameFolderProposal = document.querySelector<HTMLElement>('#game-folder-proposal')!;
const pickGameFolder = document.querySelector<HTMLButtonElement>('#pick-game-folder')!;
const gameFolderError = document.querySelector<HTMLElement>('#game-folder-error')!;
const gameDumpProposal = document.querySelector<HTMLElement>('#game-dump-proposal')!;
const pickGameDump = document.querySelector<HTMLButtonElement>('#pick-game-dump')!;
const gameDumpError = document.querySelector<HTMLElement>('#game-dump-error')!;
const firstRunOptions = document.querySelector<HTMLFieldSetElement>('#first-run-preferences')!;
const firstRunChannel = document.querySelector<HTMLSelectElement>('#first-run-channel')!;
const firstRunAutoCheck = document.querySelector<HTMLInputElement>('#first-run-auto-check')!;
const firstRunDesktop = document.querySelector<HTMLInputElement>('#first-run-desktop')!;
const firstRunDesktopOption = document.querySelector<HTMLElement>('#first-run-desktop-option')!;
const firstRunSettingsError = document.querySelector<HTMLElement>('#first-run-settings-error')!;
const steamLabels: Record<string, string> = {
  added: 'Atalho disponível na Steam',
  available: 'Steam encontrada',
  flatpak_unsupported: 'Use a Steam nativa. O sandbox padrão do Flatpak impede o acesso ao launcher.',
  not_found: 'Steam não encontrada.',
  not_built: 'O jogo precisa estar compilado para receber um atalho.',
  unavailable: 'Não foi possível verificar a Steam.',
};
const messages: Record<string, string> = { ready: 'Instalação encontrada', not_ready: 'Jogo não está pronto', not_configured: 'Jogo não configurado', inspection_error: 'Não foi possível verificar' };
let installation: Result | null = null;
let selecting = false;
let playing = false;
let gameWindowReady = false;
let savesBusy = false;
let saveOptions: SaveOptions | null = null;
let modPage: ModPage | null = null;
let modsBusy = false;
let gbOpen = false;
let gb: { page: GbPage; fileIndex: number; layouts: Map<number, GbLayout>; chosen: Set<string> } | null = null;
let removingMod: string | null = null;
let gamebananaSupported = false;
let steamView: SteamView | null = null;
let steamBusy = false;
let launcherSettings: InstalledSettings | null = null;
let settingsBusy = false;
let savingPreference = false;
let playFailed = false;
let choosingSource = false;
let recoveryAction: 'wait' | 'stop' | null = null;
let askingRecovery = false;
let proposedFolder: InstallDestination | null = null;
let proposedDump: string | null = null;
let pendingView: ViewName | null = null;
let lastGameMessage = '';
let announcedScreen = '';
const announcedNotices = new Set<'write_watch' | 'rolled_back'>();

function announceScreen() {
  const view = currentView();
  const screen = uninstallDialog.open ? 'uninstall' : view === 'home' && !firstRun.hidden ? 'first_run' : view;
  if (screen !== announcedScreen) {
    announcedScreen = screen;
    window.launcher.screenShown(screen);
  }
}

function setText(element: HTMLElement, text: string) {
  if (element.textContent !== text) element.textContent = text;
}

function showNotice(name: 'write_watch' | 'rolled_back', card: HTMLElement, shown: boolean) {
  card.hidden = !shown;
  if (shown && !viewHome.hidden && !announcedNotices.has(name)) {
    announcedNotices.add(name);
    window.launcher.noticeShown(name);
  }
}

function updateNotices(ready: boolean) {
  gameEndNotice.hidden = !lastGameMessage;
  setText(gameEndMessage, lastGameMessage);
  const rolledBack = ready ? installation?.rolled_back : undefined;
  setText(rolledBackMessage, rolledBack
    ? tr('A versão {value1} não iniciou, então o NX2Saria voltou para a {value2}.', { value1: rolledBack.version, value2: rolledBack.current }) : '');
  showNotice('rolled_back', rolledBackNotice, Boolean(rolledBack));
  const kernel = ready ? installation?.write_watch : undefined;
  setText(kernelHeading, kernel
    ? tr(kernel.verdict === 'old' ? 'Kernel antigo demais' : 'Rastreamento de memória desativado') : '');
  let warning = '';
  if (kernel?.verdict === 'old') {
    warning = tr('O Linux {value1} é anterior ao {value2}: o jogo não consegue acompanhar a memória que escreveu e fica muito mais lento, cerca de 1 fps onde essa memória não é compartilhada com a GPU pelo udmabuf. Atualize o sistema para o Linux {value2} ou mais novo antes de jogar.',
      { value1: kernel.release, value2: kernel.required });
  } else if (kernel) {
    warning = tr('O Linux {value1} recusou o rastreamento de memória que o jogo precisa{value2}: ele fica muito mais lento, cerca de 1 fps onde essa memória não é compartilhada com a GPU pelo udmabuf. O jogo precisa do Linux {value3} ou mais novo, compilado com userfaultfd, e sem sandbox que o bloqueie (um perfil de Flatpak ou de contêiner).',
      { value1: kernel.release, value2: kernel.reason ? ` (${kernel.reason})` : '', value3: kernel.required });
  }
  setText(kernelMessage, warning);
  showNotice('write_watch', kernelNotice, Boolean(kernel));
  if (kernel) playButton.setAttribute('aria-describedby', 'kernel-heading kernel-message');
  else playButton.removeAttribute('aria-describedby');
}

type ViewName = 'home' | 'saves' | 'mods' | 'steam' | 'appearance' | 'settings';

function currentView(): ViewName {
  if (saveOptions) return 'saves';
  if (modPage) return 'mods';
  if (steamView) return 'steam';
  if (appearanceOpen) return 'appearance';
  if (launcherSettings) return 'settings';
  return pendingView ?? 'home';
}

let viewToken = 0;

function closeViews(keep: ViewName = 'home') {
  viewToken++;
  if (keep !== 'saves') { saveOptions = null; saveResult.textContent = ''; }
  if (keep !== 'mods') { modPage = null; modsResult.textContent = ''; gbOpen = false; gb = null; gbMessage.textContent = ''; }
  if (keep !== 'steam') { steamView = null; steamResult.textContent = ''; }
  if (keep !== 'appearance') appearanceOpen = false;
  if (keep !== 'settings') { launcherSettings = null; settingsResult.textContent = ''; }
  pendingView = keep === 'home' ? null : keep;
}

function announceView(name: ViewName, event: MouseEvent) {
  window.launcher.viewOpened(name, inputSource(event));
}

const viewElements: Record<ViewName, HTMLElement> = { home: viewHome, saves: savesControl, mods: modsControl,
  steam: steamControl, appearance: appearanceControl, settings: settingsControl };
const railItems: Record<ViewName, HTMLButtonElement> = { home: homeButton, saves: savesButton, mods: modsButton,
  steam: steamButton, appearance: appearanceButton, settings: settingsButton };

function focusOpenedView(keyboard: boolean, name: ViewName) {
  if (!keyboard || currentView() !== name) return;
  if (!focusFirstInView(viewElements[name]) && !railItems[name].disabled) focusLauncherControl(railItems[name]);
}

function toggleView(name: ViewName, event: MouseEvent, load: (token: number) => Promise<void>) {
  const keyboard = event.detail === 0;
  if (currentView() === name) {
    closeViews();
    updateControls();
    announceView('home', event);
    return;
  }
  closeViews(name);
  announceView(name, event);
  void load(viewToken).then(() => focusOpenedView(keyboard, name));
}

new MutationObserver(() => { detail.title = detail.textContent ?? ''; })
  .observe(detail, { childList: true, characterData: true, subtree: true });
detail.title = detail.textContent ?? '';

function labelRail() {
  railNav.setAttribute('aria-label', tr('Navegação principal'));
  for (const item of railNav.querySelectorAll<HTMLButtonElement>('button')) {
    item.title = item.querySelector('.rail-label')?.textContent ?? '';
  }
}

type PackageKind = 'development' | 'private' | 'release';
let packageKind: PackageKind | null = null;

function renderHome() {
  const status = installation?.status;
  let eyebrow = 'NX2SARIA';
  let title = 'Escolha sua instalação.';
  let intro = 'Selecione a pasta do launcher, a que contém app e data.';
  if (status === 'not_configured' || status === 'not_ready') {
    eyebrow = 'PRIMEIRA INSTALAÇÃO';
    title = 'Vamos preparar o jogo.';
    intro = 'Confira a pasta do jogo e o dump e use Iniciar instalação.';
  } else if (status === 'ready' && installation?.rebuild_required) {
    eyebrow = 'SUA AVENTURA CONTINUA';
    title = 'Quase lá.';
    intro = 'O launcher mudou desde a última compilação. Recompile o jogo para jogar com a versão nova.';
  } else if (status === 'ready') {
    eyebrow = 'SUA AVENTURA CONTINUA';
    title = 'Bem-vindo de volta.';
    intro = 'Tudo pronto. Use Jogar na barra abaixo.';
  }
  heroEyebrow.textContent = tr(eyebrow);
  heroTitle.textContent = tr(title);
  heroIntro.textContent = tr(intro) + (status === 'ready' && installation?.rebuild_required && installation.build_version ? tr(' Você ainda pode jogar com o build anterior.') : '');
  packageTag.hidden = packageKind === null || packageKind === 'release';
  packageTag.firstElementChild!.textContent = packageKind === 'private' ? tr('TESTE') : tr('DESENVOLVIMENTO');
  privateNote.hidden = packageKind !== 'private';
}

function updateControls() {
  const focused = document.activeElement;
  const ready = installation?.status === 'ready';
  let view = currentView();
  if (view === 'appearance' ? !appearanceState : view !== 'home' && !ready) {
    closeViews();
    view = 'home';
  }
  viewHome.hidden = view !== 'home';
  savesControl.hidden = view !== 'saves';
  modsControl.hidden = view !== 'mods';
  steamControl.hidden = view !== 'steam';
  appearanceControl.hidden = view !== 'appearance';
  settingsControl.hidden = view !== 'settings';
  const rail: [ViewName, HTMLButtonElement][] = [['home', homeButton], ['saves', savesButton], ['mods', modsButton],
    ['steam', steamButton], ['appearance', appearanceButton], ['settings', settingsButton]];
  for (const [name, item] of rail) {
    if (name === view) item.setAttribute('aria-current', 'page');
    else item.removeAttribute('aria-current');
    if (name !== 'home') item.setAttribute('aria-expanded', String(name === view));
  }
  labelRail();
  renderHome();
  document.documentElement.dataset.state = firstRun.hidden ? (ready ? 'ready' : 'idle') : 'first-run';
  const busy = selecting || playing || savingPreference || choosingSource || savesBusy || modsBusy || steamBusy || appearanceBusy || settingsBusy || updateBusy();
  button.disabled = busy || askingRecovery || savesBusy;
  savesButton.hidden = !ready;
  const savesDisabled = selecting || savingPreference || choosingSource || askingRecovery || savesBusy || modsBusy || steamBusy || appearanceBusy || settingsBusy ||
    (playing && !gameWindowReady) || installation?.job_marker_present === true;
  savesButton.disabled = chooseSaveExport.disabled = includeSaveReport.disabled = exportSaveButton.disabled = savesDisabled;
  openSavesDir.disabled = savesDisabled;
  importSaveButton.disabled = importSaveFolder.disabled = savesDisabled || playing || installation?.game_running === true;
  savesPanel.hidden = !saveOptions;
  reportSettingsButton.disabled = busy || installation?.job_marker_present === true;
  if (saveOptions) {
    saveDestination.textContent = saveOptions.destination;
    includeSaveReport.checked = saveOptions.with_log;
    pendingSaveImport.hidden = !saveOptions.pending;
    importSaveButton.textContent = saveOptions.waiting ? tr("Importar save da pasta") : tr("Importar save");
  }
  modsButton.hidden = !ready;
  modsPanel.hidden = !modPage || gbOpen;
  gbPanel.hidden = !modPage || !gbOpen;
  const modsDisabled = savesDisabled || !ready;
  modsButton.disabled = openModsDir.disabled = addModFolder.disabled = addModArchive.disabled = addModGamebanana.disabled = modsDisabled;
  addModGamebanana.hidden = !gamebananaSupported;
  updateGbControls(modsDisabled);
  previousModPage.disabled = modsDisabled || !modPage || modPage.page === 0;
  nextModPage.disabled = modsDisabled || !modPage || modPage.page + 1 === modPage.pages;
  const orderDisabled = modsDisabled || playing || installation?.game_running === true;
  for (const control of modsList.querySelectorAll<HTMLInputElement | HTMLButtonElement | HTMLSelectElement>('input, button, select')) {
    control.disabled = orderDisabled || control.hasAttribute('data-at-boundary');
  }
  steamButton.hidden = !ready;
  steamPanel.hidden = !steamView;
  steamButton.disabled = savesDisabled || !ready;
  steamAdd.disabled = steamButton.disabled || (steamView?.status !== 'available' && steamView?.status !== 'added');
  steamAdd.textContent = steamView?.status === 'added' ? tr("Atualizar atalho da Steam") : tr("Adicionar à Steam");
  if (steamView) {
    steamStatus.textContent = tr(steamLabels[steamView.status] || steamLabels.unavailable);
    steamRequirement.textContent = steamView.status === 'available' || steamView.status === 'added'
      ? (steamView.linux ? tr("Feche a Steam para alterar o atalho. Você pode reabri-la ao terminar.") :
        tr("A Steam será reiniciada se estiver aberta.")) : '';
  }
  updateAppearanceControls(selecting || savingPreference || choosingSource || savesBusy || modsBusy || steamBusy ||
    settingsBusy || (playing && !gameWindowReady) || installation?.job_marker_present === true);
  settingsButton.hidden = !ready;
  settingsPanel.hidden = !launcherSettings;
  const settingsOpeningDisabled = selecting || settingsBusy || savingPreference || choosingSource || savesBusy || modsBusy || steamBusy || appearanceBusy;
  settingsButton.disabled = settingsOpeningDisabled;
  settingsOpenLogs.disabled = settingsOpeningDisabled;
  settingsOpenGame.disabled = settingsOpeningDisabled || !launcherSettings?.game_dir;
  uninstallOpen.hidden = !launcherSettings?.uninstall_available;
  uninstallOpen.disabled = busy || !launcherSettings?.writable || installation?.game_running === true ||
    installation?.job_marker_present === true;
  languageSelect.disabled = busy || !languageView?.writable || installation?.job_marker_present === true;
  settingsFields.disabled = settingsDump.disabled = settingsLauncher.disabled =
    busy || !launcherSettings?.writable || installation?.job_marker_present === true;
  settingsCommitOption.hidden = launcherSettings?.warn_low_commit == null;
  settingsDesktopOption.hidden = launcherSettings?.desktop_shortcut == null;
  settingsDiscordOption.hidden = launcherSettings?.discord_status == null;
  settingsLauncherOption.hidden = !launcherSettings?.launcher_ui;
  settingsLauncherUnavailable.hidden = !launcherSettings || Boolean(launcherSettings.launcher_ui);
  settingsDiscord.disabled = settingsUdmabuf.disabled = installation?.game_running === true;
  settingsUdmabuf.hidden = !launcherSettings?.udmabuf_action;
  if (launcherSettings?.udmabuf_action) {
    settingsUdmabuf.textContent = launcherSettings.udmabuf_action === 'apply'
      ? tr('Aplicar correção do udmabuf') : tr('Remover correção do udmabuf');
  }
  if (launcherSettings && !settingsBusy) {
    languageSelect.value = languageView?.choice ?? 'automatic';
    settingsChannel.value = launcherSettings.channel;
    settingsDiscord.checked = launcherSettings.discord_status === true;
    if (launcherSettings.launcher_ui) settingsLauncher.value = launcherSettings.launcher_ui;
    settingsGameDir.textContent = launcherSettings.game_dir || tr("Não escolhida");
    settingsDumpName.textContent = launcherSettings.dump || tr("Nenhum dump registrado");
    for (const key of Object.keys(settingsChecks) as (keyof typeof settingsChecks)[]) {
      settingsChecks[key].checked = launcherSettings[key] === true;
    }
  }
  renderUpdateControl(busy);
  const previousBuild = installation?.recovery?.state;
  recoveryControls.hidden = previousBuild !== 'alive' && previousBuild !== 'unverified';
  stopBuild.hidden = previousBuild !== 'alive';
  confirmRecovery.hidden = previousBuild !== 'unverified';
  confirmRecovery.disabled = busy || askingRecovery;
  waitBuild.disabled = busy || askingRecovery || recoveryAction !== null;
  stopBuild.disabled = busy || askingRecovery || recoveryAction === 'stop';
  playButton.disabled = busy || playFailed || installation?.status !== 'ready' ||
    (installation.rebuild_required === true && !installation.build_version) || installation.job_marker_present === true || installation.game_running === true;
  rebuildButton.hidden = installation?.status !== 'ready';
  rebuildButton.toggleAttribute('data-rebuild-required', installation?.rebuild_required === true);
  rebuildButton.disabled = busy || rebuildButton.hidden ||
    installation?.job_marker_present === true || installation?.game_running === true;
  hideWhilePlaying.disabled = busy || typeof installation?.hide_while_playing !== 'boolean';
  pickGameFolder.disabled = pickGameDump.disabled = busy || firstRun.hidden;
  installButton.disabled = busy || firstRun.hidden || !proposedFolder || !proposedDump || proposedFolder.pathTooLong ||
    installation?.job_marker_present === true || installation?.game_running === true;
  const requirements = installation?.first_run_requirements;
  let notice = '';
  if (requirements?.status === 'runtime_zstd_missing') {
    notice = tr("O runtime do launcher está sem suporte a Zstandard. Repare a instalação pelo launcher atual.");
  } else if (requirements?.status === 'linux_tools_missing') {
    notice = requirements.message ?? '';
  } else if (requirements?.status === 'linux_check_failed') {
    notice = tr("Não foi possível verificar as ferramentas de compilação no Linux.");
  }
  firstRunRequirements.textContent = notice;
  firstRunRequirements.hidden = !notice;
  const preferences = installation?.first_run_preferences;
  firstRunOptions.hidden = !preferences;
  firstRunOptions.disabled = busy;
  firstRunDesktopOption.hidden = preferences?.desktop_shortcut == null;
  if (!savingPreference) {
    hideWhilePlaying.checked = installation?.hide_while_playing === true;
    firstRunChannel.value = preferences?.channel ?? 'stable';
    firstRunAutoCheck.checked = preferences?.auto_check === true;
    firstRunDesktop.checked = preferences?.desktop_shortcut === true;
  }
  updateNotices(ready);
  announceScreen();
  updateJobControls();
  if (focused instanceof HTMLElement && focused !== document.body && !activeDialog() && focused.getClientRects().length === 0) {
    focusLauncherControl(homeButton);
  }
}

function buildVersionNotice(result: Result) {
  return tr('O jogo foi compilado com {value1}. Recompilar o jogo atualiza para {value2}.',
    { value1: result.build_version, value2: result.app_version });
}

function showRequiredRebuild() {
  statusElement.textContent = tr('Recompilação necessária');
  detail.textContent = tr('Selecione Recompilar o jogo para terminar a compilação antes de jogar.');
}

function showResult(result: Result | null) {
  if (!result) { statusElement.textContent = tr("Nenhuma instalação selecionada"); detail.textContent = tr("Use o instalador atual do NX2Saria para uma primeira instalação ou selecione a pasta de uma instalação existente."); return; }
  if (result.update_job) {
    statusElement.textContent = tr("Concluindo a atualização…");
    detail.textContent = tr("Aguarde a compilação ou cancele.");
    cancelJob.querySelector('span')!.textContent = tr("Cancelar atualização");
    return;
  }
  statusElement.textContent = tr(messages[result.status] || "Estado desconhecido");
  if (result.reason === 'invalid_root_argument') {
    detail.textContent = tr('O argumento --launcher-root precisa indicar o caminho absoluto da instalação.');
    return;
  }
  if (result.reason === 'worker_busy') { detail.textContent = tr("Outra instância está usando a instalação. Se o jogo ainda estiver aberto, aguarde ele terminar."); return; }
  if (result.reason === 'installation_required') { detail.textContent = tr("Use o instalador atual do NX2Saria e selecione a pasta da instalação."); return; }
  if (result.reason === 'runtime_incompatible') { detail.textContent = tr("Atualize ou repare esta instalação pelo launcher atual do NX2Saria e tente novamente."); return; }
  if (result.recovery?.state === 'alive') {
    statusElement.textContent = tr("Uma compilação anterior ainda está rodando");
    detail.textContent = tr("Aguarde a compilação terminar antes de jogar, instalar ou recompilar.");
    return;
  }
  if (result.recovery?.state === 'unverified') {
    statusElement.textContent = tr("Não foi possível verificar a compilação anterior");
    detail.textContent = tr("Há um registro de um trabalho interrompido. A instalação fica bloqueada enquanto esse trabalho puder estar em andamento.");
    return;
  }
  if (result.rebuild_required) {
    if (result.build_version) detail.textContent = buildVersionNotice(result);
    else showRequiredRebuild();
    return;
  }
  if (result.recovery?.state === 'interrupted') {
    detail.textContent = result.status === 'ready'
      ? tr("A compilação anterior não terminou. Jogar abre a última versão pronta. Recompilar retoma o trabalho.")
      : tr("A instalação anterior não terminou. Iniciar instalação retoma o trabalho das etapas concluídas.");
    return;
  }
  detail.textContent = (result.game_dir || result.root || tr("Confira a instalação e tente novamente.")) + (result.job_marker_present ? tr(" Há um registro de trabalho: ele pode estar em andamento ou ter sido interrompido.") : '') + (result.game_running === true ? tr(" O jogo já está em execução.") : '');
}
async function showInstallDestination(pick: boolean) {
  choosingSource = true;
  updateControls();
  gameFolderError.textContent = '';
  try {
    const proposal = await window.launcher.installDestination(pick);
    if (proposal) {
      proposedFolder = proposal;
      gameFolderProposal.textContent = proposal.folder;
      const note = proposal.completeImage ? tr("A imagem do jogo já está pronta.") : tr("A instalação precisa de cerca de {value1} GB.", { value1: proposal.required });
      gameFolderSpace.textContent = tr("{value1} GB disponíveis. {value2}", { value1: proposal.available, value2: note });
    }
  } catch {
    gameFolderError.textContent = tr("Não foi possível verificar a pasta do jogo.");
  } finally {
    if (proposedFolder?.pathTooLong && !gameFolderError.textContent) {
      gameFolderError.textContent = tr("O caminho é longo demais para as ferramentas do Windows. Escolha uma pasta com um caminho mais curto.");
    }
    choosingSource = false;
    updateControls();
  }
}
pickGameFolder.onclick = () => { void showInstallDestination(true); };

async function showInstallDump(pick: boolean) {
  choosingSource = true;
  updateControls();
  gameDumpError.textContent = '';
  try {
    const file = await window.launcher.installDump(pick);
    if (file || !pick) {
      proposedDump = file;
      gameDumpProposal.textContent = file ?? tr("Nenhum dump escolhido");
    }
  } catch {
    gameDumpError.textContent = tr("O arquivo selecionado não é um dump válido do jogo.");
  } finally {
    choosingSource = false;
    updateControls();
  }
}
pickGameDump.onclick = () => { void showInstallDump(true); };

async function searchForDump(selected: Result) {
  gameDumpProposal.textContent = tr("Procurando o dump do jogo…");
  while (installation === selected && !proposedDump && !firstRun.hidden) {
    try {
      const result = await window.launcher.searchInstallDump();
      if (installation !== selected || proposedDump || firstRun.hidden) return;
      if (result.status === 'complete') {
        proposedDump = result.file;
        gameDumpProposal.textContent = proposedDump ?? tr("Nenhum dump encontrado");
        updateControls();
        return;
      }
    } catch {
      if (installation === selected && !proposedDump && !firstRun.hidden) gameDumpProposal.textContent = tr("Escolha o dump do jogo");
      return;
    }
    await new Promise(resolve => setTimeout(resolve, 300));
  }
}

async function openRequestedUninstall(request: UninstallRequest) {
  const unavailable = tr('A desinstalação não está disponível nesta instalação.');
  if (installation?.status === 'ready') {
    closeViews('settings');
    const token = viewToken;
    await runSettingsAction(async () => {
      const options = await window.launcher.settingsInfo();
      if (token === viewToken) launcherSettings = options;
    }, tr("Não foi possível abrir as configurações."));
    if (token !== viewToken) return;
    if (!request.available) settingsResult.textContent = unavailable;
  } else if (!request.available) {
    detail.textContent = unavailable;
  }
  if (request.available) openUninstallDialog(request.system, request.hasGame);
}

let pendingPlayWindow: 'no_game' | 'mods_build' | null = null;
let playAfterUpdate = false;
function playableNow(state: Result | null): boolean {
  return state?.status === 'ready' && !state.job_marker_present && state.game_running !== true && !state.recovery;
}
function takePlayWindow(state: Result | null): boolean {
  const reason = pendingPlayWindow;
  pendingPlayWindow = null;
  if (!reason) return false;
  if (reason === 'mods_build' && state?.update_job) {
    playAfterUpdate = true;
    window.launcher.playWindowAction(reason, 'after_update');
    return false;
  }
  const play = reason === 'mods_build' && playableNow(state);
  window.launcher.playWindowAction(reason, play ? 'build_then_play' : 'home');
  return play;
}
function takePlayAfterUpdate(outcome: string, state: Result | null): boolean {
  if (!playAfterUpdate && pendingPlayWindow !== 'mods_build') return false;
  playAfterUpdate = false;
  pendingPlayWindow = null;
  const play = outcome === 'complete' && playableNow(state);
  window.launcher.playWindowAction('mods_build', play ? 'build_then_play' : 'home');
  return play;
}

let readySent = false;
function signalReady() {
  if (readySent) return;
  readySent = true;
  window.launcher.rendererReady();
}

async function loadSelection(action: () => Promise<Result | null>, keepUpdate = false) {
  let requestedUninstall: UninstallRequest | null = null;
  let playNow = false;
  selecting = true;
  installation = null;
  playFailed = false;
  hideJobCard();
  closeViews();
  modsList.replaceChildren();
  resetReportScreen();
  resetAppearance();
  checkingUpdates = false;
  if (!keepUpdate) {
    clearUpdateResult();
    lastGameMessage = '';
    announcedNotices.clear();
  }
  announcedScreen = '';
  recoveryAction = null;
  settingError.textContent = firstRunSettingsError.textContent = '';
  proposedFolder = proposedDump = null;
  gameFolderProposal.textContent = gameFolderSpace.textContent = '';
  gameDumpProposal.textContent = '';
  firstRun.hidden = true;
  updateControls();
  try {
    installation = await action();
    await loadLanguage();
    updateControls();
    showResult(installation);
    signalReady();
    if (installation) requestedUninstall = await window.launcher.uninstallRequest();
    playNow = !requestedUninstall && takePlayWindow(installation);
    if (!keepUpdate) {
      applyUpdateInfo(installation?.update_info);
      if (!requestedUninstall && !playNow && !playAfterUpdate) checkAutomatically('home');
    } else updateControls();
    if (installation) await loadAppearance();
    if (installation?.status === 'ready' && !installation.job_marker_present && !requestedUninstall && !playNow && !playAfterUpdate) await loadReportsHome('');
    if (installation?.status === 'not_configured' || installation?.status === 'not_ready') {
      firstRun.hidden = false;
      await showInstallDestination(false);
      await showInstallDump(false);
      if (!proposedDump) void searchForDump(installation);
    }
  }
  catch { statusElement.textContent = tr("Não foi possível verificar"); detail.textContent = tr("Tente novamente."); }
  finally {
    takePlayWindow(null);
    selecting = false;
    updateControls();
  }
  if (requestedUninstall) await openRequestedUninstall(requestedUninstall);
  if (playNow) await startPlay();
}
button.onclick = async () => {
  selecting = true;
  updateControls();
  try {
    const selected = await window.launcher.selectInstallation();
    if (selected) await loadSelection(async () => selected);
  } catch {
    detail.textContent = tr('Não foi possível verificar');
  } finally {
    selecting = false;
    updateControls();
  }
};
void (async () => {
  try {
    const kind = await window.launcher.packageKind();
    if (kind === 'development' || kind === 'private' || kind === 'release') packageKind = kind;
  } catch {}
  await loadLanguage();
  document.documentElement.classList.remove('language-loading');
  try {
    try { pendingPlayWindow = (await window.launcher.playWindow()).reason; } catch {}
    await loadSelection(() => window.launcher.discoverInstallation());
  } finally {
    signalReady();
  }
})();

async function recoverBuild(action: RecoveryAction) {
  const previous = installation;
  askingRecovery = true;
  updateControls();
  try {
    const result = await window.launcher.recoverBuild(action);
    if (installation !== previous) return;
    if (result === 'waiting' || result === 'stopping') {
      recoveryAction = result === 'waiting' ? 'wait' : 'stop';
      detail.textContent = result === 'waiting' ? tr("Aguardando a compilação anterior terminar…") : tr("Parando a compilação anterior…");
    } else if (result === 'unavailable') {
      detail.textContent = tr("Não foi possível executar essa ação. O registro da compilação foi mantido.");
    }
  } catch {
    if (installation === previous) detail.textContent = tr("Não foi possível verificar a compilação anterior.");
  } finally {
    askingRecovery = false;
    updateControls();
  }
}
waitBuild.onclick = () => { void recoverBuild('wait'); };
stopBuild.onclick = () => { void recoverBuild('stop'); };
confirmRecovery.onclick = () => { void recoverBuild('confirm'); };
window.launcher.onRecoveryChanged(state => {
  installation = state;
  if (state?.recovery?.state !== 'alive' && state?.recovery?.state !== 'unverified') recoveryAction = null;
  firstRun.hidden = state?.status !== 'not_ready' && state?.status !== 'not_configured';
  showResult(state);
  if (state?.status === 'ready' && !state.job_marker_present) void loadReportsHome('');
  updateControls();
});

hideWhilePlaying.onchange = async () => {
  const selected = installation;
  if (!selected || hideWhilePlaying.disabled) return;
  const value = hideWhilePlaying.checked;
  savingPreference = true;
  settingError.textContent = '';
  updateControls();
  try {
    selected.hide_while_playing = await window.launcher.setHideWhilePlaying(value);
  } catch {
    settingError.textContent = tr("Não foi possível salvar a opção de ocultar. Tente novamente.");
  } finally {
    savingPreference = false;
    updateControls();
  }
};

async function saveFirstRunPreference(key: keyof FirstRunPreferences, value: string | boolean) {
  const selected = installation;
  const preferences = selected?.first_run_preferences;
  if (!selected || !preferences || firstRunOptions.disabled) return;
  savingPreference = true;
  firstRunSettingsError.textContent = '';
  updateControls();
  try {
    const saved = await window.launcher.setFirstRunPreference(key, value);
    selected.first_run_preferences = { ...preferences, [key]: saved };
  } catch {
    firstRunSettingsError.textContent = tr("Não foi possível salvar a preferência. Tente novamente.");
  } finally {
    savingPreference = false;
    updateControls();
  }
}
firstRunChannel.onchange = () => { void saveFirstRunPreference('channel', firstRunChannel.value); };
firstRunAutoCheck.onchange = () => { void saveFirstRunPreference('auto_check', firstRunAutoCheck.checked); };
firstRunDesktop.onchange = () => { void saveFirstRunPreference('desktop_shortcut', firstRunDesktop.checked); };

async function runSaveAction(action: () => Promise<void>, error: string) {
  savesBusy = true;
  saveResult.textContent = '';
  updateControls();
  try { await action(); } catch { saveResult.textContent = error; }
  finally { savesBusy = false; updateControls(); }
}

savesButton.onclick = event => toggleView('saves', event, token =>
  runSaveAction(async () => {
    const options = await window.launcher.savesInfo();
    if (token === viewToken) saveOptions = options;
  }, tr("Não foi possível abrir os saves.")));
chooseSaveExport.onclick = () => {
  const options = saveOptions;
  if (!options) return;
  void runSaveAction(async () => {
    const destination = await window.launcher.chooseSaveExport();
    if (destination) options.destination = destination;
  }, tr("Não foi possível salvar a pasta de exportação."));
};
includeSaveReport.onchange = () => {
  const options = saveOptions;
  if (!options) return;
  const checked = includeSaveReport.checked;
  void runSaveAction(async () => { options.with_log = await window.launcher.setSaveReport(checked); },
    tr("Não foi possível salvar a opção de diagnóstico."));
};
exportSaveButton.onclick = () => {
  void runSaveAction(async () => {
    const result = await window.launcher.exportSave();
    if (result.status === 'no_save') {
      saveResult.textContent = tr("O jogo ainda não tem um save. Jogue até salvar e tente novamente.");
    } else if (result.status === 'ok') {
      saveResult.textContent = result.files
        ? tr("Save exportado em {value1} ({value2} arquivo(s)).", { value1: result.name, value2: result.files })
        : tr("O jogo ainda não tem save. O diagnóstico foi exportado em {value1}.", { value1: result.name });
    } else {
      saveResult.textContent = tr("Não foi possível exportar o save. Confira o log do launcher.");
    }
  }, tr("Não foi possível exportar o save."));
};

function importSave(source: 'archive' | 'folder') {
  void runSaveAction(async () => {
    const result = await window.launcher.importSave(source);
    if (!result) return;
    if (result.status === 'ok') {
      const imported = result.slot ? tr("no slot {value1}", { value1: result.slot.slice(-2) }) : tr("({value1} arquivo(s))", { value1: result.files });
      const backup = result.backup ? tr(" O save anterior está em {value1}, na pasta dos saves.", { value1: result.backup }) : '';
      saveResult.textContent = tr("Save importado {value1}.{value2}", { value1: imported, value2: backup });
      const refreshed = await window.launcher.savesInfo();
      if (saveOptions) saveOptions = refreshed;
    } else if (result.status === 'game_running') {
      saveResult.textContent = tr("Feche o jogo antes de importar um save.");
    } else if (result.detail) {
      saveResult.textContent = tr("Não foi possível importar o save. {value1}", { value1: result.detail });
    } else {
      saveResult.textContent = tr("Não foi possível importar o save. Confira o log do launcher.");
    }
  }, tr("Não foi possível importar o save."));
}
importSaveButton.onclick = () => importSave('archive');
importSaveFolder.onclick = () => importSave('folder');
openSavesDir.onclick = () => {
  void runSaveAction(async () => {
    await window.launcher.openSavesDir();
    saveResult.textContent = tr("Pasta dos saves aberta.");
  }, tr("Não foi possível abrir a pasta dos saves."));
};

function renderMods(page: ModPage) {
  if (page.gamebanana !== undefined) gamebananaSupported = page.gamebanana;
  modPage = { page: page.page, pages: page.pages, count: page.count, items: page.items };
  modsEmpty.hidden = page.count !== 0;
  modsPagination.hidden = page.pages < 2;
  modsPageNumber.textContent = tr("Página {value1} de {value2}", { value1: page.page + 1, value2: page.pages });
  modsList.start = page.page * 6 + 1;
  modsList.replaceChildren();
  page.items.forEach((mod, index) => {
    const row = document.createElement('li');
    const label = document.createElement('label');
    if (mod.usable) {
      const toggle = document.createElement('input');
      toggle.type = 'checkbox';
      toggle.checked = mod.enabled;
      toggle.setAttribute('aria-label', mod.name);
      toggle.onchange = () => {
        const checked = toggle.checked;
        toggle.checked = mod.enabled;
        void runModAction(() => window.launcher.modEnabled(mod.name, checked));
      };
      label.append(toggle, ' ');
    }
    label.append(mod.name);
    row.append(label);
    for (const direction of [-1, 1] as const) {
      const move = document.createElement('button');
      move.textContent = direction === -1 ? tr("Subir") : tr("Descer");
      move.setAttribute('aria-label', `${move.textContent} ${mod.name}`);
      const position = page.page * 6 + index;
      if (position + direction < 0 || position + direction >= page.count) move.setAttribute('data-at-boundary', '');
      move.onclick = () => { void runModAction(() => window.launcher.modMove(mod.name, direction)); };
      row.append(' ', move);
    }
    const remove = document.createElement('button');
    remove.hidden = !gamebananaSupported;
    remove.textContent = tr("Remover");
    remove.className = 'mod-remove';
    remove.setAttribute('aria-label', tr("Remover {value1}", { value1: mod.name }));
    remove.onclick = () => openModRemove(mod.name);
    row.append(' ', remove);
    const details = [
      tr("{value1} arquivo(s), {value2} patch(es){value3}.", { value1: mod.files, value2: mod.patches, value3: mod.cheats ? tr(", códigos de trapaça") : '' }),
      mod.other_version ? tr("{value1} patch(es) de outra versão.", { value1: mod.other_version }) : '',
      mod.waiting ? tr("Jogar recompila o jogo com este mod.") : '',
      mod.problem,
      mod.update?.why === 'gone' ? tr("O GameBanana não oferece mais este mod: ele fica como está.") : '',
      mod.update?.why === 'no_files' ? tr("Este mod não tem arquivo no GameBanana agora: ele fica como está.") : '',
      ...mod.overlaps.map(conflict =>
        tr("{value1} arquivo(s) em conflito com {value2}. {value3} vence.", { value1: conflict.files, value2: conflict.name, value3: conflict.wins ? mod.name : conflict.name })),
    ];
    const info = document.createElement('p');
    info.textContent = details.filter(Boolean).join(' ');
    if (mod.update?.files.length) row.append(updateBlock(mod.name, mod.update));
    row.append(info);
    modsList.append(row);
  });
}

function updateFileText(file: ModUpdateFile) {
  return tr("{value1}, {value2} MB", { value1: file.label, value2: (file.size / 1e6).toFixed(1) }) +
    (file.version ? tr(", versão {value1}", { value1: file.version }) : '');
}

function updateBlock(name: string, update: ModUpdate) {
  const block = document.createElement('div');
  block.className = 'mod-update';
  const badge = document.createElement('span');
  badge.className = 'mod-update-badge';
  const glyph = document.createElement('span');
  glyph.setAttribute('aria-hidden', 'true');
  glyph.textContent = '⬆ ';
  badge.append(glyph, tr("Atualização disponível"));
  const note = document.createElement('span');
  note.className = 'mod-update-note';
  note.textContent = [
    update.why === 'changed' ? tr("O mesmo arquivo foi substituído no GameBanana.") : '',
    update.why === 'choose' ? tr("O mod tem vários arquivos agora: escolha o da variante deste mod.") : updateFileText(update.files[0]) + '.',
    tr("Atualizar mantém o nome, a posição na ordem e se está ligado; arquivos que você alterou na pasta do mod são substituídos."),
  ].filter(Boolean).join(' ');
  const choice = document.createElement('select');
  choice.hidden = update.files.length < 2;
  choice.setAttribute('aria-label', tr("Arquivo para atualizar {value1}", { value1: name }));
  choice.append(...update.files.map((file, index) => {
    const option = document.createElement('option');
    option.value = String(index);
    option.textContent = updateFileText(file);
    return option;
  }));
  const run = document.createElement('button');
  run.className = 'mod-update-run primary';
  run.textContent = tr("Atualizar");
  run.setAttribute('aria-label', tr("Atualizar {value1}", { value1: name }));
  run.dataset.mod = name;
  run.onclick = () => { void startModUpdate(name, update, update.files[Number(choice.value) || 0], false); };
  block.append(badge, choice, run, note);
  return block;
}

function modControl(selector: string, name: string) {
  return Array.from(modsList.querySelectorAll<HTMLElement>(selector))
    .find(control => control.getAttribute('aria-label') === name || control.dataset.mod === name) ?? null;
}

const updateRefusals: Record<string, string> = {
  not_offered: 'Essa atualização não está mais disponível para este mod.',
  gone: 'O GameBanana não oferece mais este mod.',
  game_running: 'Feche o jogo antes de atualizar um mod.',
};

async function startModUpdate(name: string, update: ModUpdate, file: ModUpdateFile, confirmed: boolean) {
  const token = viewToken;
  playing = true;
  modsResult.textContent = '';
  updateControls();
  statusElement.textContent = tr("Atualizando o mod do GameBanana…");
  detail.textContent = tr("Preparando o download.");
  let result: GbInstall = { status: 'refused', reason: 'unavailable' };
  try { result = await window.launcher.modUpdate(name, file.id, confirmed); } catch {}
  if (result.status === 'started') return;
  playing = false;
  if (installation?.status === 'ready') showResult(installation);
  updateControls();
  if (token !== viewToken || !modPage) return;
  if (result.status === 'needs_confirmation') {
    showUpdateWarning(name, update, file, result.reasons);
    return;
  }
  modsResult.textContent = result.reason === 'unread' && result.detail
    ? tr("Não foi possível consultar o GameBanana: {value1}", { value1: result.detail })
    : result.detail || tr(updateRefusals[result.reason] || "Não foi possível iniciar a atualização do mod. Confira o log do launcher.");
}

let modUpdatesRefreshTries = 0;

async function refreshModUpdates() {
  if (currentView() !== 'mods') return;
  if (modsBusy || !modPage) {
    if (++modUpdatesRefreshTries < 40) setTimeout(() => { void refreshModUpdates(); }, 250);
    return;
  }
  const token = viewToken;
  const page = modPage.page;
  try {
    const listed = await window.launcher.modsList(page);
    if (token !== viewToken || modsBusy || modPage?.page !== page) return;
    const focused = document.activeElement as HTMLElement | null;
    const label = focused && modsList.contains(focused) ? focused.getAttribute('aria-label') : null;
    renderMods(listed);
    updateControls();
    if (label) modControl('input, button, select', label)?.focus({ preventScroll: true });
  } catch {}
}
window.launcher.onModUpdatesChecked(() => { modUpdatesRefreshTries = 0; void refreshModUpdates(); });

async function loadMods(page: number) {
  const token = viewToken;
  modsBusy = true;
  modsResult.textContent = '';
  updateControls();
  try {
    const listed = await window.launcher.modsList(page);
    if (token === viewToken) renderMods(listed);
  }
  catch { modsResult.textContent = tr("Não foi possível listar os mods."); }
  finally { modsBusy = false; updateControls(); }
}

async function runModAction(action: () => Promise<ModAction | null>) {
  const token = viewToken;
  modsBusy = true;
  modsResult.textContent = '';
  updateControls();
  try {
    const result = await action();
    if (!result) return;
    if (result.status === 'ok') {
      const listed = await window.launcher.modsList(result.page ?? modPage?.page ?? 0);
      if (token === viewToken) renderMods(listed);
      if (result.name) modsResult.textContent = tr("Mod adicionado: {value1}.{value2}", { value1: result.name, value2: result.problem ? ' ' + result.problem : '' });
    } else if (result.status === 'game_running') {
      modsResult.textContent = tr("Feche o jogo antes de alterar a ordem ou ativar um mod.");
    } else {
      modsResult.textContent = result.detail || tr("Não foi possível alterar os mods. Confira o log do launcher.");
    }
  } catch { modsResult.textContent = tr("Não foi possível atualizar os mods. Confira o log do launcher."); }
  finally { modsBusy = false; updateControls(); }
}

function openModRemove(name: string) {
  removingMod = name;
  modRemoveHeading.textContent = tr("Remover {value1}?", { value1: name });
  modRemoveCancel.disabled = modRemoveConfirm.disabled = false;
  modRemoveDialog.showModal();
}

function closeModRemove() {
  if (modRemoveCancel.disabled) return;
  removingMod = null;
  modRemoveDialog.close();
  focusFirstInView(modsControl);
}
modRemoveCancel.onclick = closeModRemove;
modRemoveDialog.oncancel = event => {
  event.preventDefault();
  closeModRemove();
};
modRemoveConfirm.onclick = async () => {
  const name = removingMod;
  if (!name) return;
  const token = viewToken;
  modRemoveCancel.disabled = modRemoveConfirm.disabled = true;
  modsBusy = true;
  updateControls();
  let message = tr("Não foi possível remover {value1}. Confira o log do launcher.", { value1: name });
  try {
    const result = await window.launcher.modRemove(name, modPage?.page ?? 0);
    if (result.status === 'removed') {
      const listed = result.page ?? await window.launcher.modsList(0);
      if (token === viewToken) renderMods(listed);
      message = tr("Removido: {value1}.", { value1: name }) +
        (result.kept.length ? ' ' + tr("O arquivo {value1} continua na pasta dos mods.", { value1: result.kept.join(', ') }) : '');
    } else if (result.status === 'game_running') {
      message = tr("Feche o jogo antes de remover um mod.");
    } else if (result.detail) {
      message = tr("Não foi possível remover {value1}. {value2}", { value1: name, value2: result.detail });
    }
  } catch {}
  modRemoveCancel.disabled = modRemoveConfirm.disabled = false;
  removingMod = null;
  modRemoveDialog.close();
  modsBusy = false;
  if (token === viewToken) modsResult.textContent = message;
  updateControls();
  focusFirstInView(modsControl);
};

modsButton.onclick = event => toggleView('mods', event, () => loadMods(0));
previousModPage.onclick = () => { if (modPage) void loadMods(modPage.page - 1); };
nextModPage.onclick = () => { if (modPage) void loadMods(modPage.page + 1); };
openModsDir.onclick = () => { void runModAction(() => window.launcher.openModsDir()); };
addModFolder.onclick = () => { void runModAction(() => window.launcher.modAdd('folder')); };
addModArchive.onclick = () => { void runModAction(() => window.launcher.modAdd('archive')); };

function gbDate(seconds: number | null) {
  return seconds === null ? '' : new Date(seconds * 1000).toISOString().slice(0, 10);
}

function gbCurrent() {
  return gb?.page.files[gb.fileIndex] ?? null;
}

function gbLayout() {
  const file = gbCurrent();
  return file && gb ? gb.layouts.get(file.id) ?? null : null;
}

function gbCodeRoots() {
  return (gbLayout()?.roots ?? []).filter(root => gb?.chosen.has(root.path) && root.has_code);
}

function gbCheckText(file: { checked: [string | null, string | null] }) {
  return tr("A verificação do próprio GameBanana para este arquivo não passou ({value1}, {value2}).",
    { value1: file.checked[0] ?? tr("não feita"), value2: file.checked[1] ?? tr("não feita") });
}

function gbReady() {
  const file = gbCurrent();
  const layout = gbLayout();
  return Boolean(gb && file && layout && layout.roots.length && gb.chosen.size && !gb.page.gone);
}

function updateGbControls(modsDisabled: boolean) {
  const idle = !modsDisabled && !playing;
  gbBack.disabled = modsDisabled || playing;
  gbRef.disabled = gbSearch.disabled = modsDisabled || playing;
  gbFile.disabled = !idle;
  for (const box of gbVariantList.querySelectorAll<HTMLInputElement>('input')) box.disabled = !idle;
  gbInstall.disabled = !idle || installation?.game_running === true || !gbReady();
}

function renderGb() {
  gbResult.hidden = !gb;
  if (!gb) return;
  const { page } = gb;
  const file = gbCurrent();
  const layout = gbLayout();
  gbName.textContent = page.name;
  const by = page.author ? tr("Por {value1}", { value1: page.author }) : tr("Por um autor sem nome");
  gbAuthor.textContent = by + (page.version ? tr(", versão {value1}", { value1: page.version }) : '') +
    (page.updated ? tr(", atualizado em {value1}", { value1: gbDate(page.updated) }) : '') + '. ' + page.url;
  const notes = [page.gone ? tr("O GameBanana não oferece mais este mod.") : '',
    page.rated ? tr("O GameBanana marca este mod como conteúdo adulto.") : '',
    !page.files.length ? (page.elsewhere ? tr("Ele não tem arquivo no GameBanana: os arquivos estão em outro site, indicado na página dele.") : tr("Ele não tem arquivo no GameBanana."))
      : page.elsewhere ? tr("Alguns arquivos estão em outro site, indicado na página do mod: esses o launcher não consegue adicionar.") : ''];
  gbNotes.textContent = notes.filter(Boolean).join(' ');
  gbFileRow.hidden = page.files.length < 2;
  gbFile.replaceChildren(...page.files.map((entry, index) => {
    const option = document.createElement('option');
    option.value = String(index);
    option.textContent = (entry.description || entry.version || entry.name).slice(0, 60);
    return option;
  }));
  gbFile.value = String(gb.fileIndex);
  const lines: string[] = [];
  if (file) {
    lines.push(tr("{value1}, {value2} MB", { value1: file.name, value2: (file.size / 1e6).toFixed(1) }) +
      (file.version ? tr(", versão {value1}", { value1: file.version }) : '') +
      (file.added ? tr(", adicionado em {value1}", { value1: gbDate(file.added) }) : '') + '.');
    if (!file.checked_ok) lines.push(gbCheckText(file));
    if (!layout) lines.push(tr("O que ele contém ainda está sendo lido."));
    else if (!layout.roots.length) lines.push(tr("Ele não contém nada que o jogo leia (um programa de outra plataforma, um instalador, um save ou código-fonte): não dá para adicioná-lo."));
    else if (layout.roots.length === 1) lines.push(tr("Ele contém {value1}.", { value1: layout.roots[0].what }));
    else lines.push(tr("Ele contém {value1} variantes: escolha abaixo as que quer adicionar. Cada uma vira um mod próprio, que você liga e ordena como qualquer outro.", { value1: layout.roots.length }));
    if (layout?.programs) lines.push(tr("{value1} arquivo(s) de programa ficam de fora: o jogo não executa nenhum.", { value1: layout.programs }));
  }
  gbFileInfo.textContent = lines.join(' ');
  const roots = layout?.roots ?? [];
  gbVariants.hidden = roots.length < 2;
  gbVariantList.replaceChildren(...(roots.length < 2 ? [] : roots.map(root => {
    const label = document.createElement('label');
    const box = document.createElement('input');
    box.type = 'checkbox';
    box.checked = gb!.chosen.has(root.path);
    box.onchange = () => {
      if (box.checked) gb?.chosen.add(root.path);
      else gb?.chosen.delete(root.path);
      updateControls();
    };
    const detail = document.createElement('span');
    detail.className = 'small';
    detail.textContent = root.what + (root.has_code ? ' — ' + tr("contém código") : '');
    label.append(box, ' ', root.name || page.name, ' ', detail);
    return label;
  })));
  updateControls();
}

function gbDefaultChoice() {
  const layout = gbLayout();
  if (gb) gb.chosen = new Set(layout?.roots.length ? [layout.roots[0].path] : []);
}

function openGb() {
  gbOpen = true;
  gbMessage.textContent = '';
  modsResult.textContent = '';
  updateControls();
  gbRef.focus({ preventScroll: true });
}

function closeGb() {
  if (gbBack.disabled) return;
  gbOpen = false;
  gbMessage.textContent = '';
  updateControls();
  focusLauncherControl(addModGamebanana);
}

async function gbAsk(work: () => Promise<void>, progress: string) {
  const token = viewToken;
  modsBusy = true;
  gbMessage.textContent = progress;
  updateControls();
  try { await work(); }
  catch { if (token === viewToken) gbMessage.textContent = tr("Não foi possível falar com o GameBanana. Confira o log do launcher."); }
  finally {
    modsBusy = false;
    updateControls();
    if (token === viewToken && gbOpen && document.activeElement === document.body && !gbSearch.disabled) gbSearch.focus({ preventScroll: true });
  }
}

function gbLookup() {
  const text = gbRef.value.trim();
  if (!text) {
    gbMessage.textContent = tr("Cole o link ou o número do mod.");
    return;
  }
  const token = viewToken;
  void gbAsk(async () => {
    const result = await window.launcher.gbLookup(text);
    if (token !== viewToken) return;
    if (result.status === 'error') {
      gb = null;
      gbMessage.textContent = tr("Não foi possível consultar o GameBanana: {value1}", { value1: result.message });
      renderGb();
      return;
    }
    const layouts = new Map<number, GbLayout>();
    if (result.layout) layouts.set(result.layout.file_id, result.layout);
    gb = { page: result.page, fileIndex: result.file_index, layouts, chosen: new Set() };
    gbDefaultChoice();
    gbMessage.textContent = '';
    renderGb();
  }, tr("Consultando o GameBanana…"));
}

function gbSwitchFile(index: number) {
  const current = gb;
  const file = current?.page.files[index];
  if (!current || !file) return;
  current.fileIndex = index;
  if (current.layouts.has(file.id)) {
    gbDefaultChoice();
    renderGb();
    return;
  }
  const token = viewToken;
  renderGb();
  void gbAsk(async () => {
    const result = await window.launcher.gbFile(current.page.id, file.id);
    if (token !== viewToken || gb !== current) return;
    if (result.status === 'error') {
      gbMessage.textContent = tr("Não foi possível ler o arquivo: {value1}", { value1: result.message });
      return;
    }
    current.layouts.set(file.id, result.layout);
    gbMessage.textContent = '';
    if (current.page.files[current.fileIndex] === file) gbDefaultChoice();
    renderGb();
  }, tr("Lendo o que o arquivo contém…"));
}

const gbRefusals: Record<string, string> = {
  not_looked_up: 'Busque o mod de novo antes de instalar.',
  gone: 'O GameBanana não oferece mais este mod.',
  not_read: 'O que o arquivo contém ainda não foi lido.',
  nothing_to_add: 'Esse arquivo não contém nada que o jogo leia.',
  no_choice: 'Escolha pelo menos uma variante.',
  game_running: 'Feche o jogo antes de instalar um mod.',
};

async function gbStartInstall(confirmed: boolean) {
  const current = gb;
  const file = gbCurrent();
  if (!current || !file) return;
  playing = true;
  gbMessage.textContent = '';
  updateControls();
  statusElement.textContent = tr("Instalando o mod do GameBanana…");
  detail.textContent = tr("Preparando o download.");
  let result: GbInstall = { status: 'refused', reason: 'unavailable' };
  try { result = await window.launcher.gbInstall(current.page.id, file.id, [...current.chosen], confirmed); } catch {}
  if (result.status === 'started') return;
  playing = false;
  if (installation?.status === 'ready') showResult(installation);
  updateControls();
  if (result.status === 'needs_confirmation') {
    showGbWarning(result.reasons);
    return;
  }
  gbMessage.textContent = result.detail || tr(gbRefusals[result.reason] || "Não foi possível iniciar a instalação do mod. Confira o log do launcher.");
}

let gbWarningAccepted = () => {};
let gbWarningReturn = (): HTMLElement => gbSearch;

function openGbWarning(title: string, confirm: string, lines: string[], accepted: () => void, back: () => HTMLElement) {
  gbWarningTitle.textContent = title;
  gbWarningConfirm.textContent = confirm;
  gbWarningText.replaceChildren(...lines.map(line => {
    const paragraph = document.createElement('p');
    paragraph.textContent = line;
    return paragraph;
  }));
  gbWarningAccepted = accepted;
  gbWarningReturn = back;
  gbWarningDialog.showModal();
}

function showUpdateWarning(name: string, update: ModUpdate, file: ModUpdateFile, reasons: ('code' | 'unchecked')[]) {
  const lines = [tr("Atualizar {value1} com: {value2}.", { value1: name, value2: updateFileText(file) })];
  if (reasons.includes('code')) {
    lines.push(tr("O arquivo novo muda o código do jogo: ele roda dentro do jogo, com o mesmo acesso ao seu PC que o jogo tem. Atualize só se você confia no autor. O jogo é compilado de novo com ele no próximo Jogar, o que leva alguns minutos."));
  }
  if (reasons.includes('unchecked')) lines.push(gbCheckText(file));
  lines.push((update.author ? tr("Por {value1}", { value1: update.author }) : tr("Por um autor sem nome")) + ': ' + update.url);
  openGbWarning(tr("Antes de atualizar"), tr("Atualizar mesmo assim"), lines,
    () => { void startModUpdate(name, update, file, true); },
    () => modControl('.mod-update-run', name) ?? modsButton);
}

function showGbWarning(reasons: ('code' | 'unchecked')[]) {
  const current = gb;
  const file = gbCurrent();
  if (!current || !file) return;
  const lines: string[] = [];
  if (reasons.includes('code')) {
    lines.push(tr("Este mod muda o código do jogo: ele roda dentro do jogo, com o mesmo acesso ao seu PC que o jogo tem. Adicione só de um autor em quem você confia. Ele será instalado ligado, e o jogo é compilado de novo com ele no próximo Jogar, o que leva alguns minutos."));
    const roots = gbCodeRoots();
    if (roots.length) lines.push(tr("Ele traz: {value1}.", { value1: roots.map(root => `${root.name || current.page.name}: ${root.what}`).join('; ') }));
  }
  if (reasons.includes('unchecked')) lines.push(gbCheckText(file));
  lines.push((current.page.author ? tr("Por {value1}", { value1: current.page.author }) : tr("Por um autor sem nome")) + ': ' + current.page.url);
  openGbWarning(tr("Antes de instalar"), tr("Instalar mesmo assim"), lines,
    () => { void gbStartInstall(true); },
    () => gbInstall.disabled ? gbSearch : gbInstall);
}

function closeGbWarning() {
  gbWarningDialog.close();
  focusLauncherControl(gbWarningReturn());
}
gbWarningCancel.onclick = closeGbWarning;
gbWarningDialog.oncancel = event => {
  event.preventDefault();
  closeGbWarning();
};
gbWarningConfirm.onclick = () => {
  gbWarningDialog.close();
  gbWarningAccepted();
};

addModGamebanana.onclick = openGb;
gbBack.onclick = closeGb;
gbSearch.onclick = gbLookup;
gbRef.onkeydown = event => {
  if (event.key === 'Enter') {
    event.preventDefault();
    gbLookup();
  }
};
gbFile.onchange = () => gbSwitchFile(Number(gbFile.value));
gbInstall.onclick = () => {
  const file = gbCurrent();
  if (!gb || !file || !gbReady()) return;
  const reasons: ('code' | 'unchecked')[] = [];
  if (gbCodeRoots().length) reasons.push('code');
  if (!file.checked_ok) reasons.push('unchecked');
  if (reasons.length) showGbWarning(reasons);
  else void gbStartInstall(false);
};

window.launcher.onModInstallEnded(async result => {
  playing = false;
  cancelJob.hidden = true;
  installation = result.state ?? installation;
  const token = viewToken;
  const names = result.targets.join(', ');
  const updated = result.task === 'mod_update';
  let message: string;
  let status: string;
  if (updated && result.outcome === 'complete') {
    status = tr("Mod atualizado");
    message = tr("Mod atualizado: {value1}.", { value1: names }) +
      (result.code ? ' ' + tr("O arquivo novo contém código: o jogo é compilado de novo no próximo Jogar.") : '');
  } else if (updated && result.outcome === 'cancelled') {
    status = tr("Atualização do mod cancelada");
    message = tr("A atualização do mod foi cancelada. O mod ficou como estava.");
  } else if (updated) {
    status = tr("Não foi possível atualizar o mod");
    message = result.detail || tr("Não foi possível atualizar o mod. Confira o log do launcher.");
  } else if (result.outcome === 'complete') {
    status = tr("Mod instalado");
    message = tr("Mod adicionado: {value1}.", { value1: names }) +
      (result.code ? ' ' + tr("Ele contém código e está ligado: o jogo é compilado de novo no próximo Jogar.") : '');
  } else if (result.outcome === 'cancelled') {
    status = tr("Instalação do mod cancelada");
    message = tr("A instalação do mod foi cancelada. Nada foi adicionado.");
  } else {
    status = tr("Não foi possível instalar o mod");
    message = result.detail || tr("Não foi possível instalar o mod. Confira o log do launcher.");
  }
  if (installation?.status === 'ready') showResult(installation);
  statusElement.textContent = status;
  if (installation?.status !== 'ready' || !installation.rebuild_required) detail.textContent = message;
  updateControls();
  if (token !== viewToken || !modPage) return;
  const inList = updated || result.outcome === 'complete';
  if (!updated && result.outcome === 'complete') gbOpen = false;
  if (!updated) gbMessage.textContent = result.outcome === 'complete' ? '' : message;
  modsBusy = true;
  updateControls();
  try { renderMods(await window.launcher.modsList(modPage.page)); } catch {}
  modsBusy = false;
  if (token === viewToken) modsResult.textContent = inList ? message : '';
  updateControls();
  if (updated) {
    const row = modControl('.mod-update-run', names) ?? modControl('input, .mod-remove', names) ??
      modControl('.mod-remove', tr("Remover {value1}", { value1: names }));
    focusLauncherControl(row ?? addModGamebanana);
  } else if (result.outcome === 'complete') focusLauncherControl(addModGamebanana);
});

async function runSteamAction(action: () => Promise<void>, progress: string) {
  steamBusy = true;
  steamResult.textContent = progress;
  updateControls();
  try { await action(); }
  catch { steamResult.textContent = tr("Não foi possível concluir. Confira o log do launcher."); }
  finally { steamBusy = false; updateControls(); }
}
steamButton.onclick = event => toggleView('steam', event, token =>
  runSteamAction(async () => {
    const view = await window.launcher.steamInfo();
    if (token !== viewToken) return;
    steamView = view;
    steamResult.textContent = '';
  }, tr("Verificando a Steam…")));
steamAdd.onclick = () => {
  void runSteamAction(async () => {
    const result = await window.launcher.steamAdd();
    if (steamView) steamView = result.view;
    steamResult.textContent = result.status === 'ok'
      ? tr("Atalho salvo na Steam.") : result.detail || tr(steamLabels[result.status] || steamLabels.unavailable);
  }, tr("Salvando o atalho na Steam…"));
};

async function runSettingsAction(action: () => Promise<void>, failure: string) {
  settingsBusy = true;
  settingsResult.textContent = '';
  updateControls();
  try { await action(); } catch { settingsResult.textContent = failure; }
  finally { settingsBusy = false; updateControls(); }
}

settingsButton.onclick = event => toggleView('settings', event, token =>
  runSettingsAction(async () => {
    const options = await window.launcher.settingsInfo();
    if (token === viewToken) launcherSettings = options;
  }, tr("Não foi possível abrir as configurações.")));

homeButton.onclick = event => {
  const open = currentView();
  if (open === 'home') return;
  const keyboard = event.detail === 0;
  const item = railItems[open];
  if (item.disabled) {
    closeViews();
    updateControls();
    announceView('home', event);
  } else {
    returningFromLauncherPanel = true;
    try { clickFrom(item, inputSource(event)); } finally { returningFromLauncherPanel = false; }
  }
  if (keyboard) focusFirstInView(viewHome);
};

function updateUninstallChoice() {
  uninstallGameChoice.textContent = uninstallRemoveGame.checked
    ? tr('A pasta do jogo será removida, incluindo saves e mods.')
    : tr('A pasta do jogo, os saves e os mods serão preservados.');
}

function openUninstallDialog(system: string | undefined, hasGame: boolean) {
  if (activeDialog()) return;
  uninstallRemoveGame.checked = false;
  uninstallRemoveGame.disabled = uninstallCancel.disabled = uninstallConfirm.disabled = false;
  uninstallRemoveOption.hidden = uninstallGameChoice.hidden = !hasGame;
  uninstallLinuxNote.hidden = system !== 'linux';
  uninstallResult.textContent = '';
  updateUninstallChoice();
  uninstallDialog.showModal();
  announceScreen();
}
uninstallOpen.onclick = () => { openUninstallDialog(launcherSettings?.system, Boolean(launcherSettings?.game_dir)); };
uninstallDialog.onclose = announceScreen;
uninstallRemoveGame.onchange = updateUninstallChoice;
function cancelUninstall() {
  if (uninstallCancel.disabled) return;
  uninstallDialog.close();
  window.launcher.uninstallCancelled();
}
uninstallCancel.onclick = cancelUninstall;
uninstallDialog.oncancel = event => {
  event.preventDefault();
  cancelUninstall();
};
uninstallConfirm.onclick = async () => {
  uninstallRemoveGame.disabled = uninstallCancel.disabled = uninstallConfirm.disabled = true;
  uninstallResult.textContent = tr('Preparando a desinstalação…');
  let status = 'failed';
  try { status = await window.launcher.uninstall(uninstallRemoveGame.checked); } catch {}
  if (status === 'scheduled') return;
  uninstallResult.textContent = status === 'busy' ? tr('Feche o jogo ou aguarde a tarefa atual terminar.')
    : status === 'unsafe_game' ? tr('A pasta selecionada não pode ser removida com segurança. Desinstale mantendo o jogo.')
    : tr('Não foi possível desinstalar o NX2Saria.');
  uninstallRemoveGame.disabled = uninstallCancel.disabled = uninstallConfirm.disabled = false;
};

function changeInstalledSetting(key: InstalledKey, value: boolean | string) {
  const options = launcherSettings;
  if (!options) return;
  void runSettingsAction(async () => {
    const saved = await window.launcher.settingsPreference(key, value);
    if (key === 'channel') {
      if (saved !== 'stable' && saved !== 'preview') throw new Error('Canal inválido');
      options.channel = saved;
      clearUpdateResult();
    } else {
      if (typeof saved !== 'boolean') throw new Error('Preferência inválida');
      options[key] = saved;
    }
  }, tr("Não foi possível salvar a configuração."));
}
languageSelect.onchange = () => {
  const selected = installation;
  const requested = languageSelect.value;
  void runSettingsAction(async () => {
    const applied = await window.launcher.languagePreference(requested);
    if (!applied || selected !== installation) throw new Error('Language unavailable');
    applyLanguage(applied);
    await loadSelection(() => Promise.resolve(selected), true);
  }, tr('Não foi possível salvar o idioma.'));
};
const udmabufResults: Record<string, string> = {
  applied: 'O udmabuf está acessível com limite de 1024 MB. Abra o jogo novamente para usá-lo.',
  removed: 'A correção do udmabuf foi removida.',
  cancelled: 'Nenhuma mudança no sistema.',
  module_absent: 'A correção rodou, mas o módulo udmabuf não está disponível.',
  no_access: 'O acesso ao dispositivo ainda está bloqueado. Saia da sessão e entre novamente.',
  low_limit: 'O limite do udmabuf ainda está abaixo de 1024 MB. Confira o log do launcher.',
  busy: 'Feche o jogo ou aguarde a tarefa atual terminar.',
};
settingsUdmabuf.onclick = () => {
  const options = launcherSettings;
  const action = options?.udmabuf_action;
  if (!options || !action) return;
  const failure = tr('Não foi possível alterar o udmabuf. Confira o log do launcher.');
  void runSettingsAction(async () => {
    const result = await window.launcher.settingsUdmabuf(action);
    options.udmabuf_action = result.action;
    settingsResult.textContent = udmabufResults[result.status] ? tr(udmabufResults[result.status]) : failure;
  }, failure);
};

settingsDiscord.onchange = () => {
  const options = launcherSettings;
  if (!options) return;
  const value = settingsDiscord.checked;
  void runSettingsAction(async () => { options.discord_status = await window.launcher.settingsDiscord(value); },
    tr('Não foi possível mudar a atividade no Discord. Feche o jogo e tente novamente.'));
};
settingsChannel.onchange = () => changeInstalledSetting('channel', settingsChannel.value);
settingsLauncher.onchange = () => {
  const options = launcherSettings;
  if (!options) return;
  const value = settingsLauncher.value;
  void runSettingsAction(async () => {
    options.launcher_ui = await window.launcher.settingsLauncher(value);
    settingsResult.textContent = tr("A mudança vale a partir da próxima vez que o NX2Saria abrir.");
  }, tr("Não foi possível salvar a configuração."));
};
for (const key of Object.keys(settingsChecks) as (keyof typeof settingsChecks)[]) {
  settingsChecks[key].onchange = () => changeInstalledSetting(key, settingsChecks[key].checked);
}
settingsDump.onclick = () => {
  const options = launcherSettings;
  if (!options) return;
  void runSettingsAction(async () => {
    const result = await window.launcher.settingsDump();
    if (!result) return;
    if (result.status === 'ok' && result.name) {
      options.dump = result.name;
      void loadAppearanceAssets();
      settingsResult.textContent = tr("Dump salvo. Ele será usado na próxima recompilação.");
    } else {
      settingsResult.textContent = result.status === 'invalid_dump'
        ? tr("O arquivo escolhido não é um dump válido de Ocarina of Time.")
        : tr("Não foi possível salvar o dump.");
    }
  }, tr("Não foi possível salvar o dump."));
};
function openSettingsFolder(target: 'game' | 'logs') {
  void runSettingsAction(async () => {
    await window.launcher.settingsOpen(target);
    settingsResult.textContent = target === 'game' ? tr("Pasta do jogo aberta.") : tr("Pasta dos logs aberta.");
  }, tr("Não foi possível abrir a pasta."));
}
settingsOpenGame.onclick = () => openSettingsFolder('game');
settingsOpenLogs.onclick = () => openSettingsFolder('logs');

function showPlayFeedback(result: PlayFeedback) {
  if (result.error === 'rebuild_required') {
    showRequiredRebuild();
    return;
  }
  let kind = 'could_not_start';
  let title = tr("Não foi possível iniciar");
  let description = tr("Confira o estado da instalação e se há outro trabalho em andamento.");
  if (result.outcome === 'game_ended') {
    const failed = Boolean(result.alarm || (typeof result.code === 'number' && result.code !== 0));
    kind = failed ? 'ended_with_error' : 'game_ended';
    title = failed ? tr("O jogo terminou com erro") : tr("Fluxo de jogo encerrado");
    description = result.message || (failed ? tr("Confira os logs do launcher para identificar o problema.")
      : tr("Confira os logs para o resultado. Você pode jogar novamente quando a instalação estiver pronta."));
    lastGameMessage = result.message ?? '';
    updateControls();
  } else if (result.outcome === 'monitor_lost') {
    kind = 'monitor_lost';
    title = tr("Não foi possível acompanhar o jogo");
    description = tr("Confira os logs do launcher para identificar o problema.");
  }
  statusElement.textContent = title;
  detail.textContent = description;
  if (result.messageId !== undefined) {
    window.launcher.playMessageShown(result.messageId, kind, result.outcome === 'game_ended' ? lastGameMessage.length : 0);
  }
}

function showOpeningGame() {
  statusElement.textContent = tr("Abrindo o jogo…");
  detail.textContent = tr("Aguarde a janela do jogo aparecer.");
}

async function startPlay() {
  lastGameMessage = '';
  playing = true;
  updateControls();
  showOpeningGame();
  try {
    const result = await window.launcher.play();
    if (result.started) return;
    if (result.error === 'rebuild_required') {
      installation = result.state ?? installation;
      playing = false;
      showPlayFeedback(result);
      updateControls();
      return;
    }
    showPlayFeedback(result);
  } catch { showPlayFeedback({}); }
  playing = false;
  playFailed = true;
  updateControls();
}
playButton.onclick = () => { void startPlay(); };
window.launcher.onGameWindowReady(() => {
  gameWindowReady = true;
  updateControls();
  statusElement.textContent = tr("Jogo em execução");
  detail.textContent = '';
});
window.launcher.onPlayEnded(result => {
  if (jobCard?.phase === 'running') hideJobCard();
  gameWindowReady = false;
  cancelJob.hidden = true;
  playing = false;
  installation = result.state ?? null;
  firstRun.hidden = true;
  syncStaged(installation?.update_info);
  updateControls();
  showPlayFeedback(result);
  if (result.outcome === 'game_ended' && installation?.status === 'ready') void loadCrashOffer();
  if (modPage && !modsBusy && installation?.status === 'ready' && !installation.job_marker_present) {
    void loadMods(modPage.page);
  }
});

const installMessages: Record<string, string> = {
  choose_source: 'Escolha a pasta do jogo e o dump antes de instalar.',
  invalid_dump: 'O dump escolhido não está mais disponível ou é inválido. Escolha o arquivo novamente.',
  invalid_destination: 'A pasta escolhida está indisponível. Selecione outra pasta.',
  path_too_long: 'Escolha uma pasta com um caminho mais curto.',
  already_installed: 'Já existe um jogo pronto nesta instalação.',
  not_built: 'Instale o jogo antes de recompilar.',
  game_running: 'Feche o jogo antes de instalar.',
  need_space: 'Libere cerca de 34 GB na unidade escolhida ou selecione outra pasta.',
};

const buildLabels = {
  install: { active: 'Instalando o jogo…', done: 'Instalação concluída', cancelled: 'Instalação cancelada',
    refused: 'Não foi possível iniciar a instalação', failed: 'Não foi possível concluir a instalação' },
  rebuild: { active: 'Recompilando o jogo…', done: 'Recompilação concluída', cancelled: 'Recompilação cancelada',
    refused: 'Não foi possível iniciar a recompilação', failed: 'Não foi possível concluir a recompilação' },
  update: { active: 'Concluindo a atualização…', done: 'Atualização concluída', cancelled: 'Atualização cancelada',
    refused: 'Não foi possível concluir a atualização', failed: 'Não foi possível concluir a atualização' },
};

async function startBuild(action: BuildAction) {
  lastGameMessage = '';
  playing = true;
  updateControls();
  const labels = buildLabels[action];
  statusElement.textContent = tr(labels.active);
  detail.textContent = tr("Preparando as ferramentas.");
  let result = 'unavailable';
  try { result = await window.launcher[action](); } catch {}
  if (result === 'building') return;
  playing = false;
  statusElement.textContent = tr(labels.refused);
  detail.textContent = tr(installMessages[result] || "Confira o estado da instalação e tente novamente.");
  updateControls();
}
installButton.onclick = () => { void startBuild('install'); };
rebuildButton.onclick = () => { void startBuild('rebuild'); };
window.launcher.onBuildEnded(({ action, outcome, state }) => {
  if (jobCard?.phase === 'running') hideJobCard();
  playing = false;
  cancelJob.hidden = true;
  installation = state;
  firstRun.hidden = state?.status !== 'not_configured' && state?.status !== 'not_ready';
  const labels = buildLabels[action];
  if (outcome === 'complete' && state?.status === 'ready') {
    showResult(state);
    if (!state.rebuild_required) statusElement.textContent = tr(labels.done);
  } else {
    statusElement.textContent = outcome === 'cancelled' ? tr(labels.cancelled) : tr(labels.failed);
    detail.textContent = action === 'update' ? tr("Use Recompilar o jogo para terminar a atualização.")
      : outcome === 'cancelled' ? tr("Você pode tentar novamente.") : tr("Confira o log do launcher e tente novamente.");
    if (state?.build_version) detail.textContent += ' ' + buildVersionNotice(state);
  }
  const playNow = action === 'update' && takePlayAfterUpdate(outcome, state);
  if (outcome === 'complete' && state?.status === 'ready') {
    if (action === 'install') checkAutomatically('installed');
    void loadAppearanceAssets();
    if (!playNow) void loadReportsHome(action === 'install' ? 'installation' : '');
  }
  updateControls();
  if (playNow) void startPlay();
});

cancelJob.onclick = () => { cancelJob.disabled = true; void window.launcher.cancelJob(); };
let updateJobAnnounced = false;
window.launcher.onJobStatus(result => {
  if (result.task === 'update' && result.status !== 'running') updateJobAnnounced = false;
  applyJobStatus(result);
  cancelJob.hidden = result.status !== 'running';
  cancelJob.disabled = false;
  if (result.status === 'running') {
    const installing = result.task === 'mod_install' || result.task === 'mod_update';
    const updating = result.task === 'mod_update';
    const launcherUpdate = result.task === 'update';
    cancelJob.querySelector('span')!.textContent = updating ? tr("Cancelar atualização do mod")
      : launcherUpdate ? tr("Cancelar atualização")
      : installing ? tr("Cancelar instalação do mod") : tr("Cancelar compilação");
    statusElement.textContent = updating ? tr("Atualizando o mod do GameBanana…")
      : installing ? tr("Instalando o mod do GameBanana…") : launcherUpdate ? tr(buildLabels.update.active)
      : result.task === 'install' || result.task === 'rebuild'
      ? tr(buildLabels[result.task as BuildAction].active) : tr("Preparando os mods para jogar…");
    if (launcherUpdate && !updateJobAnnounced) {
      updateJobAnnounced = true;
      window.launcher.updateCardShown('rebuilding', '');
    }
    detail.textContent = typeof result.fraction === 'number' ? tr("Progresso: {value1}%.", { value1: Math.round(result.fraction * 100) })
      : installing ? tr("Aguarde o download ou cancele.") : tr("Aguarde a compilação ou cancele.");
  } else if (result.status === 'resuming') {
    showOpeningGame();
  }
});
