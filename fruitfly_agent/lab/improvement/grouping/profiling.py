"""Bound grouping requests per invocation and retain only validated labels."""
import asyncio
from abc import ABC, abstractmethod
from contextlib import nullcontext

from fruitfly_agent.core.errors import FatalError
from fruitfly_agent.improvement.contracts.failures import IntegrityError, StageFailure
from fruitfly_agent.improvement.contracts.versions import canonical_json, content_hash
from ..evidence.completion import model_completion
from .checkpoints import policy_binding, restore
from .profiles import validate_labels


class ProfileRunner(ABC):
    checkpoint_kind: str
    stages: frozenset[str] | None = None
    concurrency = 1
    attempts = 1

    def __init__(self, config, artifacts, *, instruction, settings, identity, sessions=None, on_interrupt=None):
        self.artifacts = artifacts
        self.instruction = instruction
        self.settings = settings
        self.identity = identity
        self.sessions = sessions
        self.on_interrupt = on_interrupt
        self.complete = model_completion(config)

    @staticmethod
    @abstractmethod
    def prepare(pool, read, settings):
        """Return the offline document and per-record prompts."""

    @staticmethod
    @abstractmethod
    def parse(raw, row):
        """Extract the editable labels for one record."""

    async def profile(self, pool, services, *, checkpoint=None, retry_pending=False, compiled=None):
        document, prompts = self.prepare(pool, self.artifacts.read, self.settings)
        binding = policy_binding(self.checkpoint_kind, document['protocol'], document['scope_id'],
                                 self.identity, self.instruction, self.settings)
        keys = {rid: content_hash(canonical_json([rid, prompt])) for rid, prompt in prompts.items()}
        cache = restore(checkpoint, binding, keys, self.stages)
        rows = {row['run_id']: row for row in document['entries']}
        budget = self.settings['profile_max_requests']
        queued: list[str] = []
        for rid in prompts:
            prior = cache.get(rid)
            if prior and prior['status'] == 'accepted':
                rows[rid].update(prior['result'], source='model_cached')
            elif prior and not retry_pending:
                rows[rid]['source'] = 'pending_offline'
            elif len(queued) < budget:
                queued.append(rid)
            else:
                rows[rid]['source'] = 'budget_offline'

        # Reserve first attempts before retries. Each reservation is synchronous.
        retries = budget - len(queued)
        requests = 0
        usage = []
        errors = []
        pending = iter(queued)
        scope = self.sessions(services=services) if self.sessions and queued else nullcontext()

        def save():
            return self.artifacts.put(canonical_json({**binding, 'entries': cache}).encode())

        async with scope as transcript:
            def retain(result):
                value = getattr(result, 'usage', None)
                if value is not None:
                    usage.append(value.to_dict() if hasattr(value, 'to_dict') else value)
                if transcript is not None:
                    transcript.append('message', {'message': result.to_dict()}, sync=True)

            async def worker():
                nonlocal requests, retries
                for rid in pending:
                    row = rows[rid]
                    for attempt in range(self.attempts):
                        if attempt:
                            if retries == 0:
                                break
                            retries -= 1
                        services.check()
                        services.observe('model')
                        requests += 1
                        cache[rid] = {'key': keys[rid], 'status': 'pending'}
                        try:
                            raw = await self.complete(self.instruction, prompts[rid],
                                                      signal=services.signal, on_response=retain)
                            if not raw.strip():
                                raise ValueError('empty completion')
                        except (IntegrityError, StageFailure, FatalError, OSError):
                            raise
                        except ValueError as exc:
                            errors.append({'run_id': rid, 'reason': type(exc).__name__})
                            row['source'] = 'fallback_offline'
                            continue
                        services.check()
                        try:
                            labels = self.parse(raw, row)
                            validate_labels(labels, self.stages)
                        except ValueError:
                            errors.append({'run_id': rid, 'reason': 'invalid_classification'})
                            row['source'] = 'fallback_offline'
                        else:
                            cache[rid] = {'key': keys[rid], 'status': 'accepted', 'result': labels}
                            row.update(labels, source='model')
                        break

            workers = [asyncio.create_task(worker()) for _ in range(min(self.concurrency, len(queued)))]
            try:
                await asyncio.gather(*workers)
            except BaseException as interrupted:
                for task in workers:
                    task.cancel()
                await asyncio.gather(*workers, return_exceptions=True)
                # Quiesce all writers before freezing both accepted and uncertain requests.
                if requests:
                    try:
                        reference = save()
                        if self.on_interrupt:
                            self.on_interrupt(reference)
                        interrupted.add_note(f'Grouping checkpoint {reference}')
                    except Exception as failure:
                        interrupted.add_note(f'Checkpoint unavailable ({type(failure).__name__})')
                raise

        accepted = sum(row['status'] == 'accepted' for row in cache.values())
        reference = save()
        document['producer'] = {'mode': 'model', 'model': self.identity, 'requests': requests,
            'accepted': accepted, 'fallback': len(rows) - accepted, 'usage': usage,
            'errors': errors, 'checkpoint': reference, 'policy': binding['policy']}
        return document
