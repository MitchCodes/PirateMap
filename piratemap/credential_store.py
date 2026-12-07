"""Write-only, immutable secret references; no provider tokens in configuration."""
import json
from pathlib import Path
import time
import uuid

from .config_store import atomic_text, EditError


class SecretStore:
    def __init__(self, config_path):
        self.path = Path(config_path).parent / '.piratemap' / 'credentials.json'

    def _read(self):
        return json.loads(self.path.read_text(encoding='utf-8')) if self.path.exists() else {}

    def contains(self, ident):
        return ident in self._read()

    def list(self):
        return [{'id': ident, 'label': row['label'], 'created_at': row['created_at'], 'configured': True}
                for ident, row in self._read().items()]

    def put(self, label, value):
        if not isinstance(value, str) or not 1 <= len(value) <= 32768 or '\n' in value or '\r' in value:
            raise EditError('Enter a valid single-line credential')
        if not isinstance(label, str) or not 1 <= len(label.strip()) <= 100:
            raise EditError('Enter a credential label of 1–100 characters')
        rows = self._read()
        ident = uuid.uuid4().hex
        rows[ident] = {'label': label.strip(), 'value': value, 'created_at': time.time()}
        atomic_text(self.path, json.dumps(rows), private=True)
        return {'id': ident, 'label': label.strip(), 'configured': True}

    def remove(self, ident, configs):
        if any(b.credential_ref == ident for c in configs for b in c.backends.values()):
            raise EditError('Remove this credential reference from connections before deleting it', 409)
        rows = self._read()
        if ident not in rows:
            raise EditError('Credential not found', 404)
        del rows[ident]
        atomic_text(self.path, json.dumps(rows), private=True)

    def resolve(self, config):
        rows = self._read()
        result = {}
        for name, backend in config.backends.items():
            if backend.credential_ref:
                if backend.credential_ref not in rows:
                    raise EditError('A configured credential is missing', 422)
                result[name] = rows[backend.credential_ref]['value']
        return result
