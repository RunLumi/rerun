"""Synthetic checks for private benchmark evidence packet generation."""
import json
from pathlib import Path
import stat
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from rerun import clean_rerun
from rerun.handoff import digest
from rerun.handoff_cli import generate_packet, reproduce_clean
from rerun.packet import build_finding, validate_receipts
from rerun.presentation import summary
from rerun.stats import reproduce
from test_clean_rerun import committed_copy, prepared, read, write

REPO = Path(__file__).resolve().parents[1]


class PacketTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / 'workspace'
        self.root.mkdir()
        self.checkout = committed_copy(Path(temp.name).resolve() / 'checkout')

    def run_clean_and_packet(self, attested=True):
        with patch.object(clean_rerun, 'CHECKOUT', self.checkout):
            reproduce_clean(self.root, 'm0', 'synthetic', attested)
            return generate_packet(self.root, 'm0', 'synthetic', attested)

    def test_generates_complete_packet_and_rerun_script_reproduces(self):
        work = prepared(self.root)
        out = self.run_clean_and_packet()
        packet = work / 'packet'
        self.assertEqual(out['status'], 'packet-generated')
        self.assertEqual(out['files'], ['analysis.json', 'finding.json', 'report.md', 'rerun.sh'])
        self.assertIs(out['machine_verified'], False)
        self.assertIs(out['owner_review_required'], True)
        self.assertEqual({p.name for p in packet.iterdir()}, set(out['files']))
        self.assertEqual(stat.S_IMODE(packet.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE((packet / 'rerun.sh').stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE((packet / 'finding.json').stat().st_mode), 0o600)

        template = json.loads((REPO / 'templates/finding.json').read_text(encoding='utf-8'))
        finding = read(packet / 'finding.json')
        self.assertTrue(set(template).issubset(finding))
        self.assertIsNone(finding['id'])
        self.assertEqual(finding['status'], 'candidate')
        self.assertEqual(finding['check'], 'meta_extraction')
        self.assertEqual(finding['analysis_file'], 'analysis.json')
        self.assertIs(finding['baseline_verified'], True)
        self.assertIs(finding['clean_rerun_verified'], True)
        self.assertIsNone(finding['human_review'])
        self.assertIs(finding['machine_verified'], False)
        self.assertIs(finding['owner_review_required'], True)
        self.assertEqual(finding['paper'], {'doi': None, 'title': None, 'analysis': None})

        impact_data = read(work / 'impact.json')
        receipt = read(work / 'clean-rerun.json')
        self.assertEqual(read(packet / 'analysis.json'), impact_data['analysis'])
        self.assertEqual(finding['receipts']['impact_sha256'], digest(impact_data))
        self.assertEqual(finding['receipts']['clean_rerun_sha256'], digest(receipt))
        self.assertEqual(finding['calculator_commit'], receipt['calculator_commit'])
        self.assertEqual(len(finding['source_cells']), len(impact_data['corrections']))
        self.assertEqual(len(finding['extractions']), 2)
        self.assertEqual(finding['skeptic']['run_id'], 'fixture-skeptic')

        report = (packet / 'report.md').read_text(encoding='utf-8')
        self.assertIn('`candidate`', report)
        self.assertIn('not machine-verified; owner review required', report)
        self.assertIn('not-found', report)
        self.assertIn(receipt['calculator_commit'], report)
        self.assertIn('13/13 checks ruled out', report)

        # rerun.sh reproduces the exact calculation with no network access.
        rerun_out = subprocess.run(
            ['sh', str(packet / 'rerun.sh')],
            check=True, capture_output=True, text=True, timeout=60,
        ).stdout
        self.assertEqual(json.loads(rerun_out), impact_data['calculation'])

        # Never overwrite an existing packet.
        with self.assertRaises(FileExistsError):
            with patch.object(clean_rerun, 'CHECKOUT', self.checkout):
                generate_packet(self.root, 'm0', 'synthetic', True)

    def test_requires_isolation_attestation(self):
        work = prepared(self.root)
        with patch.object(clean_rerun, 'CHECKOUT', self.checkout):
            reproduce_clean(self.root, 'm0', 'synthetic', True)
            with self.assertRaises(ValueError):
                generate_packet(self.root, 'm0', 'synthetic', False)
        self.assertFalse((work / 'packet').exists())

    def test_requires_clean_rerun_receipt(self):
        work = prepared(self.root)
        with patch.object(clean_rerun, 'CHECKOUT', self.checkout):
            with self.assertRaises(FileNotFoundError):
                generate_packet(self.root, 'm0', 'synthetic', True)
        self.assertFalse((work / 'packet').exists())

    def test_rejects_tampered_clean_rerun_receipt(self):
        work = prepared(self.root)
        with patch.object(clean_rerun, 'CHECKOUT', self.checkout):
            reproduce_clean(self.root, 'm0', 'synthetic', True)
        receipt = read(work / 'clean-rerun.json')
        for label, mutate in (
            ('impact_sha256', lambda r: r.__setitem__('impact_sha256', '0' * 64)),
            ('calculation', lambda r: r['calculation']['corrected'].__setitem__('rr', 999.0)),
            ('machine_verified', lambda r: r.__setitem__('machine_verified', True)),
            ('owner_review_required', lambda r: r.__setitem__('owner_review_required', False)),
        ):
            with self.subTest(label=label):
                bad = json.loads(json.dumps(receipt))
                mutate(bad)
                write(work / 'clean-rerun.json', bad)
                with patch.object(clean_rerun, 'CHECKOUT', self.checkout):
                    with self.assertRaises(ValueError):
                        generate_packet(self.root, 'm0', 'synthetic', True)
                self.assertFalse((work / 'packet').exists())

    def test_rejects_self_consistent_edit_of_impact(self):
        work = prepared(self.root)
        with patch.object(clean_rerun, 'CHECKOUT', self.checkout):
            reproduce_clean(self.root, 'm0', 'synthetic', True)
        stored = read(work / 'impact.json')
        stored['analysis']['corrected_trials'][0]['treatment_events'] = 6
        stored['calculation'] = reproduce(stored['analysis'])
        write(work / 'impact.json', stored)
        with patch.object(clean_rerun, 'CHECKOUT', self.checkout):
            with self.assertRaisesRegex(ValueError, 'Impact differs from original evidence'):
                generate_packet(self.root, 'm0', 'synthetic', True)
        self.assertFalse((work / 'packet').exists())

    def test_validate_receipts_rejects_non_calculation_impact(self):
        with self.assertRaisesRegex(ValueError, 'No numerical impact to package'):
            validate_receipts({'case_id': 'x'}, {'status': 'cannot-reproduce-baseline'}, {})

    def test_summary_never_claims_verification(self):
        text = summary('packet', {
            'status': 'packet-generated',
            'files': ['analysis.json', 'finding.json', 'report.md', 'rerun.sh'],
            'calculator_commit': 'a' * 40,
            'severity': 'S2',
            'machine_verified': False,
        }, icons=False)
        self.assertIn('a' * 40, text)
        self.assertIn('Not machine-verified; owner review required', text)


if __name__ == '__main__':
    unittest.main()
