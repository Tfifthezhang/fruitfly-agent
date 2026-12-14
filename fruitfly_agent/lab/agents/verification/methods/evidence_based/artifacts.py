"""Check immutable receipts against a scoped current work-product view."""
from hashlib import sha256
import json


def inspect_artifact(store, name, evidence, read):
    if store is None:
        return dict(status='unavailable')
    try:
        products = store.entries()
        for record in evidence:
            try:
                receipt = json.loads(read(record))
            except (ValueError, RecursionError):
                continue
            if not isinstance(receipt, dict) or receipt.get('name') != name:
                continue
            if type(receipt.get('revision')) is not int:
                continue
            for row in products:
                if not all(row[key] == receipt.get(key) for key in ('name', 'producer', 'revision', 'artifact_id')):
                    continue
                text = store.read(row['producer'], name, row['revision'])
                if 'sha256:' + sha256(text.encode()).hexdigest() == row['artifact_id']:
                    return dict(status='passed', source=record['source'], name=name, producer=row['producer'],
                                revision=row['revision'], artifact_id=row['artifact_id'])
    except (OSError, ValueError, KeyError):
        return dict(status='unavailable')
    return dict(status='failed')
