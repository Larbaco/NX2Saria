type JobStepFrame = { id: string; title: string; state: 'waiting' | 'running' | 'done' | 'failed' | 'skipped'; fraction: number; detail?: string };
type JobFrame = { kind: string; title: string; step: string; fraction: number; steps: JobStepFrame[]; eta: number | null; lines: string[]; error: string };
type JobStatusFrame = { status: string; task?: string; fraction?: number; view?: JobFrame | null };

const jobCardElement = document.querySelector<HTMLElement>('#job-card')!;
const jobTitle = document.querySelector<HTMLElement>('#job-title')!;
const jobOutcome = document.querySelector<HTMLElement>('#job-outcome')!;
const jobHint = document.querySelector<HTMLElement>('#job-hint')!;
const jobError = document.querySelector<HTMLElement>('#job-error')!;
const jobReportResult = document.querySelector<HTMLElement>('#job-report-result')!;
const jobSteps = document.querySelector<HTMLElement>('#job-steps')!;
const jobPercent = document.querySelector<HTMLElement>('#job-percent')!;
const jobProgress = document.querySelector<HTMLElement>('#job-progress')!;
const jobProgressFill = document.querySelector<HTMLElement>('#job-progress-fill')!;
const jobEta = document.querySelector<HTMLElement>('#job-eta')!;
const jobLog = document.querySelector<HTMLElement>('#job-log')!;
const jobLogLabel = document.querySelector<HTMLElement>('#job-log-label')!;
const jobAnnounce = document.querySelector<HTMLElement>('#job-announce')!;
const retryJobButton = document.querySelector<HTMLButtonElement>('#retry-job')!;
const copyJobReportButton = document.querySelector<HTMLButtonElement>('#copy-job-report')!;

const jobTitles: Record<string, string> = {
  install: 'Instalando o jogo',
  rebuild: 'Recompilando o jogo',
  update: 'Atualizando o NX2Saria',
  mods: 'Preparando os mods para jogar',
};
const jobStepLabels: Record<string, string> = {
  tools: 'Reunir as ferramentas de compilação',
  tools_update: 'Atualizar as ferramentas de compilação',
  check: 'Inspecionar o jogo',
  exefs: 'Desempacotar o programa',
  romfs: 'Empacotar os dados do jogo',
  lift: 'Traduzir o código',
  compile: 'Compilar',
  compile_changed: 'Compilar os arquivos alterados',
  shaders: 'Preparar os shaders',
  prompts: 'Desenhar os ícones dos botões',
  scan: 'Verificar os arquivos do jogo',
  ready: 'Pronto para jogar',
  download: 'Baixar',
  verify: 'Verificar o download',
  swap: 'Trocar para a nova versão',
  mod_download: 'Baixar o mod',
  mod_check: 'Conferir o download',
  mod_unpack: 'Desempacotar o mod',
  mod_install: 'Colocar na pasta de mods',
};
const jobStepMarks: Record<JobStepFrame['state'], string> = { waiting: '○', running: '▶', done: '✓', failed: '✕', skipped: '–' };

let jobCard: { task: string; phase: 'running' | 'failed' } | null = null;
let jobMilestone = 0;
let jobAnnouncedStep = '';
let jobReportBusy = false;
let jobFocusRetry = false;

function jobStateWord(state: JobStepFrame['state']) {
  if (state === 'running') return tr('Em andamento');
  if (state === 'done') return tr('Concluída');
  if (state === 'failed') return tr('Falhou');
  if (state === 'skipped') return tr('Ignorada');
  return tr('Aguardando');
}

function jobStepLabel(step: JobStepFrame) {
  return Object.hasOwn(jobStepLabels, step.id) ? tr(jobStepLabels[step.id]) : step.title;
}

function jobTitleText(task: string, view: JobFrame | null | undefined) {
  if (Object.hasOwn(jobTitles, task)) return tr(jobTitles[task]);
  return view?.title || tr('Tarefa em andamento');
}

function jobEtaText(eta: number | null | undefined) {
  if (!eta) return '';
  const minutes = Math.max(1, Math.floor(eta / 60) + 1);
  return minutes === 1 ? tr('cerca de 1 minuto restante') : tr('cerca de {value1} minutos restantes', { value1: minutes });
}

function announceJob(text: string) {
  if (jobAnnounce.textContent !== text) jobAnnounce.textContent = text;
}

function drawJobSteps(steps: JobStepFrame[]) {
  const items = steps.map(step => {
    const item = document.createElement('li');
    item.dataset.state = step.state;
    if (step.state === 'running') item.setAttribute('aria-current', 'step');
    const mark = document.createElement('span');
    mark.className = 'step-mark';
    mark.setAttribute('aria-hidden', 'true');
    mark.textContent = jobStepMarks[step.state];
    const title = document.createElement('span');
    title.className = 'step-title';
    title.textContent = jobStepLabel(step);
    const word = document.createElement('span');
    word.className = 'visually-hidden';
    word.textContent = ': ' + jobStateWord(step.state);
    title.append(word);
    item.append(mark, title);
    if (step.state === 'running') {
      const percent = document.createElement('span');
      percent.className = 'step-percent';
      percent.textContent = `${Math.round(step.fraction * 100)}%`;
      item.append(percent);
      if (step.detail) {
        const detailLine = document.createElement('small');
        detailLine.className = 'step-detail';
        detailLine.textContent = step.detail;
        item.append(detailLine);
      }
    }
    return item;
  });
  jobSteps.replaceChildren(...items);
}

function drawJobProgress(fraction: number, eta: number | null | undefined) {
  const percent = Math.round(Math.max(0, Math.min(1, fraction)) * 100);
  jobPercent.textContent = `${percent}%`;
  jobProgressFill.style.width = `${percent}%`;
  jobProgress.setAttribute('aria-valuenow', String(percent));
  jobProgress.setAttribute('aria-valuetext', `${percent}%`);
  jobEta.textContent = jobEtaText(eta);
  return percent;
}

