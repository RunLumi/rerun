"""Build a private benchmark evidence packet from validated receipts.

Never promotes a finding to machine-verified or assigns a published finding ID.
"""
import os
from pathlib import Path
import shlex
from .handoff import CHECKS, digest
from .workspace import write_new


def _write_text_new(path, text, mode=0o600):
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0)
    with os.fdopen(os.open(path, flags, mode), 'w', encoding='utf-8') as out:
        out.write(text)


def _fmt_num(value):
    return 'not-found' if value is None else f'{value:.6g}'


def _fmt_estimate(values):
    if not isinstance(values, dict):
        return 'not-found'
    return (f"RR {_fmt_num(values.get('rr'))} "
            f"(CI {_fmt_num(values.get('lower'))} to {_fmt_num(values.get('upper'))})")


def validate_receipts(case, impact, receipt):
    """Fail closed if impact or clean-rerun receipt is missing, stale, or mismatched."""
    if impact.get('status') != 'calculation-only':
        raise ValueError('No numerical impact to package')
    if receipt.get('status') != 'clean-process-reproduced':
        raise ValueError('Clean-process receipt missing or invalid')
    if receipt.get('case_sha256') != digest(case):
        raise ValueError('Clean-process receipt does not match case')
    if receipt.get('impact_sha256') != digest(impact):
        raise ValueError('Clean-process receipt does not match impact')
    if receipt.get('calculation') != impact.get('calculation'):
        raise ValueError('Clean-process receipt result differs from impact')
    if receipt.get('machine_verified') is not False or receipt.get('owner_review_required') is not True:
        raise ValueError('Clean-process receipt flags invalid')


def build_finding(case, comparison, results, skeptic_result, assessment, impact, receipt):
    """Return a finding.json payload matching templates/finding.json plus receipt digests."""
    validate_receipts(case, impact, receipt)
    analysis = case.get('analysis') or {}
    meta = analysis.get('paper') if isinstance(analysis.get('paper'), dict) else {}
    by_trial = {t['trial_id']: t for t in comparison['trials']}
    skeptic_by_trial = {t['trial_id']: t['checks'] for t in skeptic_result['trials']}

    source_cells = []
    for edit in impact['corrections']:
        tid = edit['trial_id']
        trial = by_trial[tid]
        ctx = trial.get('context') or {}
        source_cells.append({
            'trial_id': tid,
            'cell': edit['cell'],
            'reported': edit['reported'],
            'source': edit['source'],
            'url': ctx.get('url'),
            'location': trial.get('location'),
            'outcome': ctx.get('outcome'),
            'timepoint': ctx.get('timepoint'),
            'population': ctx.get('population'),
            'treatment_arm': ctx.get('treatment_arm'),
            'control_arm': ctx.get('control_arm'),
        })

    extractions = [
        {
            'run_id': r['run_id'],
            'model': r['model'],
            'result_sha256': h,
        }
        for r, h in zip(results, comparison['result_hashes'])
    ]

    explanations = [
        {
            'trial_id': tid,
            'status': status,
            'checks': skeptic_by_trial.get(tid, []),
        }
        for tid, status in sorted(assessment['trial_statuses'].items())
    ]

    calc = impact['calculation']
    uncertainties = []
    for tid in impact.get('unresolved_trials', []):
        uncertainties.append(f'Unresolved or not-checkable trial: {tid}')
    for name in calc.get('boundary_sensitive', []):
        uncertainties.append(f'Boundary-sensitive estimate rounds to null: {name}')
    if receipt.get('scope'):
        uncertainties.append(receipt['scope'])

    return {
        'id': None,
        'status': 'candidate',
        'check': 'meta_extraction',
        'case_id': case['case_id'],
        'paper': {
            'doi': meta.get('doi'),
            'title': meta.get('title'),
            'analysis': meta.get('analysis'),
        },
        'analysis_file': 'analysis.json',
        'calculator_commit': receipt['calculator_commit'],
        'python': receipt['python'],
        'source_cells': source_cells,
        'extractions': extractions,
        'skeptic': {
            'run_id': assessment['skeptic_run_id'],
            'model': skeptic_result['model'],
            'explanations': explanations,
        },
        'baseline_verified': True,
        'clean_rerun_verified': True,
        'severity': calc.get('provisional_severity'),
        'calculation': {
            'baseline': calc.get('baseline'),
            'corrected': calc.get('corrected'),
            'provisional_severity': calc.get('provisional_severity'),
            'boundary_sensitive': calc.get('boundary_sensitive', []),
        },
        'uncertainties': uncertainties,
        'human_review': None,
        'receipts': {
            'case_sha256': receipt['case_sha256'],
            'comparison_sha256': impact['comparison_sha256'],
            'assessment_sha256': impact['assessment_sha256'],
            'impact_sha256': receipt['impact_sha256'],
            'clean_rerun_sha256': digest(receipt),
        },
        'machine_verified': False,
        'owner_review_required': True,
    }


