type Direction = 'up' | 'down' | 'left' | 'right';

function activeDialog(): HTMLDialogElement | null {
  return document.querySelector<HTMLDialogElement>('dialog[open]');
}

type InputSource = 'mouse' | 'key' | 'pad';
let activationSource: InputSource = 'key';

function inputSource(event: MouseEvent): InputSource {
  return event.detail > 0 ? 'mouse' : activationSource;
}

function clickFrom(control: HTMLElement, source: InputSource) {
  activationSource = source;
  try { control.click(); } finally { activationSource = 'key'; }
}

function launcherControls(scope: ParentNode | null = activeDialog()) {
  const root = scope ?? document;
  return Array.from(root.querySelectorAll<HTMLElement>(
    'button, input:not([type=hidden]), select, textarea, a[href], [tabindex="0"]',
  )).filter(control => !control.matches(':disabled') && control.tabIndex >= 0 &&
    control.getClientRects().length > 0 && getComputedStyle(control).visibility === 'visible');
}

function focusLauncherControl(control: HTMLElement) {
  control.focus({ preventScroll: true });
  control.scrollIntoView({ block: 'nearest', inline: 'nearest' });
}

function visibleView() {
  return document.querySelector<HTMLElement>('.view:not([hidden])');
}

function viewContentRegion() {
  return visibleView()?.querySelector<HTMLElement>('.view-body') ?? null;
}

function railControls() {
  return launcherControls(document.querySelector('#views')).filter(control => control.tagName === 'BUTTON');
}

function focusFirstInView(view: HTMLElement | null = visibleView()) {
  const first = view ? launcherControls(view)[0] : undefined;
  if (first) focusLauncherControl(first);
  return Boolean(first);
}

function stripRail() {
  return window.matchMedia('(max-width: 600px)').matches;
}

function hasControlBeside(focus: HTMLElement, view: HTMLElement, direction: Direction) {
  const box = focus.getBoundingClientRect();
  return launcherControls(view).some(control => {
    if (control === focus) return false;
    const other = control.getBoundingClientRect();
    if (direction === 'left') return other.top < box.bottom && other.bottom > box.top && other.right <= box.left + 1;
    return other.bottom <= box.top + 1;
  });
}

function focusActiveRailItem() {
  const rail = railControls().find(control => control.getAttribute('aria-current') === 'page');
  if (!rail) return false;
  focusLauncherControl(rail);
  return true;
}

function crossRegionFocus(direction: Direction, focus: Element | null) {
  if (activeDialog() || !(focus instanceof HTMLElement)) return false;
  const view = visibleView();
  const inRail = focus.closest('#views') !== null;
  if (stripRail()) {
    if (inRail && (direction === 'left' || direction === 'right')) {
      const items = railControls();
      const index = items.indexOf(focus);
      if (index < 0 || items.length < 2) return false;
      focusLauncherControl(items[(index + (direction === 'left' ? -1 : 1) + items.length) % items.length]);
      return true;
    }
    if (inRail && direction === 'down') return focusFirstInView();
    if (direction === 'up' && view?.contains(focus) && !hasControlBeside(focus, view, 'up')) return focusActiveRailItem();
    return false;
  }
  if (direction === 'right' && inRail) return focusFirstInView();
  if (direction === 'left' && view?.contains(focus) && !hasControlBeside(focus, view, 'left')) return focusActiveRailItem();
  return false;
}

function moveLauncherFocus(direction: Direction) {
  const focus = document.activeElement;
  if (focus instanceof HTMLSelectElement && !focus.disabled && (direction === 'left' || direction === 'right')) {
    const step = direction === 'left' ? -1 : 1;
    for (let i = focus.selectedIndex + step; i >= 0 && i < focus.options.length; i += step) {
      if (!focus.options[i].disabled) {
        focus.selectedIndex = i;
        focus.dispatchEvent(new Event('change', { bubbles: true }));
        break;
      }
    }
    return;
  }
  if (crossRegionFocus(direction, focus)) return;
  const controls = launcherControls();
  if (!controls.length) return;
  const current = controls.indexOf(focus as HTMLElement);
  const backwards = direction === 'up' || direction === 'left';
  const index = current < 0 ? (backwards ? controls.length - 1 : 0) :
    (current + (backwards ? -1 : 1) + controls.length) % controls.length;
  focusLauncherControl(controls[index]);
}

function activateLauncherControl() {
  const controls = launcherControls();
  const current = document.activeElement;
  if (!(current instanceof HTMLElement) || !controls.includes(current)) {
    if (controls.length) focusLauncherControl(controls[0]);
    return;
  }
  clickFrom(current, 'pad');
}

function cycleRail(step: 1 | -1) {
  if (activeDialog()) return;
  const items = Array.from(document.querySelectorAll<HTMLButtonElement>('#views button')).filter(item => !item.hidden);
  const start = items.findIndex(item => item.getAttribute('aria-current') === 'page');
  for (let offset = 1; offset < items.length; offset++) {
    const target = items[(Math.max(start, 0) + step * offset + items.length * offset) % items.length];
    if (target.disabled || target.getAttribute('aria-current') === 'page') continue;
    focusLauncherControl(target);
    clickFrom(target, 'pad');
    return;
  }
}