function drawJobLog(lines: string[]) {
  jobLog.textContent = lines.join('\n');
  jobLog.hidden = jobLogLabel.hidden = lines.length === 0;
  jobLog.scrollTop = jobLog.scrollHeight;
}

function startJobCard(task: string) {
  jobCard = { task, phase: 'running' };
  jobMilestone = 0;
  jobAnnouncedStep = '';
  jobReportBusy = false;
  jobFocusRetry = false;
  jobOutcome.hidden = jobHint.hidden = jobError.hidden = true;
  jobOutcome.textContent = jobHint.textContent = jobError.textContent = jobReportResult.textContent = '';
  jobSteps.replaceChildren();
  jobAnnounce.textContent = '';
  document.documentElement.dataset.job = 'running';
  document.documentElement.dataset.jobTask = task;
  jobCardElement.hidden = false;
  closeViews();
}

function showJobProgress(result: JobStatusFrame) {
  const task = result.task ?? 'mods';
  if (!jobCard || jobCard.phase !== 'running' || jobCard.task !== task) startJobCard(task);
  const view = result.view ?? null;
  jobTitle.textContent = jobTitleText(task, view);
  const fraction = view?.fraction ?? result.fraction ?? 0;
  const percent = drawJobProgress(fraction, view?.eta);
  if (view) {
    drawJobSteps(view.steps);
    drawJobLog(view.lines);
    const announcements: string[] = [];
    const current = view.steps.find(step => step.id === view.step);
    if (current && view.step !== jobAnnouncedStep) {
      jobAnnouncedStep = view.step;
      announcements.push(tr('Etapa: {value1}', { value1: jobStepLabel(current) }));
    }
    const milestone = Math.floor(percent / 25) * 25;
    if (milestone > jobMilestone) {
      jobMilestone = milestone;
      announcements.push(tr('Progresso geral: {value1}%', { value1: milestone }));
    }
    if (announcements.length) announceJob(announcements.join('. '));
  } else {
    drawJobLog([]);
  }
  updateControls();
}

function showJobFailure(result: JobStatusFrame) {
  const view = result.view!;
  const task = result.task ?? 'mods';
  if (!jobCard) startJobCard(task);
  jobCard = { task, phase: 'failed' };
  document.documentElement.dataset.job = 'failed';
  document.documentElement.dataset.jobTask = task;
  jobCardElement.hidden = false;
  jobTitle.textContent = jobTitleText(task, view);
  const stopped = view.steps.find(step => step.state === 'failed') ?? view.steps.find(step => step.id === view.step);
  jobOutcome.textContent = stopped ? tr('Parou em: {value1}.', { value1: jobStepLabel(stopped) }) : tr('A tarefa parou.');
  jobOutcome.hidden = false;
  jobHint.textContent = tr('Tente de novo primeiro. Se parar outra vez, use Copiar relatório e envie com o seu problema. Nunca envie arquivos do jogo.');
  jobHint.hidden = false;
  jobError.textContent = view.error;
  jobError.hidden = !view.error;
  drawJobProgress(view.fraction, null);
  drawJobSteps(view.steps);
  drawJobLog(view.lines);
  announceJob(tr('A tarefa parou.'));
  const focused = document.activeElement;
  jobFocusRetry = !focused || focused === document.body || focused === cancelJob || (focused as HTMLButtonElement).disabled;
  updateControls();
}

function hideJobCard() {
  if (!jobCard && jobCardElement.hidden) return;
  jobCard = null;
  jobFocusRetry = false;
  jobCardElement.hidden = true;
  delete document.documentElement.dataset.job;
  delete document.documentElement.dataset.jobTask;
  jobSteps.replaceChildren();
  jobLog.textContent = jobReportResult.textContent = jobAnnounce.textContent = '';
  updateControls();
}

function applyJobStatus(result: JobStatusFrame) {
  if (result.task === 'mod_install' || result.task === 'mod_update') hideJobCard();
  else if (result.status === 'running') showJobProgress(result);
  else if (result.status === 'failed' && result.view) showJobFailure(result);
  else hideJobCard();
}

function updateJobControls() {
  const failed = jobCard?.phase === 'failed';
  retryJobButton.hidden = copyJobReportButton.hidden = !failed;
  if (!failed) return;
  const gate = jobCard!.task === 'install' ? installButton : jobCard!.task === 'rebuild' || jobCard!.task === 'update' ? rebuildButton : playButton;
  retryJobButton.disabled = gate.disabled;
  copyJobReportButton.disabled = jobReportBusy || selecting;
  if (jobFocusRetry && !retryJobButton.disabled) {
    jobFocusRetry = false;
    focusLauncherControl(retryJobButton);
  }
}

retryJobButton.onclick = () => {
  if (jobCard?.phase !== 'failed') return;
  const task = jobCard.task;
  if (task === 'install' || task === 'rebuild') void startBuild(task);
  else if (task === 'update') void startBuild('rebuild');
  else void startPlay();
};

copyJobReportButton.onclick = async () => {
  if (jobReportBusy || jobCard?.phase !== 'failed') return;
  jobReportBusy = true;
  updateControls();
  let copied = false;
  try { copied = (await window.launcher.copyJobReport()).copied === true; } catch {}
  jobReportBusy = false;
  const message = copied ? tr('Relatório copiado. Cole-o na descrição do seu problema e nunca envie arquivos do jogo.')
    : tr('Não foi possível copiar o relatório.');
  jobReportResult.textContent = '';
  jobReportResult.textContent = message;
  detail.textContent = message;
  updateControls();
};
