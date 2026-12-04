import sys
import time
from pathlib import Path
from unittest import mock

from launcher import gamefiles, jobs, net, paths, winsys, worker
from launcher.platform import linux


def run(receipt, args):
    def shortcut(layout, enable):
        with receipt.open('a', encoding='utf-8') as log:
            log.write('on\n' if enable else 'off\n')
        return True

    def directories(extra):
        return [Path(d) for d in extra if d and Path(d).name == 'setup-dumps']

    def install(job):
        job.begin('check')
        until = time.monotonic() + 20
        while not job.cancelled() and time.monotonic() < until:
            time.sleep(0.05)
        raise net.Cancelled()

    with (mock.patch.object(winsys, 'desktop_shortcut_available', lambda layout: True),
          mock.patch.object(winsys, 'desktop_shortcut', shortcut),
          mock.patch.object(gamefiles, 'candidate_dirs', directories),
          mock.patch.object(linux, 'mounted_drives', return_value=[]),
          mock.patch.object(linux, 'toolchain_missing', return_value=''),
          mock.patch.object(paths, 'free_gb', return_value=100),
          mock.patch.object(jobs.InstallJob, 'run', install)):
        return worker.main(args)


if __name__ == '__main__':
    sys.exit(run(Path(sys.argv[1]), sys.argv[2:]))