function focusPlay() {
  const play = document.querySelector<HTMLButtonElement>('#play');
  if (play && !activeDialog() && launcherControls().includes(play)) focusLauncherControl(play);
}

let returningFromLauncherPanel = false;

function returnFromLauncherPanel(source: 'key' | 'pad') {
  const dialog = activeDialog();
  if (dialog) {
    dialog.dispatchEvent(new Event('cancel', { cancelable: true }));
    return true;
  }
  const back = visibleView()?.querySelector<HTMLButtonElement>('[data-subpanel-back]');
  if (back && !back.disabled && back.getClientRects().length > 0) {
    clickFrom(back, source);
    return true;
  }
  const expanded = document.querySelector<HTMLButtonElement>('#views button[aria-expanded="true"]');
  if (!expanded || expanded.disabled) return false;
  focusLauncherControl(expanded);
  returningFromLauncherPanel = true;
  try { clickFrom(expanded, source); } finally { returningFromLauncherPanel = false; }
  return true;
}

document.addEventListener('keydown', event => {
  if (event.key !== 'Escape' || event.defaultPrevented || activeDialog()) return;
  if (returnFromLauncherPanel('key')) event.preventDefault();
});

function padInput(pad: Gamepad) {
  const button = (index: number) => pad.buttons[index]?.pressed === true;
  let direction: Direction | null = null;
  if (button(12)) direction = 'up';
  else if (button(13)) direction = 'down';
  else if (button(14)) direction = 'left';
  else if (button(15)) direction = 'right';
  else {
    const [x = 0, y = 0] = pad.axes;
    if (Math.abs(x) > Math.abs(y) && Math.abs(x) > 0.65) direction = x < 0 ? 'left' : 'right';
    else if (Math.abs(y) > 0.65) direction = y < 0 ? 'up' : 'down';
  }
  const y = pad.axes[3] ?? 0;
  const scroll = Math.abs(y) > 0.65 ? Math.sign(y) : 0;
  return { direction, scroll, accept: button(0), back: button(1), previous: button(4), next: button(5), start: button(9) };
}

function scrollableFrom(element: Element | null) {
  for (let current = element; current instanceof HTMLElement && current !== document.body; current = current.parentElement) {
    if (current.scrollHeight > current.clientHeight && ['auto', 'scroll'].includes(getComputedStyle(current).overflowY)) {
      return current;
    }
  }
  return null;
}

function scrollLauncher(delta: number) {
  const dialog = activeDialog();
  const target = scrollableFrom(document.activeElement) ?? dialog ?? updateNotesScrollable() ?? viewContentRegion();
  target?.scrollBy(0, delta);
}

let lastPadDirection: Direction | null = null;
let padRepeatAt = 0;
let padScrollAt = 0;
let padAcceptHeld = false;
let padBackHeld = false;
let padPreviousHeld = false;
let padNextHeld = false;
let padStartHeld = false;
let padNeedsNeutral = false;
let padLogged = false;

function pollLauncherPad(now: number) {
  requestAnimationFrame(pollLauncherPad);
  if (!document.hasFocus() || document.visibilityState !== 'visible') {
    padNeedsNeutral = true;
    lastPadDirection = null;
    padAcceptHeld = padBackHeld = padPreviousHeld = padNextHeld = padStartHeld = false;
    return;
  }
  let pad: Gamepad | null | undefined;
  try { pad = Array.from(navigator.getGamepads()).find(pad => pad?.connected && pad.mapping === 'standard'); }
  catch { return; }
  if (!pad) {
    padNeedsNeutral = false;
    lastPadDirection = null;
    padAcceptHeld = padBackHeld = padPreviousHeld = padNextHeld = padStartHeld = false;
    return;
  }
  const input = padInput(pad);
  const any = Boolean(input.direction || input.scroll || input.accept || input.back || input.previous || input.next || input.start);
  if (!any) padNeedsNeutral = false;
  if (padNeedsNeutral) return;
  if (any && !padLogged) {
    window.launcher.controllerUsed();
    padLogged = true;
  }
  if (input.back && !padBackHeld) returnFromLauncherPanel('pad');
  else if (input.accept && !padAcceptHeld) activateLauncherControl();
  else if (input.previous && !padPreviousHeld) cycleRail(-1);
  else if (input.next && !padNextHeld) cycleRail(1);
  else if (input.start && !padStartHeld) focusPlay();
  else if (input.direction && (input.direction !== lastPadDirection || now >= padRepeatAt)) {
    padRepeatAt = now + (input.direction === lastPadDirection ? 120 : 340);
    moveLauncherFocus(input.direction);
  }
  if (input.scroll && now >= padScrollAt) {
    scrollLauncher(input.scroll * 30);
    padScrollAt = now + 40;
  }
  lastPadDirection = input.direction;
  padAcceptHeld = input.accept;
  padBackHeld = input.back;
  padPreviousHeld = input.previous;
  padNextHeld = input.next;
  padStartHeld = input.start;
}

requestAnimationFrame(pollLauncherPad);
