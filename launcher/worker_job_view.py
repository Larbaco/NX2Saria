import re
import sys

from . import jobs
from .context import shorten_always

STATES = {jobs.PENDING: 'waiting', jobs.RUNNING: 'running', jobs.DONE: 'done', jobs.FAILED: 'failed',
          jobs.SKIPPED: 'skipped'}
MAX_STEPS = 24
MAX_LINES = 6
LINE_CHARS = 200
TITLE_CHARS = 80
DETAIL_CHARS = 120
ERROR_CHARS = 200
REPORT_LINE_CHARS = 400
REPORT_CHARS = 16000
MAX_ETA = 10 ** 7
CONTROL = re.compile(r'[\x00-\x1f\x7f-\x9f\u2028\u2029]')


def clean(text, limit):
    return CONTROL.sub(' ', shorten_always(str(text))).strip()[:limit]


def job_view(job):
    with job.locked():
        steps = []
        for s in job.steps[:MAX_STEPS]:
            step = {'id': s.id, 'title': clean(s.label, TITLE_CHARS), 'state': STATES[s.state],
                    'fraction': round(max(0.0, min(1.0, float(s.fraction))), 3)}
            if s.state == jobs.RUNNING and s.detail:
                step['detail'] = clean(s.detail, DETAIL_CHARS)
            steps.append(step)
        fraction = round(max(0.0, min(1.0, float(job.overall()))), 4)
        current = job.current().id if job.steps else ''
        eta = job.eta() if job.steps else None
        lines = [clean(line, LINE_CHARS) for line in job.shown_lines(MAX_LINES)]
        error = clean(job.error, ERROR_CHARS) if job.error else ''
    return {'kind': job.kind, 'title': clean(job.title, TITLE_CHARS), 'step': current, 'fraction': fraction,
            'steps': steps, 'eta': int(round(eta)) if eta and 0 < eta < MAX_ETA else None,
            'lines': [line for line in lines if line], 'error': error}


def report(ctx, job):
    text = jobs.report_text(job, ctx.version, 'checkout' if ctx.layout.dev else 'release', sys.platform,
                            shorten_always)
    text = '\n'.join(CONTROL.sub(' ', line)[:REPORT_LINE_CHARS] for line in text.split('\n'))
    return text[:REPORT_CHARS]


_failed = set()


def guarded(ctx, what, call, *args):
    try:
        return call(*args)
    except Exception as e:
        if what not in _failed:
            _failed.add(what)
            ctx.log(f'worker: job {what} failed: {type(e).__name__}')
        return None
