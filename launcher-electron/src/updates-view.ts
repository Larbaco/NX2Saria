type AutomaticUpdateCheck = 'home' | 'installed' | 'minute';
type UpdateView = { status: string; version?: string; notes?: string[]; age?: number; channel?: string };
type UpdateInfoView = { staged: string | null; last: { update: UpdateView; age: number; channel: string } | null };
type ShownUpdate = { view: UpdateView; age: number; at: number; channel: string };

const updateControl = document.querySelector<HTMLElement>('#update-control')!;
const checkUpdatesButton = document.querySelector<HTMLButtonElement>('#check-updates')!;
const updateResult = document.querySelector<HTMLElement>('#update-result')!;
const updateNotes = document.querySelector<HTMLElement>('#update-notes')!;
let checkingUpdates = false;
let automaticChecking = false;
let availableUpdate: UpdateView | null = null;
let updateOpened = false;
let shownUpdate: ShownUpdate | null = null;
let stagedUpdate: string | null = null;
let updateMessage = '';
let reportedNotes = '';

const updateMessages: Record<string, string> = {
  no_release: 'Nenhuma versão encontrada para este canal.',
  failed: 'Não foi possível buscar atualizações. Confira o log do launcher.',
  superseded: 'O canal mudou. Busque atualizações novamente.',
  recent_check: 'O launcher já buscou atualizações há menos de um minuto.',
  unavailable: 'A busca por atualizações está indisponível agora.',
};

function updateAgeText(seconds: number, failed: boolean) {
  const when = seconds < 90 ? tr("agora há pouco") : seconds < 3600
    ? tr("há {value1} min", { value1: Math.floor(seconds / 60) }) : tr("há {value1} h", { value1: Math.floor(seconds / 3600) });
  return tr(failed ? "Tentativa {value1}" : "Verificado {value1}", { value1: when });
}

function updateStateText(view: UpdateView) {
  if (view.status === 'available') return tr("Versão {value1} disponível", { value1: view.version });
  if (view.status === 'up_to_date') return tr("Atualizado");
  if (view.status === 'failed') return tr("Não foi possível verificar");
  return tr(updateMessages[view.status] || updateMessages.unavailable);
}

function updateCardText() {
  const parts: string[] = [];
  if (stagedUpdate) parts.push(tr("Pronta para instalar: {value1}", { value1: stagedUpdate }));
  if (checkingUpdates || automaticChecking) {
    parts.push(tr("Buscando atualizações…"));
  } else if (updateMessage) {
    parts.push(tr(updateMessage));
  } else if (shownUpdate) {
    const view = shownUpdate.view;
    if (!(stagedUpdate && view.status === 'available' && view.version === stagedUpdate)) parts.push(updateStateText(view));
    parts.push(updateAgeText(shownUpdate.age + Math.floor((Date.now() - shownUpdate.at) / 1000), view.status === 'failed'));
    parts.push(shownUpdate.channel === 'preview' ? tr("Prévia") : tr("Estável"));
  }
  return parts.join(' · ');
}

function renderUpdateControl(busy: boolean) {
  updateControl.hidden = installation?.status !== 'ready';
  const hasNotes = Boolean(availableUpdate?.notes?.length);
  checkUpdatesButton.textContent = tr(hasNotes && !updateOpened ? 'Ver atualização' : 'Buscar atualizações');
  checkUpdatesButton.disabled = checkingUpdates || busy || installation?.job_marker_present === true;
  const text = updateCardText();
  if (updateResult.textContent !== text) updateResult.textContent = text;
  const shown = updateOpened && hasNotes;
  updateNotes.hidden = !shown;
  const notes = availableUpdate?.notes?.join('\n') ?? '';
  if (updateNotes.textContent !== notes) updateNotes.textContent = notes;
  if (shown && availableUpdate?.version && reportedNotes !== availableUpdate.version) {
    reportedNotes = availableUpdate.version;
    window.launcher.updateNotesShown(availableUpdate.version, availableUpdate.notes!.length,
      updateNotes.scrollHeight > updateNotes.clientHeight);
  }
}

function updateNotesScrollable() {
  return !updateNotes.hidden && updateNotes.scrollHeight > updateNotes.clientHeight ? updateNotes : null;
}

function clearUpdateResult() {
  availableUpdate = null;
  updateOpened = false;
  shownUpdate = null;
  stagedUpdate = null;
  automaticChecking = false;
  updateMessage = '';
  updateResult.textContent = updateNotes.textContent = '';
  updateNotes.hidden = true;
}

function applyUpdateInfo(info: UpdateInfoView | undefined) {
  clearUpdateResult();
  stagedUpdate = info?.staged ?? null;
  const last = info?.last;
  if (last) {
    availableUpdate = last.update.status === 'available' ? { status: last.update.status, version: last.update.version, notes: last.update.notes } : null;
    shownUpdate = { view: last.update, age: last.age, at: Date.now(), channel: last.channel };
  }
  updateControls();
}

function checkAutomatically(when: AutomaticUpdateCheck) {
  if ((when !== 'minute' || !selecting) && installation?.status === 'ready' && !installation.job_marker_present && cancelJob.hidden) {
    const selected = installation;
    void window.launcher.checkUpdates(when).then(status => {
      if (status === 'checking' && selected === installation) {
        automaticChecking = true;
        updateControls();
      }
    }).catch(() => {});
  }
}

setInterval(() => {
  if (!saveOptions && !modPage && !appearanceOpen && !steamView && !activeDialog()) {
    checkAutomatically('minute');
  }
}, 60_000);

setInterval(() => {
  if (shownUpdate && !updateControl.hidden) updateControls();
}, 15_000);

checkUpdatesButton.onclick = async () => {
  if (availableUpdate?.notes?.length && !updateOpened) {
    updateOpened = true;
    updateControls();
    return;
  }
  const selected = installation;
  checkingUpdates = true;
  updateMessage = '';
  updateOpened = false;
  updateControls();
  let status = 'unavailable';
  try { status = await window.launcher.checkUpdates(); } catch {}
  if (selected !== installation || status === 'checking' || status === 'last_result') return;
  checkingUpdates = false;
  updateMessage = updateMessages[status] ?? updateMessages.unavailable;
  updateControls();
};

function showUpdate(update: UpdateView) {
  availableUpdate = update.status === 'available' ? { status: update.status, version: update.version, notes: update.notes } : null;
  shownUpdate = { view: update, age: update.age ?? 0, at: Date.now(), channel: update.channel ?? 'stable' };
  updateControls();
}

window.launcher.onUpdateChecked(update => {
  const open = checkingUpdates || updateOpened;
  checkingUpdates = false;
  automaticChecking = false;
  updateMessage = '';
  if (update.status === 'failed' && availableUpdate) {
    updateOpened = open && Boolean(availableUpdate.notes?.length);
    updateControls();
    return;
  }
  updateOpened = open && update.status === 'available' && Boolean(update.notes?.length);
  showUpdate(update);
});

document.addEventListener('keydown', event => {
  if ((event.key !== 'PageUp' && event.key !== 'PageDown') || event.defaultPrevented || activeDialog()) return;
  const target = updateNotesScrollable();
  if (!target || event.target === target || event.target instanceof HTMLInputElement || event.target instanceof HTMLSelectElement ||
      event.target instanceof HTMLTextAreaElement) return;
  target.scrollBy(0, (event.key === 'PageUp' ? -1 : 1) * target.clientHeight * 0.9);
  event.preventDefault();
});
