"""Host registered maintenance workers; algorithms never acquire activation authority."""
import asyncio
from datetime import datetime, timezone
import json
from pathlib import Path
from uuid import uuid4

from fruitfly_agent.core.tool_runtime.authorization import AuthorizationPrompt

from fruitfly_agent.improvement.contracts.versions import content_hash, canonical_json
from fruitfly_agent.improvement.contracts.optimization import RetainedDocuments
from fruitfly_agent.lab.catalog import is_promotable_entry
from fruitfly_agent.run.storage.retained_drafts import edit_retained_draft
from fruitfly_agent.run.storage.skill_packages import SkillInstallPreview, install_skill
from fruitfly_agent.run.storage.skill_material import prepare_skill_material
from fruitfly_agent.run.storage.personal_libraries import project_documents


class RetainedRuntimeService:
    def __init__(self, *, session, session_id, components, store, enabled=True, conditions_id='', emit_activity=None, workspace=None, personal_libraries=None, execution_env=None):
        self.session, self.session_id, self.store = session, session_id, store
        self.diagnostics = tuple(components.get('content-diagnostics', ()))
        self.targets = {value.library_id: value for value in components.values()
            if isinstance(value, RetainedDocuments)}
        self.collections = {target.kind: target for target in self.targets.values()}
        if len(self.collections) != len(self.targets):
            raise ValueError('retained collection kinds must have a unique active owner')
        self.registered_workers = tuple(components.get('maintenance-workers', ()))
        if getattr(getattr(store, 'user', store), 'source_files', None) is not None:
            self.registered_workers = ()
        # Worker availability controls both observation and explicit user runs.
        # Automatic scheduling is an independent policy gate.
        self.workers = self.registered_workers
        self.auto_enabled = enabled
        self.emit_activity = emit_activity
        self.task = None
        self.error = ''
        self.conditions_id = conditions_id
        self.workspace = workspace
        self.personal_libraries = personal_libraries
        self.execution_env = execution_env
        self.active_personal_documents = dict(components.get('personal-documents', {}))
        self.share_memory = components.get('retained-memory-share')
        self.skill_package_admission = components.get('skill-package-admission')

    def activate(self):
        self.workers = self.registered_workers
        self.auto_enabled = any(getattr(worker, 'auto_enabled', True) for worker in self.workers)

    def observe(self, *, completed):
        if not self.workers:
            return
        # Read canonical run boundaries, so a crash followed by a successful run
        # cannot turn older interrupted inputs into completed user turns.
        outcomes, active, last_user, run_id = {}, [], None, None
        for entry in self.session.read_all():
            if entry.type == 'message' and entry.payload.get('message', {}).get('role') == 'user':
                last_user = 'session:' + str(entry.id)
                outcomes[last_user] = False
                if run_id is not None:
                    active.append(last_user)
            elif entry.type == 'meta' and entry.payload.get('kind') == 'runRecord':
                record = entry.payload
                if record['event'] == 'start':
                    run_id = record['run_id']
                    active = [last_user] if last_user else []
                elif record['event'] == 'end' and record['run_id'] == run_id:
                    data = record['data']
                    success = not data.get('is_error') and data.get('stop_reason') not in {'error', 'aborted', 'cancelled'}
                    for identity in active:
                        outcomes[identity] = success
                    active, run_id = [], None
        rows = []
        texts = {}
        for item in self.session.context_items():
            identity = self.session_id + ':' + item.id
            if item.message.role != 'user':
                continue
            content = item.message.content
            text = content if isinstance(content, str) else '\n'.join(
                block.text for block in content if getattr(block, 'type', '') == 'text')
            reference = content_hash(text)
            texts[reference] = text
            rows.append({'identity': identity,
                'session_id': self.session_id, 'message_id': item.id, 'artifact': reference,
                'chars': len(text), 'completed': outcomes.get(item.id, False)})
        if rows:
            stores = {id(store): store for worker in self.workers
                for store in (self.store.store_for(worker.library_id),)}
            for store in stores.values():
                for text in texts.values():
                    store.artifacts.put_text(text)
                store.observe(rows)

    async def run(self, *, manual=False, operation_id=None):
        if self.task is not None:
            return 'already-running'
        if not manual and not any(getattr(worker, 'auto_enabled', True) for worker in self.workers):
            return
        self.task = asyncio.current_task()
        self.error = ''
        outcome = 'no-work'
        try:
            if not self.workers:
                return
            for worker in self.workers:
                if not manual and not getattr(worker, 'auto_enabled', True):
                    continue
                store = self.store.store_for(worker.library_id)
                with store.maintenance_lease() as acquired:
                    if not acquired:
                        outcome = 'busy'
                        continue
                    archive_stalled = getattr(store, 'archive_stalled', None)
                    if not manual and archive_stalled is not None:
                        archive_stalled(self.conditions_id)
                    first = True
                    while await self._run_worker(worker, store, manual=manual and first, operation_id=operation_id):
                        outcome = 'completed'
                        if operation_id is not None:
                            return outcome
                        first = False
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self.error = type(exc).__name__ + ': ' + str(exc)
        finally:
            self.task = None
        return outcome

    def _project_documents(self, target):
        return project_documents(target.retained_documents, self.active_personal_documents.get(target.library_id))

    async def _run_worker(self, worker, store, *, manual=False, operation_id=None):
        checkpoint = store.read()
        target = self.targets[worker.library_id]
        documents = store.library(worker.library_id) or self._project_documents(target)
        outstanding = [(identity, row) for identity, row in checkpoint['operations'].items()
            if (operation_id is None or identity == operation_id)
            if row['status'] not in {'completed', 'discarded'} and row.get('request_id')]
        if operation_id is not None and not outstanding:
            raise ValueError('the requested maintenance operation is not resumable')
        if outstanding:
            identity, record = outstanding[-1]
            if 'journal' not in record:
                raise ValueError('legacy maintenance operation has no recovery journal; end it before starting a new batch')
            journal = store.read_journal(record)
            if journal['conditions_id'] != self.conditions_id:
                raise ValueError('saved maintenance execution conditions differ from the active runtime')
            request = journal['request']
            captured = journal['checkpoint']
            initial = store.artifacts.read_text(captured['libraries'][worker.library_id]) if worker.library_id in captured['libraries'] else canonical_json(request['entries'])
            proposed = worker.request(captured, initial, manual=bool(request.get('manual', False)))
            if proposed is None or proposed['request_id'] != request['request_id']:
                raise ValueError('saved maintenance inputs differ from the active owner configuration')
            if checkpoint['libraries'].get(worker.library_id) != captured['libraries'].get(worker.library_id):
                raise ValueError('saved maintenance base changed; discard the failed batch before generating against the new revision')
            journal = store.resume(identity)
            checkpoint = captured
        else:
            request = worker.request(checkpoint, documents, manual=manual)
            if request is None:
                return False
            # Journal only the input facts and compact prior outcomes. Previous
            # journal references are independent retained operations.
            checkpoint['operations'] = {k: {field: value for field, value in row.items() if field not in {'journal', 'result'}}
                for k, row in checkpoint['operations'].items()}
            checkpoint['libraries'] = {key: ref for key, ref in checkpoint['libraries'].items() if key == worker.library_id}
            identity = store.begin(request['operation'], request['request_id'], request=request,
                checkpoint=checkpoint, conditions_id=self.conditions_id)
            journal = store.read_journal(store.read()['operations'][identity])
        position = 0
        call_started = False

        def on_call():
            nonlocal call_started
            call_started = True
            journal['calls'][position]['started'] = True
            store.record_journal(identity, journal)

        async def call(instructions, prompt, generate):
            nonlocal position, call_started
            digest = content_hash(canonical_json({'instructions': instructions, 'prompt': prompt}))
            if position < len(journal['calls']):
                saved = journal['calls'][position]
                if saved['input'] != digest or 'response' not in saved:
                    raise ValueError('saved maintenance call differs from reconstructed input')
                response = store.artifacts.read_text(saved['response'])
            else:
                journal['calls'].append({'input': digest, 'started': False})
                store.record_journal(identity, journal)
                response = await generate()
                journal['calls'][position]['response'] = store.artifacts.put_text(response).artifact_id
                store.record_journal(identity, journal)
            call_started = False
            position += 1
            return response

        try:
            async def activity(phase, *, batch=0, total=0, text=''):
                if self.emit_activity is not None:
                    result = self.emit_activity(phase=phase, subject=worker.library_id,
                        batch=batch, total=total, text=text)
                    if hasattr(result, '__await__'):
                        await result
            async with asyncio.timeout(worker.timeout_seconds):
                text, processed, turns = await worker.generate(request, checkpoint,
                    lambda row: store.artifacts.read_text(row['artifact']), on_call=on_call,
                    call=call, on_activity=activity if self.emit_activity is not None else None,
                    observed_at=journal['observed_at'])
            before = {entry['id']: entry for entry in json.loads(documents or '[]')}
            after = before
            if text is not None:
                entries = json.loads(text)
                target.validate_documents(entries)
                after = {entry['id']: entry for entry in entries}
            result = {
                'id': identity, 'library_id': worker.library_id,
                'timestamp': datetime.now(timezone.utc).isoformat(),
                'evidence': [row['message_id'] for row in checkpoint['evidence'][checkpoint['processed']:processed]][:128]
                            if processed is not None else [],
                'added': sorted(after.keys() - before.keys()),
                'updated': sorted(key for key in after.keys() & before.keys() if after[key] != before[key]),
                'removed': sorted(before.keys() - after.keys()),
            }
            store.finish(identity, status='completed', key=worker.library_id, text=text,
                parent=checkpoint['libraries'].get(worker.library_id), processed=processed, turns=turns,
                publish=True, result=result)
            if (self.personal_libraries is not None and worker.library_id == 'memory-library'
                    and self.workspace is not None):
                changed_ids = set(result['added']) | set(result['updated'])
                promotable = [after[key] for key in sorted(changed_ids)
                              if key in after and is_promotable_entry(after[key])]
                if promotable:
                    ws_key = content_hash(str(Path(self.workspace).resolve()))[7:31]
                    self.personal_libraries.promotion_queue.enqueue(promotable, workspace_key=ws_key)
                threshold = getattr(getattr(worker, 'config', None), 'promote_after_candidates', 5)
                due = self.personal_libraries.promotion_queue.due(threshold=threshold)
                if due and hasattr(worker, 'consolidate_candidates'):
                    user_store = self.personal_libraries.stores['memory']
                    user_ref = user_store.read()['libraries'].get(worker.library_id)
                    existing_user = json.loads(user_store.artifacts.read_text(user_ref)) if user_ref else []
                    updated_user = await worker.consolidate_candidates(existing_user, due)
                    if updated_user is not None:
                        def publish_user(state):
                            state['libraries'][worker.library_id] = user_store.artifacts.put_text(
                                canonical_json(updated_user)).artifact_id
                        user_store.mutate(publish_user)
                    self.personal_libraries.promotion_queue.mark_consumed(due)
            return True
        except asyncio.CancelledError:
            store.finish(identity, status='unknown' if call_started else 'cancelled')
            raise
        except Exception:
            store.finish(identity, status='unknown' if call_started else 'failed')
            raise

    def cancel(self):
        if self.task is None:
            return False
        self.task.cancel()
        return True

    async def close(self):
        task = self.task
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    def describe(self, kind):
        target = self.collections.get(kind)
        if target is None:
            return {'entries': [], 'pending': [], 'error': self.error if kind == 'memory' else ''}
        if kind != 'memory':
            state = self.store.store_for(target.library_id).read()
            return {'entries': target.view_entries(), 'pending': [dict(row, id=identity)
                for identity, row in state['pending'].items()
                if row['status'] == 'pending' and row['key'] == target.library_id], 'error': ''}
        # The visible active runtime remains frozen until its next checked rebuild.
        key = target.library_id
        entries = target.view_entries()
        memory_store = self.store.store_for(key)
        state = memory_store.read()
        results = [memory_store.read_result(row) for row in state['operations'].values() if 'result' in row]
        results = sorted((row for row in results if row['library_id'] == key), key=lambda row: row['timestamp'], reverse=True)
        worker = next((item for item in self.workers if item.library_id == key), None)
        automatic_enabled = bool(worker is not None and getattr(worker, 'auto_enabled', True))
        automatic_due = bool(worker is not None and worker.request(state,
            self.store.store_for(key).library(key) or self._project_documents(target)) is not None)
        unresolved = [dict(row, id=identity) for identity, row in state['operations'].items()
            if row['status'] not in {'completed', 'discarded'}]
        blocked = bool(unresolved)
        loaded_revision = content_hash(target.retained_documents)
        saved_project = state['libraries'].get(key)
        available = self.personal_libraries.snapshot() if self.personal_libraries is not None else {}
        desired_personal = available.get(key)
        project_text = (self.store.artifacts.read_text(saved_project) if saved_project
                        else self._project_documents(target))
        if desired_personal:
            entries_by_id = {entry['id']: entry for entry in json.loads(project_text)}
            entries_by_id.update({entry['id']: entry for entry in json.loads(desired_personal)})
            saved_text = canonical_json([entries_by_id[identity] for identity in sorted(entries_by_id)])
        else:
            saved_text = project_text
        saved_revision = content_hash(saved_text) if saved_project or desired_personal else ''
        markdown_paths = {}
        if kind == 'memory':
            paths = getattr(memory_store, 'file_paths', None)
            if paths is not None:
                markdown_paths.update(paths())
            if self.personal_libraries is not None:
                markdown_paths.update(self.personal_libraries.stores['memory'].file_paths())

        return {'entries': entries, 'diagnostics': self.diagnostics, 'pending': [dict(v, id=k) for k, v in state['pending'].items()
            if v['status'] == 'pending' and v['key'] == key], 'error': self.error,
            'operations': [dict(row, id=identity, recoverable='journal' in row) for identity, row in state['operations'].items()
                if row['status'] in {'running', 'unknown', 'failed', 'retry-authorized', 'retry-generation'}],
            'last_result': results[0] if results else None,
            'completed_operations': {row['id']: row for row in results},
            'saved_revision': saved_revision,
            'loaded_revision': loaded_revision,
            'refresh_pending': bool(saved_revision and saved_revision != loaded_revision),
            'user_chars': sum(e['chars'] for e in state['evidence'][state['processed']:]),
            'user_turns': sum(e['completed'] for e in state['evidence']) - state['consolidated_turns'],
            'memory_path': str(getattr(self.store.store_for(key), 'root', '')),
            'markdown_path': str(getattr(memory_store, 'directory', '')),
            'personal_markdown_path': str(self.personal_libraries.stores['memory'].directory)
                if self.personal_libraries is not None else '',
            'markdown_files': markdown_paths,
            'auto_enabled': automatic_enabled,
            'automatic_due': automatic_due,
            'blocked': blocked,
            'can_run_manually': bool(self.workers)}

    def read_document(self, kind, identity):
        target = self.collections.get(kind)
        if target is None:
            raise ValueError('retained document identity is unavailable')
        return target.read_entry(identity)

    async def confirm_skill_install(self, source, scope, checksum, confirm, signal):
        async def confirmed(summary):
            decision = await confirm(AuthorizationPrompt(
                uuid4().hex, 'install_skill', 'install portable Skill', (),
                summary, 'This installation requires one-time approval'), signal)
            return decision == 'once'

        preview = await self._install_skill(source, scope, None, checksum)
        if not isinstance(preview, SkillInstallPreview):
            raise RuntimeError('Skill installation host did not return a preview')
        if not await confirmed(preview.message):
            return 'Skill installation cancelled'
        return await self._install_skill(source, scope, preview.confirmation, checksum)

    async def _install_skill(self, identity, scope, confirmation, checksum):
        if scope == 'project' and getattr(getattr(self.store, 'user', self.store), 'source_files', None) is not None:
            raise ValueError('remote project publication requires a source writer; local fallback is disabled')
        target = self.collections.get('skill')
        if target is None or self.workspace is None or self.skill_package_admission is None:
            raise ValueError('Skill installation is unavailable')
        if scope == 'user':
            if self.personal_libraries is None:
                raise ValueError('Personal Skill installation is unavailable')
            store = self.personal_libraries.stores[target.kind]
            seed = '[]'
        else:
            store = self.store.store_for(target.library_id)
            seed = self._project_documents(target)
        task = asyncio.create_task(asyncio.to_thread(install_skill, store, target, self.workspace,
            identity, confirmation, self.skill_package_admission, checksum, scope=scope, seed=seed,
            source_root=(self.personal_libraries.root / 'skills' if scope == 'user' else self.workspace / '.fruitfly/skills')))
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            await asyncio.gather(task, return_exceptions=True)
            raise

    async def _review_skill(self, identity, action):
        arguments = action.split(':', 2)
        confirmation = (arguments[1] or None) if len(arguments) > 1 else None
        checksum = arguments[2] if len(arguments) > 2 else None
        scope = 'user' if action.startswith('install-user-skill:') else 'project'
        result = await self._install_skill(identity, scope, confirmation, checksum)
        return result.message if isinstance(result, SkillInstallPreview) else result

    def review(self, identity, action):
        if action == 'invoke-skill':
            target = self.collections.get('skill')
            if target is None:
                raise ValueError('Skills mechanism must be enabled in /config to use /skill-creator')
            entry = next((row for row in target.list_entries() if row['id'] == identity), None)
            if entry is None:
                raise ValueError('skill is unavailable: ' + identity)
            return entry['body']
        if action == 'prepare-skill':
            target = self.collections.get('skill')
            if target is None or self.execution_env is None:
                raise ValueError('Skill preparation is unavailable in the active runtime')
            return prepare_skill_material(target, self.execution_env, identity, artifacts=self.store.artifacts)
        if action == 'share-memory':
            target = self.collections.get('memory')
            if target is None or self.share_memory is None or self.personal_libraries is None:
                raise ValueError('Personal memory sharing is unavailable')
            current = self.store.store_for(target.library_id).library(target.library_id) or self._project_documents(target)
            entry = next((row for row in json.loads(current) if row['id'] == identity), None)
            if entry is None or entry.get('status') != 'active':
                raise ValueError('Active project memory is unavailable')
            self.personal_libraries.publish(target, self.share_memory(entry))
            return 'shared; the next task will load the personal entry'
        if action == 'install-skill' or action.startswith(('install-skill:', 'install-user-skill:')):
            return self._review_skill(identity, action)
        if action in {'edit', 'apply'} or action.startswith('apply:'):
            target = self.collections.get('memory')
            if target is None:
                raise ValueError('retained memory is unavailable')
            personal = self.active_personal_documents.get(target.library_id, '[]')
            shared = self.personal_libraries is not None and any(
                row['id'] == identity for row in json.loads(personal))
            store = self.personal_libraries.stores[target.kind] if shared else self.store.store_for(target.library_id)
            return edit_retained_draft(store, target, identity, action,
                                       seed='[]' if shared else self._project_documents(target))
        if action == 'discard':
            row = self.store.read()['operations'].get(identity)
            if row is not None and 'journal' not in row:
                return self.store.end_legacy_operation(identity)
            return self.store.discard(identity)
        if action == 'import':
            if self.workspace is None:
                raise ValueError('workspace memory import is unavailable')
            return self.store.import_workspace(identity, workspace=self.workspace, validators={key: target.validate_documents
                for key, target in self.targets.items()})
        if action == 'retry':
            if not self.workers:
                raise ValueError('no maintenance worker is enabled')
            return self.store.allow_retry(identity)
        if action == 'run':
            raise ValueError('manual maintenance must be started through the interactive application')
        row = self.store.read()['pending'].get(identity)
        if row is None or row['key'] not in self.targets:
            raise ValueError('retained update is unavailable in this runtime')
        self.targets[row['key']].validate_documents(json.loads(self.store.artifacts.read_text(row['artifact'])))
        return self.store.review(identity, action)
