export type JobStepState = 'waiting' | 'running' | 'done' | 'failed' | 'skipped';
export type JobStep = { id: string; title: string; state: JobStepState; fraction: number; detail?: string };
export type JobView = { kind: string; title: string; step: string; fraction: number; steps: JobStep[];
  eta: number | null; lines: string[]; error: string };

const MAX_STEPS = 24;
const MAX_LINES = 6;
const MAX_ETA = 10_000_000;
const MAX_REPORT = 32_000;
const states = ['waiting', 'running', 'done', 'failed', 'skipped'];
const identifier = /^[a-z_]{1,32}$/;
const control = /[\u0000-\u001f\u007f-\u009f\u2028\u2029]/;

function text(value: unknown, limit: number): string {
  if (typeof value !== 'string' || value.length > limit || control.test(value)) throw new Error('Invalid job view');
  return value;
}
function fraction(value: unknown): number {
  if (typeof value !== 'number' || !Number.isFinite(value) || value < 0 || value > 1) throw new Error('Invalid job view');
  return value;
}

export function parseJobView(input: unknown): JobView {
  if (!input || typeof input !== 'object' || Array.isArray(input)) throw new Error('Invalid job view');
  const value = input as Record<string, unknown>;
  if (!Array.isArray(value.steps) || value.steps.length > MAX_STEPS || !Array.isArray(value.lines) ||
      value.lines.length > MAX_LINES || typeof value.kind !== 'string' || !identifier.test(value.kind) ||
      typeof value.step !== 'string' || (value.step !== '' && !identifier.test(value.step))) throw new Error('Invalid job view');
  const steps = value.steps.map((item: unknown): JobStep => {
    if (!item || typeof item !== 'object' || Array.isArray(item)) throw new Error('Invalid job view');
    const step = item as Record<string, unknown>;
    if (typeof step.id !== 'string' || !identifier.test(step.id) || typeof step.state !== 'string' ||
        !states.includes(step.state)) throw new Error('Invalid job view');
    const parsed: JobStep = { id: step.id, title: text(step.title, 80), state: step.state as JobStepState, fraction: fraction(step.fraction) };
    if (step.detail !== undefined) parsed.detail = text(step.detail, 120);
    return parsed;
  });
  const eta = value.eta;
  if (eta !== null && (typeof eta !== 'number' || !Number.isSafeInteger(eta) || eta <= 0 || eta >= MAX_ETA)) throw new Error('Invalid job view');
  return { kind: value.kind, title: text(value.title, 80), step: value.step, fraction: fraction(value.fraction), steps,
    eta, lines: value.lines.map(line => text(line, 200)), error: text(value.error, 200) };
}

export function parseJobReport(input: unknown): string {
  if (!input || typeof input !== 'object' || Array.isArray(input)) throw new Error('Invalid job report');
  const value = (input as Record<string, unknown>).text;
  if (typeof value !== 'string' || !value || value.length > MAX_REPORT || value.includes('\0')) throw new Error('Invalid job report');
  return value;
}
