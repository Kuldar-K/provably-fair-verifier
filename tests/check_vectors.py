#!/usr/bin/env python3
"""Validate vectors/test-vectors.json and .csv against verify.py."""
import csv
import hashlib
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import verify  # noqa: E402

FIELDS = ['server_seed_hash', 'server_seed', 'client_seed', 'nonce', 'game', 'expected_roll', 'algorithm']


def main():
    jpath = os.path.join(ROOT, 'vectors', 'test-vectors.json')
    cpath = os.path.join(ROOT, 'vectors', 'test-vectors.csv')
    rows = json.load(open(jpath, encoding='utf-8'))
    with open(cpath, newline='', encoding='utf-8') as fh:
        crows = list(csv.DictReader(fh))
    errors = []
    if list(rows[0].keys()) != FIELDS:
        errors.append(f'JSON fields {list(rows[0].keys())} != {FIELDS}')
    if crows and list(crows[0].keys()) != FIELDS:
        errors.append(f'CSV fields {list(crows[0].keys())} != {FIELDS}')
    if len(rows) != len(crows):
        errors.append(f'JSON rows {len(rows)} != CSV rows {len(crows)}')
    if len({(r['server_seed'], r['client_seed'], r['nonce'], r['game']) for r in rows}) != len(rows):
        errors.append('duplicate vector key')
    for i, r in enumerate(rows):
        ss, cs = r['server_seed'], r['client_seed']
        nonce = int(r['nonce'])
        if hashlib.sha256(ss.encode()).hexdigest() != r['server_seed_hash']:
            errors.append(f'row {i}: server_seed_hash mismatch')
        game = r['game']
        if game == 'dice':
            got = verify.dice_from_pair(ss, cs, nonce)['roll']
        elif game == 'crash':
            got = verify.crash_from_pair(ss, cs, nonce, 0.01)['crash']
        elif game == 'limbo':
            got = verify.limbo_from_pair(ss, cs, nonce, 0.01)['limbo']
        else:
            errors.append(f'row {i}: unknown game {game}')
            continue
        if abs(got - float(r['expected_roll'])) > 0.005:
            errors.append(f'row {i}: {game} expected {r["expected_roll"]} got {got}')
        if i < len(crows):
            cr = crows[i]
            if (cr['server_seed'] != ss or cr['client_seed'] != cs or int(cr['nonce']) != nonce
                    or cr['game'] != game or abs(float(cr['expected_roll']) - float(r['expected_roll'])) > 1e-9):
                errors.append(f'row {i}: CSV/JSON mismatch')
    if errors:
        for e in errors:
            print('FAIL ' + e)
        print(f'RESULT: {len(errors)} failure(s)')
        return 1
    print(f'OK {len(rows)} vectors validated across JSON and CSV')
    return 0


if __name__ == '__main__':
    sys.exit(main())
