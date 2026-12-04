"""Publish a cumulative grocery-only preview with independently audited rows."""
import hashlib
import json
import os
import runpy
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

from drive_sync import config_text, drive_command, load_config
from audit804 import run as audit
from chotu_groceries_source_support import BASE, STORE, write_grocery_metadata
from diagnostics import atomic_json
from owner_product_exclusions import apply
from rule804_pipeline import process
from woocommerce_source_support import export

ROOT = Path(__file__).resolve().parents[1]
UPDATE_INTERVAL_SECONDS = 30 * 60
TEMPLATE = ROOT / 'importer-files/ChotuApp_Groceries_Template.xlsx'
LIVE_FILENAME = f'{STORE} - Live Progress.xlsx'


def drive_destination(stage):
    folder = load_config()['destination_folder']
    if not folder or any(mark in folder for mark in '/'+chr(92)+':'):
        raise ValueError('Invalid Drive destination')
    cfg = stage / 'rclone.conf'
    cfg.write_text(config_text(os.environ['CHOTU_DRIVE_RCLONE_CONFIG']), encoding='utf-8')
    cfg.chmod(0o600)
    return cfg, 'chotudrive:' + folder


def seed_template(data):
    marker = data / 'grocery-live-template-ready.json'
    if marker.exists():
        return
    with tempfile.TemporaryDirectory() as directory:
        stage = Path(directory)
        cfg, remote = drive_destination(stage)
        # The stable progress workbook starts from the approved blank template.
        # Existing audited rows may already be present after a checkpoint resume.
        drive_command(cfg, 'copyto', str(TEMPLATE), remote + '/' + LIVE_FILENAME, '--ignore-existing')
    atomic_json(marker, {'file_name': LIVE_FILENAME})
    print('Grocery live progress template available on Drive', flush=True)


def existing_product_count(cfg, remote, stage):
    listing = drive_command(cfg, 'lsf', remote, '--files-only', '--include', LIVE_FILENAME)
    if LIVE_FILENAME not in listing.splitlines():
        return 0
    previous = stage / 'previous-live.xlsx'
    drive_command(cfg, 'copyto', remote + '/' + LIVE_FILENAME, str(previous))
    from audit804 import rows
    return sum(bool(row.get('product_id')) for row in rows(previous))


def audit_preview(source, output, codes, stage):
    audit_args = (STORE, codes, {'naheed.pk'})
    process(source, output, STORE, codes)
    report = audit(output, *audit_args, source=source, strict_commercial=True, findings_limit=None)
    if report['status'] == 'pass':
        return output, report
    rejected = {}
    for finding in report['findings']:
        if not finding.get('product_id') or not finding.get('source_url'):
            return None, report  # Workbook-level errors cannot be reduced to a row exclusion.
        entry = rejected.setdefault(str(finding['product_id']), dict(finding, issues=[]))
        if entry['source_url'] != finding['source_url']:
            return None, report
        entry['issues'].extend(finding['issues'])
    filtered_source, _ = apply(source, stage / 'eligible-source.xlsx', STORE,
                               incomplete=rejected, incomplete_only=True)
    filtered, _ = apply(output, stage / 'eligible' / output.name, STORE,
                        incomplete=rejected, incomplete_only=True)
    report = audit(filtered, *audit_args, source=filtered_source, strict_commercial=True)
    return (filtered if report['status'] == 'pass' else None), report


def deliver(data):
    data = Path(data)
    source_state = data / 'grocery-live-source.json'
    receipt = data / 'grocery-live-delivery.json'
    if not source_state.exists():
        seed_template(data)
        return
    try:
        previous = json.loads(receipt.read_text())
    except FileNotFoundError:
        previous = {}
    if time.time() - previous.get('attempt_epoch', 0) < UPDATE_INTERVAL_SECONDS:
        return
    payload = source_state.read_bytes()
    digest = hashlib.sha256(payload).hexdigest()
    if digest == previous.get('source_sha256'):
        return
    atomic_json(receipt, dict(previous, attempt_epoch=time.time()))
    run_id = os.environ['GITHUB_RUN_ID']
    if not run_id.isascii() or not run_id.isdecimal():
        raise ValueError('Expected numeric GitHub run identity')
    rows = json.loads(payload)
    codes = json.loads((ROOT / 'cloud/confirmed-shop-codes.json').read_text())
    with tempfile.TemporaryDirectory() as directory:
        stage = Path(directory)
        provider = SimpleNamespace(label='Verified Naheed public product pages', products={p['id']: p for p in rows},
                                   coverage_status='complete', coverage_issues=[], supports=lambda base: base == BASE,
                                   catalog=lambda: rows, read=lambda route: provider.products[int(route.rsplit('/', 1)[-1])])
        if not rows or len(provider.products) != len(rows):
            raise ValueError('Empty or duplicate grocery progress product identities')
        g = runpy.run_path(str(ROOT / 'main.py'), run_name='chotu_grocery_preview')
        g.update(OUT=stage / 'raw', _chotu_wait=lambda: None)
        export(g, BASE, STORE, TEMPLATE, lambda _: None,
               provider=provider)
        source = g['OUT'] / (STORE + ' - REFRESH REVIEW.xlsx')
        write_grocery_metadata(source, g, provider)
        name = LIVE_FILENAME
        checked, report = audit_preview(source, stage / 'checked' / name, codes, stage)
        if checked is None:
            print('Grocery live preview: no fully audited rows ready', flush=True)
            return
        cfg, remote = drive_destination(stage)
        if report['products_checked'] < existing_product_count(cfg, remote, stage):
            print('Grocery live preview retained: new audited batch is smaller than the existing Drive workbook', flush=True)
            return
        incoming = remote + '/.grocery-live-incoming-' + run_id
        drive_command(cfg, 'copyto', str(checked), incoming + '/' + name, '--checksum')
        drive_command(cfg, 'check', str(checked.parent), incoming, '--include', name, '--one-way')
        drive_command(cfg, 'copyto', incoming + '/' + name, remote + '/' + name, '--checksum')
        drive_command(cfg, 'check', str(checked.parent), remote, '--include', name, '--one-way')
        atomic_json(data / 'grocery-live-template-ready.json', {'file_name': LIVE_FILENAME})
        atomic_json(receipt, {'source_sha256': digest, 'attempt_epoch': time.time(),
                              'products': report['products_checked'], 'workbook_sha256': report['workbook_sha256']})
        print(f'Grocery live preview verified on Drive: {report["products_checked"]} products', flush=True)
