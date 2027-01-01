"""Repeat one numerical impact in a fresh process. Never confers machine verification."""
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
from .handoff import digest

CHECKOUT = Path(__file__).resolve().parents[1]
TIMEOUT_SECONDS = 60
MINIMUM_PYTHON = (3, 11)
SCOPE = ('Fresh process on the same machine, with the same calculator. Not a second '
         'machine, an independent implementation or a check of the extracted counts.')


def git(checkout, *args):
    """Run Git on the checkout only; a hook or caller may point GIT_* elsewhere."""
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    try:
        return subprocess.run(['git', '-C', str(checkout), *args], env=env, check=True,
                              capture_output=True, timeout=TIMEOUT_SECONDS).stdout
    except (OSError, subprocess.SubprocessError):
        raise ValueError('Calculator must run from its own Git checkout') from None


def calculator_commit(checkout):
    """Return HEAD of a checkout that shows no local changes."""
    top = os.fsdecode(git(checkout, 'rev-parse', '--show-toplevel')).rstrip('\n')
    if Path(top).resolve() != Path(checkout).resolve():
        raise ValueError('Calculator must run from its own Git checkout')
    if git(checkout, 'status', '--porcelain', '--untracked-files=all'):
        raise ValueError('Calculator checkout has uncommitted changes')
    return git(checkout, 'rev-parse', 'HEAD').decode('ascii').strip()


def export(checkout, commit, target):
    """Write the committed calculator to target, without ignored or hidden local files."""
    archive = git(checkout, 'archive', '--format=tar', commit, 'rerun', 'scripts/rerun.sh')
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        tar.extractall(target, filter='data')


def clean_environment(cache):
    """Drop caller settings; an empty bytecode cache forces a compile from source."""
    return {'PATH': os.pathsep.join([str(Path(sys.executable).parent), os.environ.get('PATH', os.defpath)]),
            'PYTHONNOUSERSITE': '1', 'PYTHONDONTWRITEBYTECODE': '1',
            'PYTHONPYCACHEPREFIX': str(cache), 'PYTHONIOENCODING': 'utf-8'}


def run_packet_script(analysis, work, checkout, commit):
    """Run the commit's scripts/rerun.sh on the analysis; return result and Python version."""
    # The input is private, so it stays in the workspace and is removed afterwards.
    with tempfile.TemporaryDirectory(prefix='clean-', dir=work) as tmp:
        code, cache, source = Path(tmp) / 'code', Path(tmp) / 'cache', Path(tmp) / 'analysis.json'
        export(checkout, commit, code)
        source.write_text(json.dumps(analysis, allow_nan=False), encoding='utf-8')

        def run(*command):
            return subprocess.run(command, cwd=code, env=clean_environment(cache), check=True, text=True,
                                  capture_output=True, timeout=TIMEOUT_SECONDS).stdout

        try:
            python = run('python3', '-c', 'import platform; print(platform.python_version())').strip()
            supported = tuple(map(int, python.split('.')[:2])) >= MINIMUM_PYTHON
            result = json.loads(run('sh', str(code / 'scripts/rerun.sh'), str(source))) if supported else None
        except (OSError, ValueError, subprocess.SubprocessError):
            # Child output can name private paths, so it is not repeated or chained.
            raise ValueError('Clean process did not reproduce the calculation') from None
    if not supported:
        raise ValueError('Clean process needs Python 3.11 or newer as python3')
    return result, python


def confirm(case, impact, work):
    """Return a receipt only if a fresh process gives exactly the stored result."""
    if impact.get('status') != 'calculation-only':
        raise ValueError('No numerical impact to reproduce')
    commit = calculator_commit(CHECKOUT)
    result, python = run_packet_script(impact['analysis'], work, CHECKOUT, commit)
    if result != impact['calculation']:
        raise ValueError('Clean process result differs from the stored impact')
    return {'status': 'clean-process-reproduced', 'case_sha256': digest(case),
            'impact_sha256': digest(impact), 'calculator_commit': commit, 'python': python,
            'calculation': result, 'scope': SCOPE,
            'machine_verified': False, 'owner_review_required': True}
