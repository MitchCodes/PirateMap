"""Revisioned, round-trip configuration editing. Secrets are stored separately."""
import asyncio
import copy
import hashlib
from io import StringIO
import json
import os
from pathlib import Path
import re
import tempfile
import time
import logging

from pydantic import ValidationError
from ruamel.yaml import YAML

from .config import Config, resolve_paths

DEPLOYMENT_FIELDS = ('database', 'hermes_python', 'hermes_source', 'hermes_home', 'dashboard')


class EditError(Exception):
    def __init__(self, message, status=400, fields=None):
        super().__init__(message)
        self.status, self.fields = status, fields or []


def digest(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def atomic_text(path, text, private=False):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    mode = 0o600 if private or not path.exists() else path.stat().st_mode & 0o777
    fd, temp = tempfile.mkstemp(prefix='.' + path.name, dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8', newline='\n') as handle:
            os.chmod(temp, mode)
            if private and os.name == 'nt':
                import csv
                import subprocess
                identity = subprocess.run(['whoami', '/user', '/fo', 'csv', '/nh'], capture_output=True, text=True, check=True,
                                          creationflags=subprocess.CREATE_NO_WINDOW)
                sid = next(csv.reader(identity.stdout.strip().splitlines()))[1]
                subprocess.run(['icacls', temp, '/inheritance:r', '/grant:r', '*' + sid + ':(F)'],
                               capture_output=True, check=True, creationflags=subprocess.CREATE_NO_WINDOW)
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def yaml_parser():
    parser = YAML(typ='rt')
    parser.preserve_quotes = True
    parser.allow_duplicate_keys = False
    return parser


def parse_document(text):
    if not isinstance(text, str) or len(text.encode()) > 2_000_000:
        raise EditError('Configuration must be YAML smaller than 2 MB')
    try:
        document = yaml_parser().load(text)
        if not isinstance(document, dict):
            raise ValueError()
        Config.model_validate(document)
        return document
    except ValidationError as exc:
        fields = [{'path': '.'.join(map(str, e['loc'])), 'message': e['msg']} for e in exc.errors(include_input=False)]
        raise EditError('Configuration validation failed', 422, fields) from None
    except Exception:
        raise EditError('Invalid YAML configuration', 422) from None


def merge_document(document, data):
    """Retain comments/styles on unchanged mapping fields while applying forms."""
    if isinstance(document, dict) and isinstance(data, dict):
        for key in list(document):
            if key not in data:
                del document[key]
        for key, value in data.items():
            document[key] = merge_document(document.get(key), value)
        return document
    return copy.deepcopy(data)


def dump_document(document):
    output = StringIO()
    yaml_parser().dump(document, output)
    return output.getvalue()


def changes(before, after, path=''):
    if isinstance(before, dict) and isinstance(after, dict):
        result = []
        for key in sorted(before.keys() | after.keys()):
            result.extend(changes(before.get(key), after.get(key), (path + '.' + key).lstrip('.')))
        return result
    return [] if before == after else [{'path': path, 'before': before, 'after': after}]


class ConfigStore:
    def __init__(self, runtime, path, secrets=None):
        self.runtime, self.path, self.secrets = runtime, Path(path).resolve(), secrets
        self.private = self.path.parent / '.piratemap'
        self.history = self.private / 'revisions'
        self.lock = asyncio.Lock()
        self.boot_config = runtime.current.config.model_dump()
        self.runtime.current.revision = digest(self.path.read_text(encoding='utf-8'))

    def read(self):
        text = self.path.read_text(encoding='utf-8')
        document = parse_document(text)
        desired = Config.model_validate(document).model_dump()
        active = self.runtime.current.config.model_dump()
        resolved = resolve_paths(Config.model_validate(document), self.path).model_dump()
        pending = [field for field in DEPLOYMENT_FIELDS if resolved[field] != active[field]]
        return {'yaml': text, 'config': json.loads(json.dumps(document)), 'revision': digest(text),
                'running_config': active,
                'active_revision': self.runtime.current.revision, 'restart_required': pending,
                'schema': Config.model_json_schema(), 'defaults': desired}

    def validate(self, payload):
        current = self.read()
        if 'yaml' in payload:
            text = payload['yaml']
            document = parse_document(text)
        elif isinstance(payload.get('config'), dict):
            document = merge_document(parse_document(current['yaml']), payload['config'])
            text = dump_document(document)
            parse_document(text)
        else:
            raise EditError('Supply config or yaml')
        raw = Config.model_validate(document)
        pending = []
        resolved = resolve_paths(raw.model_copy(deep=True), self.path)
        for field in DEPLOYMENT_FIELDS:
            if getattr(resolved, field) != getattr(self.runtime.current.config, field):
                pending.append(field)
        warnings = []
        for name, backend in raw.backends.items():
            if not backend.enabled:
                warnings.append({'path': 'backends.' + name, 'message': 'Connection is disabled'})
            if backend.credential_ref and (not self.secrets or not self.secrets.contains(backend.credential_ref)):
                raise EditError('A referenced credential is missing', 422, [{'path': 'backends.' + name + '.credential_ref', 'message': 'Select an existing saved credential'}])
        return {'valid': True, 'yaml': text, 'config': json.loads(json.dumps(document)),
                'changes': changes(current['config'], document), 'restart_required': pending, 'warnings': warnings}

    def _archive(self, text):
        self.history.mkdir(parents=True, exist_ok=True, mode=0o700)
        ident = str(time.time_ns()) + '-' + digest(text)
        atomic_text(self.history / (ident + '.yaml'), text, private=True)
        return ident

    def revisions(self):
        if not self.history.exists():
            return []
        return [{'id': p.stem, 'saved_at': p.stat().st_mtime, 'revision': p.stem.split('-', 1)[-1]}
                for p in sorted(self.history.glob('*.yaml'), reverse=True)[:50]]

    def revision_document(self, ident):
        if not re.fullmatch(r'\d+-[a-f0-9]{64}', ident):
            raise EditError('Invalid revision identifier', 404)
        target = self.history / (ident + '.yaml')
        if not target.is_file():
            raise EditError('Revision not found', 404)
        return target.read_text(encoding='utf-8')

    async def apply(self, payload):
        async with self.lock:
            before = self.read()
            if payload.get('expected_revision') != before['revision']:
                raise EditError('Configuration changed. Reload and review your edits.', 409)
            result = self.validate(payload)
            candidate_config = resolve_paths(Config.model_validate(result['config']), self.path)
            for field in DEPLOYMENT_FIELDS:
                setattr(candidate_config, field, copy.deepcopy(getattr(self.runtime.current.config, field)))
            credentials = self.secrets.resolve(candidate_config) if self.secrets else None
            candidate = self.runtime.prepare(candidate_config, digest(result['yaml']), credentials=credentials)
            try:
                if digest(self.path.read_text(encoding='utf-8')) != before['revision']:
                    raise EditError('Configuration changed during validation. Reload it.', 409)
                self._archive(before['yaml'])
                self._archive(result['yaml'])
                atomic_text(self.path, result['yaml'])
            except BaseException:
                await candidate.providers.close()
                raise
            await self.runtime.activate(candidate)
            # Bounded history contains configuration only, never credential values.
            for old in sorted(self.history.glob('*.yaml'), reverse=True)[50:]:
                try:
                    old.unlink()
                except OSError:
                    logging.getLogger(__name__).warning('Could not prune an old configuration revision')
            self.runtime.state.notify_dashboard()
            return {**self.read(), 'changes': result['changes']}

    async def restore(self, ident, expected_revision):
        return await self.apply({'yaml': self.revision_document(ident), 'expected_revision': expected_revision})