def build_report(finding, impact):
    """Render a concise, neutral, factual one-page Markdown summary."""
    paper = finding['paper']
    calc = impact['calculation']
    lines = [
        f"# Benchmark Evidence Packet: {finding['case_id']}",
        '',
        '- **Status:** `candidate` (not machine-verified; owner review required)',
        f"- **DOI:** {paper.get('doi') or 'not-found'}",
        f"- **Analysis:** {paper.get('analysis') or 'not-found'}",
        f"- **Calculator commit:** `{finding['calculator_commit']}`",
        f"- **Python:** `{finding['python']}`",
        f"- **Provisional severity:** `{finding.get('severity') or 'not-found'}`",
        '',
        '## Baseline vs. Corrected Estimate',
        '',
        f"- **Baseline (reported counts):** {_fmt_estimate(calc.get('baseline'))}",
        f"- **Corrected (candidate source counts):** {_fmt_estimate(calc.get('corrected'))}",
        '',
        '## Candidate Cell Differences',
        '',
        '| Trial | Cell | Reported | Source | Location |',
        '|---|---|---:|---:|---|',
    ]
    for cell in finding['source_cells']:
        lines.append(
            f"| {cell['trial_id']} | {cell['cell']} | {cell['reported']} | "
            f"{cell['source']} | {cell.get('location') or 'not-found'} |"
        )
    lines.extend([
        '',
        '## Innocent Explanations Checked',
        '',
    ])
    for entry in finding['skeptic']['explanations']:
        ruled = sum(1 for c in entry['checks'] if c.get('status') == 'ruled-out')
        lines.append(
            f"- Trial `{entry['trial_id']}`: `{entry['status']}` "
            f"({ruled}/{len(CHECKS)} checks ruled out)"
        )
    lines.extend([
        '',
        '## Remaining Uncertainty & Limits',
        '',
    ])
    for item in finding['uncertainties']:
        lines.append(f'- {item}')
    lines.extend([
        '',
        '## Reproduction',
        '',
        'Run `./rerun.sh` (or `./rerun.sh /path/to/pinned/checkout`) with no network access.',
        '',
    ])
    return '\n'.join(lines)


def build_rerun_script(checkout):
    """Return a POSIX shell script that runs scripts/rerun.sh on this packet's analysis.json."""
    quoted = shlex.quote(str(Path(checkout).resolve()))
    return '\n'.join([
        '#!/bin/sh',
        '# Replay this packet against the pinned calculator checkout; no network needed.',
        'set -eu',
        f'CHECKOUT="${{1:-{quoted}}}"',
        'PACKET=$(CDPATH=\'\' cd -- "$(dirname -- "$0")" && pwd)',
        'if [ ! -f "$PACKET/analysis.json" ]; then',
        '    echo "Missing analysis.json in packet directory" >&2',
        '    exit 2',
        'fi',
        'if [ ! -f "$CHECKOUT/scripts/rerun.sh" ]; then',
        '    echo "Missing scripts/rerun.sh in checkout: $CHECKOUT" >&2',
        '    exit 2',
        'fi',
        'exec sh "$CHECKOUT/scripts/rerun.sh" "$PACKET/analysis.json"',
        '',
    ])


def write_packet(work, case, comparison, results, skeptic_result, assessment, impact, receipt, checkout):
    """Write analysis.json, finding.json, report.md, and rerun.sh into work/packet/."""
    finding = build_finding(case, comparison, results, skeptic_result, assessment, impact, receipt)
    report = build_report(finding, impact)
    script = build_rerun_script(checkout)
    target = Path(work) / 'packet'
    target.mkdir(mode=0o700, exist_ok=False)
    write_new(target / 'analysis.json', impact['analysis'])
    write_new(target / 'finding.json', finding)
    _write_text_new(target / 'report.md', report, mode=0o600)
    _write_text_new(target / 'rerun.sh', script, mode=0o700)
    return {
        'status': 'packet-generated',
        'files': ['analysis.json', 'finding.json', 'report.md', 'rerun.sh'],
        'calculator_commit': finding['calculator_commit'],
        'severity': finding['severity'],
        'source_cells': len(finding['source_cells']),
        'machine_verified': False,
        'owner_review_required': True,
    }
