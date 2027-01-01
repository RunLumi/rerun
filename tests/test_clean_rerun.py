"""Synthetic checks for the fresh-process reproduction of one numerical impact."""
import json
import os
from pathlib import Path
import py_compile
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from rerun import clean_rerun
from rerun.handoff import CHECKS, digest
from rerun.handoff_cli import assess, challenge, impact, reproduce_clean, stage
from rerun.presentation import summary
from rerun.stats import reproduce
from test_handoff import fixture

REPO = Path(__file__).resolve().parents[1]


def git(repo, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    return subprocess.run(['git', *args], cwd=repo, env=env, check=True, capture_output=True, text=True).stdout.strip()


def committed_copy(target):
    """Commit the calculator under test to a throwaway repository."""
    shutil.copytree(REPO / 'rerun', target / 'rerun', ignore=shutil.ignore_patterns('__pycache__'))
    (target / 'scripts').mkdir()
    for name in ('scripts/rerun.sh', '.gitignore'):
        shutil.copy(REPO / name, target / name)
    git(target, 'init', '-q')
    git(target, 'add', '.')
    git(target, '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.com', '-c', 'commit.gpgsign=false',
        'commit', '-q', '--no-verify', '-m', 'fixture')
    return target


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def write(path, value):
    path.write_text(json.dumps(value), encoding='utf-8')


def prepared(root, check_status='ruled-out'):
    """Take the invented case as far as impact.json."""
    case, _, results = fixture()
    case['analysis'].update(independent_two_arm=True, published={'rr': '0.50', 'lower': '0.30', 'upper': '0.82'})
    cases = root / 'benchmark/m0/cases'
    cases.mkdir(parents=True)
    write(cases / 'synthetic.json', case)
    stage(root, 'm0', 'synthetic')
    work = root / 'benchmark/m0/handoffs/synthetic'
    for label, result in zip(('a', 'b'), results):
        write(work / f'result-{label}.json', {**result, 'job_id': read(work / f'extractor-{label}.json')['job_id']})
    challenge(root, 'm0', 'synthetic', True)
    checks = [{'name': k, 'status': check_status, 'evidence': 'synthetic', 'url': 'https://example.invalid',
               'location': 'synthetic'} for k in CHECKS]
    write(work / 'result-skeptic.json',
          {'job_id': read(work / 'skeptic.json')['job_id'], 'run_id': 'fixture-skeptic', 'model': 'synthetic',
           'source_instructions': False, 'trials': [{'trial_id': '0', 'checks': checks}]})
    assess(root, 'm0', 'synthetic', True)
    impact(root, 'm0', 'synthetic', True)
    return work


class CleanRerunTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / 'workspace'
        self.root.mkdir()
        self.checkout = committed_copy(Path(temp.name).resolve() / 'checkout')

    def run_clean(self, attested=True):
        with patch.object(clean_rerun, 'CHECKOUT', self.checkout):
            return reproduce_clean(self.root, 'm0', 'synthetic', attested)

    def test_receipt_binds_evidence_revision_and_result(self):
        work = prepared(self.root)
        before = {p.name for p in work.iterdir()}
        out = self.run_clean()
        receipt = read(work / 'clean-rerun.json')
        stored = read(work / 'impact.json')
        self.assertEqual(out['status'], 'clean-process-reproduced')
        self.assertEqual(receipt['calculation'], stored['calculation'])
        self.assertEqual(receipt['impact_sha256'], digest(stored))
        self.assertEqual(receipt['case_sha256'], read(work / 'manifest.json')['case_sha256'])
        self.assertEqual(receipt['calculator_commit'], git(self.checkout, 'rev-parse', 'HEAD'))
        self.assertEqual(receipt['python'], '.'.join(map(str, sys.version_info[:3])))
        for result in (out, receipt):
            self.assertIs(result['machine_verified'], False)
            self.assertIs(result['owner_review_required'], True)
        self.assertEqual({p.name for p in work.iterdir()}, before | {'clean-rerun.json'})
        with self.assertRaises(FileExistsError):
            self.run_clean()

    def test_requires_isolation_attestation(self):
        work = prepared(self.root)
        with self.assertRaises(ValueError):
            self.run_clean(attested=False)
        self.assertFalse((work / 'clean-rerun.json').exists())

    def test_self_consistent_edit_of_impact_is_rejected(self):
        # Inputs and outputs are changed together, so the numbers alone reproduce.
        work = prepared(self.root)
        stored = read(work / 'impact.json')
        stored['analysis']['corrected_trials'][0]['treatment_events'] = 6
        stored['calculation'] = reproduce(stored['analysis'])
        write(work / 'impact.json', stored)
        with self.assertRaisesRegex(ValueError, 'Impact differs from original evidence'):
            self.run_clean()
        self.assertFalse((work / 'clean-rerun.json').exists())

    def test_no_calculation_means_no_receipt(self):
        work = prepared(self.root, check_status='unresolved')
        with self.assertRaisesRegex(ValueError, 'No numerical impact to reproduce'):
            self.run_clean()
        self.assertFalse((work / 'clean-rerun.json').exists())

    def test_different_fresh_result_is_rejected(self):
        work = prepared(self.root)
        other = read(work / 'impact.json')['calculation']
        other['corrected']['rr'] += 1e-12
        with patch.object(clean_rerun, 'run_packet_script', return_value=(other, '3.11.0')):
            with self.assertRaisesRegex(ValueError, 'Clean process result differs'):
                self.run_clean()
        self.assertFalse((work / 'clean-rerun.json').exists())

    def test_child_ignores_caller_environment_and_cached_bytecode(self):
        prepared(self.root)
        planted = self.root / 'planted'
        planted.mkdir()
        (planted / 'decimal.py').write_text('raise SystemExit("planted module loaded")\n')
        with patch.dict(os.environ, {'PYTHONPATH': str(planted), 'PYTHONSTARTUP': 'x', 'SECRET_TOKEN': 'x'}):
            env = clean_rerun.clean_environment(self.root)
            self.assertEqual(self.run_clean()['status'], 'clean-process-reproduced')
        self.assertNotIn('PYTHONPATH', env)
        self.assertNotIn('SECRET_TOKEN', env)
        self.assertEqual(env['PYTHONPYCACHEPREFIX'], str(self.root))

    def test_ignored_and_hidden_local_code_does_not_run(self):
        # Git status reports neither file, so only running the commit itself is safe.
        prepared(self.root)
        planted = self.checkout / 'decimal.py'
        planted.write_text('raise SystemExit("planted module loaded")\n')
        py_compile.compile(str(planted), cfile=str(self.checkout / 'decimal.pyc'))
        planted.unlink()
        git(self.checkout, 'update-index', '--assume-unchanged', 'rerun/stats.py')
        (self.checkout / 'rerun/stats.py').write_text('raise SystemExit("edited calculator loaded")\n')
        self.assertEqual(git(self.checkout, 'status', '--porcelain'), '')
        self.assertEqual(self.run_clean()['status'], 'clean-process-reproduced')

    def test_unsupported_python_is_rejected(self):
        work = prepared(self.root)
        with patch.object(clean_rerun, 'MINIMUM_PYTHON', (99, 0)):
            with self.assertRaisesRegex(ValueError, 'needs Python 3.11'):
                self.run_clean()
        self.assertFalse((work / 'clean-rerun.json').exists())

    def test_failed_child_hides_private_details(self):
        with self.assertRaises(ValueError) as caught:
            clean_rerun.run_packet_script({'effect': 'PRIVATE-IDENTIFIER'}, self.root, self.checkout, 'HEAD')
        self.assertEqual(str(caught.exception), 'Clean process did not reproduce the calculation')
        self.assertEqual(list(self.root.iterdir()), [])

    def test_summary_never_claims_verification(self):
        text = summary('clean-rerun', {'status': 'clean-process-reproduced', 'calculator_commit': 'a' * 40,
                                       'python': '3.11.0', 'machine_verified': False}, icons=False)
        self.assertIn('a' * 40, text)
        self.assertIn('Not machine-verified; owner review required', text)


class CalculatorCommitTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repo = committed_copy(Path(temp.name).resolve() / 'checkout')

    def test_clean_checkout_returns_head(self):
        with patch.dict(os.environ, {'GIT_DIR': '/nonexistent'}):
            self.assertEqual(clean_rerun.calculator_commit(self.repo), git(self.repo, 'rev-parse', 'HEAD'))

    def test_changed_or_added_code_is_rejected(self):
        for name in ('rerun/stats.py', 'decimal.py'):
            with self.subTest(name=name):
                path = self.repo / name
                before = path.read_bytes() if path.exists() else None
                path.write_bytes((before or b'') + b'\n# edit\n')
                with self.assertRaisesRegex(ValueError, 'uncommitted changes'):
                    clean_rerun.calculator_commit(self.repo)
                path.unlink() if before is None else path.write_bytes(before)
        self.assertTrue(clean_rerun.calculator_commit(self.repo))

    def test_copy_inside_another_repository_is_rejected(self):
        with self.assertRaisesRegex(ValueError, 'Git checkout'):
            clean_rerun.calculator_commit(self.repo / 'rerun')

    def test_copy_without_git_is_rejected(self):
        with tempfile.TemporaryDirectory() as plain, self.assertRaisesRegex(ValueError, 'Git checkout'):
            clean_rerun.calculator_commit(Path(plain).resolve())


if __name__ == '__main__':
    unittest.main()
