"""Codex app-server (stdio JSON-RPC) adapter. No access to existing Codex GUI windows.
All turns started here default to read-only sandbox. Single-process, local prototype.
"""
from __future__ import annotations
import json
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

STATUSES = {"idle", "running", "complete", "approval", "error", "unknown", "disconnected", "unassigned"}


def status_from_runtime(status: dict | None) -> str:
    if not isinstance(status, dict):
        return 'unknown'
    tp = status.get('type')
    if tp == 'active':
        if 'waitingOnApproval' in (status.get('activeFlags') or []):
            return 'approval'
        return 'running'
    if tp == 'idle':
        return 'idle'
    if tp == 'systemError':
        return 'error'
    return 'unknown'


class Bridge:
    def __init__(self, cwd: str | None = None):
        self.cwd = cwd or str(Path(__file__).resolve().parent / 'test-workspace')
        Path(self.cwd).mkdir(exist_ok=True)
        self.lock = threading.RLock()
        self.write_lock = threading.Lock()
        self.proc = None
        self.active = False
        self.ready = False
        self.closed = False
        self.busy = set()
        self.rejected_models = set()
        self.error = '尚未连接 Codex App Server'
        self.next_id = 1
        self.waiters: dict[int, dict] = {}
        self.slots = [{'title': f'任务 {i + 1}', 'threadId': None, 'status': 'unassigned',
                       'message': '', 'error': '', 'turnId': None, 'revision': 0} for i in range(6)]
        self.pending: dict[str, dict] = {}
        self.items: dict[str, dict] = {}
        self.events = []

    def _log(self, msg):
        with self.lock:
            self.events.append(time.strftime('%H:%M:%S ') + str(msg)[:300])
            self.events = self.events[-25:]

    def start(self, command: list[str] | None = None):
        command = command or ['codex', 'app-server']
        if shutil.which(command[0]) is None and not Path(command[0]).exists():
            self.error = f'找不到 {command[0]}，请先安装/配置 Codex CLI'
            self._log(self.error)
            return
        try:
            env = os.environ.copy()
            db = Path(self.cwd).parent / '.runtime' / 'sqlite'
            db.mkdir(parents=True, exist_ok=True)
            env['CODEX_SQLITE_HOME'] = str(db)
            with self.lock:
                if self.closed:
                    return
                self.proc = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                             stderr=subprocess.PIPE, text=True, encoding='utf-8',
                                             errors='replace', bufsize=1, cwd=self.cwd, env=env)
                self.active = True
            threading.Thread(target=self._reader, daemon=True).start()
            threading.Thread(target=self._stderr, daemon=True).start()
            result = self.request('initialize', {
                'clientInfo': {'name': 'xiaochaling_sixlights', 'title': '小茶灵远程六灯', 'version': '0.1.0'}
            }, timeout=60)
            if 'error' in result:
                raise RuntimeError(result['error'])
            self._send({'method': 'initialized', 'params': {}})
            with self.lock:
                self.ready = self.active
                if self.ready:
                    self.error = ''
            self._log('已连接 Codex App Server')
        except Exception as exc:
            self.error = 'Codex 初始化失败: ' + str(exc)
            self._disconnect(self.error)
            if self.proc and self.proc.poll() is None:
                self.proc.terminate()

    def _stderr(self):
        try:
            for line in self.proc.stderr:
                if 'sqlite' in line.lower() and 'error' in line.lower():
                    self._log('Codex 无法打开本地状态数据库')
                elif 'error:' in line.lower() and ('os error 5' in line.lower() or 'access is denied' in line.lower()):
                    self._log('Windows 拒绝了 App Server 的本地访问')
        except Exception:
            pass

    def _reader(self):
        try:
            for line in self.proc.stdout:
                try:
                    msg = json.loads(line)
                    self._handle(msg)
                except json.JSONDecodeError:
                    self._log('Codex 发来非 JSON 消息（已忽略）')
        except Exception as exc:
            self._log('Codex 读取异常: ' + str(exc))
        finally:
            self._disconnect('Codex App Server 已断开')

    def _disconnect(self, why):
        with self.lock:
            self.active = False
            self.ready = False
            self.error = why
            for s in self.slots:
                if s['threadId']:
                    s['status'] = 'disconnected'
            self.pending.clear()  # never allow approval on stale connection
            for waiter in self.waiters.values():
                waiter['response'] = {'error': 'Codex disconnected'}
                waiter['event'].set()
            self.waiters.clear()
            self._log(why)

    def _send(self, msg):
        if not self.proc or self.proc.poll() is not None:
            raise RuntimeError('Codex 进程不可用')
        with self.write_lock:
            self.proc.stdin.write(json.dumps(msg, ensure_ascii=False) + '\n')
            self.proc.stdin.flush()

    def request(self, method: str, params: dict, timeout=15) -> dict:
        with self.lock:
            if not self.active:
                raise RuntimeError(self.error)
            rid = self.next_id
            self.next_id += 1
            waiter = {'event': threading.Event(), 'response': None}
            self.waiters[rid] = waiter
        try:
            self._send({'id': rid, 'method': method, 'params': params})
            if not waiter['event'].wait(timeout):
                raise TimeoutError(f'{method} 等待 Codex 超时')
            return waiter['response'] or {'error': 'Codex 返回空响应'}
        finally:
            with self.lock:
                self.waiters.pop(rid, None)

    def _slot(self, thread_id):
        if not thread_id:
            return None
        return next((s for s in self.slots if s['threadId'] == thread_id), None)

    def _handle(self, msg: dict):
        with self.lock:
            # An id on a server->client approval request is not a response to our RPC.
            if 'id' in msg and 'method' not in msg:
                waiter = self.waiters.get(msg['id'])
                if waiter:
                    waiter['response'] = msg
                    waiter['event'].set()
                return
            method = msg.get('method', '')
            p = msg.get('params') or {}
            tid = p.get('threadId') or (p.get('thread') or {}).get('id')
            s = self._slot(tid)
            incoming_turn = p.get('turnId') or (p.get('turn') or {}).get('id')
            if s and incoming_turn and s['turnId'] and incoming_turn != s['turnId'] and method != 'turn/started':
                return
            if method == 'item/started' and s:
                item = p.get('item') or {}
                if item.get('type') in ('commandExecution', 'fileChange') and item.get('id'):
                    self.items[str(item['id'])] = item
            approval_types = {'item/commandExecution/requestApproval': '命令执行',
                              'item/fileChange/requestApproval': '文件修改',
                              'item/permissions/requestApproval': '额外权限'}
            if method in approval_types and s and 'id' in msg:
                key = str(msg['id'])
                item = self.items.get(str(p.get('itemId')), {})
                self.pending[key] = {'requestId': msg['id'], 'threadId': tid,
                    'type': approval_types[method], 'permissions': p.get('permissions') or {},
                    'command': p.get('command') or item.get('command') or '',
                    'cwd': p.get('cwd') or item.get('cwd') or '',
                    'network': p.get('networkApprovalContext') or {},
                    'grantRoot': p.get('grantRoot') or '',
                    'changes': item.get('changes') or [],
                    'reason': p.get('reason') or '', 'details': p.get('commandActions') or [],
                    'policyChange': p.get('proposedNetworkPolicyAmendments') or p.get('proposedExecpolicyAmendment') or [],
                    'availableDecisions': p.get('availableDecisions') or [],
                    'turnId': p.get('turnId'), 'itemId': p.get('itemId')}
                s['status'] = 'approval'
                self._log('收到审批请求 ' + key)
            elif method == 'thread/status/changed' and s:
                mapped = status_from_runtime(p.get('status'))
                # completion is determined by turn/completed, not by idle status.
                if mapped == 'idle' and s['status'] in ('complete', 'error', 'running', 'approval'):
                    return
                if any(x['threadId'] == tid for x in self.pending.values()):
                    s['status'] = 'approval'
                else:
                    s['status'] = mapped
            elif method == 'turn/started' and s:
                s['status'] = 'running'
                s['turnId'] = (p.get('turn') or {}).get('id')
                s['message'] = ''
                s['error'] = ''
                self._log(f"{s['title']} · Codex 已开始执行")
            elif method == 'turn/completed' and s:
                turn = p.get('turn') or {}
                result = turn.get('status')
                s['status'] = {'completed': 'complete', 'failed': 'error', 'interrupted': 'interrupted'}.get(result, 'unknown')
                self.pending = {k: v for k, v in self.pending.items() if v['threadId'] != tid}
                if result != 'completed':
                    s['error'] = ((turn.get('error') or {}).get('message') or f'任务结束状态: {result}')[:1000]
                    self._note_model_error(s)
                self._log(f"{s['title']} · Codex 结束状态 {result}")
            elif method == 'item/agentMessage/delta' and s:
                s['message'] = (s['message'] + str(p.get('delta') or ''))[-3500:]
            elif method == 'item/completed' and s:
                item = p.get('item') or {}
                self.items.pop(str(item.get('id')), None)
                if item.get('type') == 'agentMessage' and item.get('text'):
                    s['message'] = item['text'][-3500:]
            elif method == 'error' and s and not p.get('willRetry'):
                s['status'] = 'error'
                s['error'] = str((p.get('error') or {}).get('message') or 'Codex 发生错误')[:1000]
                self._note_model_error(s)
            elif method == 'serverRequest/resolved':
                rid = p.get('requestId')
                if rid is not None:
                    self.pending.pop(str(rid), None)
                    # leave status to next runtime event, but don't leave orange forever
                    if s and s['status'] == 'approval':
                        s['status'] = 'approval' if any(x['threadId'] == tid for x in self.pending.values()) else 'running'

            elif 'method' in msg and 'id' in msg:
                self._send({'id': msg['id'], 'error': {'code': -32601, 'message': 'Unsupported request'}})

    def create(self, index: int):
        with self.lock:
            if not self.ready:
                raise RuntimeError('Codex 尚未就绪')
            if self.slots[index]['threadId'] or index in self.busy:
                raise ValueError('该任务位已绑定，请先选择其他空位')
            self.busy.add(index)
        try:
            return self._create(index)
        finally:
            with self.lock:
                self.busy.discard(index)

    def _note_model_error(self, slot):
        model = slot.get('model')
        if model and 'model_not_found' in slot['error']:
            self.rejected_models.add(model)
            slot['error'] = f'当前登录无法使用 {model}。请选一个空任务位创建新会话后重试。'

    def _select_model(self):
        override = os.environ.get('SIXLIGHTS_CODEX_MODEL', '').strip()
        if override:
            return override
        response = self.request('model/list', {'limit': 50, 'includeHidden': False})
        with self.lock:
            rejected = set(self.rejected_models)
        candidates = [
            entry for entry in (response.get('result') or {}).get('data', [])
            if entry.get('model') and not entry.get('hidden') and entry['model'] not in rejected
            and 'text' in (entry.get('inputModalities') or ['text'])
        ]
        if not candidates:
            raise RuntimeError('Codex 未返回可用模型。请核对登录状态和账户模型权限。')
        return next((entry['model'] for entry in candidates if entry.get('isDefault')),
                    candidates[0]['model'])

    def _create(self, index):
        model = self._select_model()
        response = self.request('thread/start', {'cwd': self.cwd, 'sandbox': 'read-only',
                                'model': model,
                                'approvalPolicy': 'on-request', 'approvalsReviewer': 'user', 'ephemeral': True})
        if response.get('error'):
            raise RuntimeError(str(response['error']))
        th = (response.get('result') or {}).get('thread') or {}
        tid = th.get('id')
        if not tid:
            raise RuntimeError('Codex 没有返回 thread.id')
        with self.lock:
            s = self.slots[index]
            s.update({'threadId': tid, 'model': model, 'title': 'Codex 测试 ' + str(index + 1),
                      'status': status_from_runtime(th.get('status')), 'message': '', 'error': ''})
        return tid

    def send_text(self, index: int, text: str, revision=None):
        if not text.strip() or len(text) > 4000:
            raise ValueError('请输入不超过 4000 字的内容')
        with self.lock:
            s = self.slots[index]
            if not s['threadId']:
                raise ValueError('请先创建测试会话')
            if revision is not None and (type(revision) is not int or revision != s['revision']):
                raise ValueError('此草稿已提交或任务状态已更新，请刷新核对')
            if not self.ready or index in self.busy or s['status'] not in ('idle', 'unassigned', 'complete', 'error', 'interrupted'):
                raise ValueError('当前状态不能开始新任务')
            tid = s['threadId']
            self.busy.add(index)
            s['revision'] += 1
            s['turnId'] = None
            s['status'] = 'submitting'
            s['error'] = ''
            s['message'] = ''
        try:
            response = self.request('turn/start', {
                'threadId': tid, 'input': [{'type': 'text', 'text': text}],
                'cwd': self.cwd, 'approvalPolicy': 'on-request', 'approvalsReviewer': 'user',
                'sandboxPolicy': {'type': 'readOnly'}
            })
            if response.get('error'):
                raise RuntimeError(str(response['error']))
            with self.lock:
                self.slots[index]['turnId'] = ((response.get('result') or {}).get('turn') or {}).get('id')
            return response
        except Exception as exc:
            with self.lock:
                if self.active and s['status'] == 'submitting':
                    s['status'] = 'unknown' if isinstance(exc, TimeoutError) else 'error'
                    s['error'] = str(exc)[:1000]
            raise
        finally:
            with self.lock:
                self.busy.discard(index)

    def decide(self, index: int, request_id: str, decision: str):
        if decision not in ('accept', 'decline'):
            raise ValueError('仅允许本次批准或拒绝')
        with self.lock:
            s = self.slots[index]
            p = self.pending.get(str(request_id))
            if not p or p['threadId'] != s['threadId']:
                raise ValueError('审批不存在、已过期或不属于当前任务')
            if decision == 'accept' and (p['type'] != '命令执行' or not p['command'] or p['network']):
                raise ValueError('缺少明确命令预览，或属于网络/文件权限请求；安全起见本测试版仅允许拒绝')
            if decision == 'accept' and p.get('policyChange'):
                raise ValueError('含权限规则变更，本版只允许拒绝')
            if p['availableDecisions'] and decision not in p['availableDecisions']:
                raise ValueError('Codex 不支持此次决定')
            if not self.ready or not self.active or self.proc.poll() is not None:
                raise RuntimeError('已断开，拒绝发送审批')
            # consume before send to prevent duplicate approvals
            self.pending.pop(str(request_id))
            try:
                result = {'permissions': {}, 'scope': 'turn'} if p['type'] == '额外权限' else {'decision': decision}
                self._send({'id': p['requestId'], 'result': result})
                if s['status'] == 'approval':
                    s['status'] = 'approval' if any(x['threadId'] == s['threadId'] for x in self.pending.values()) else 'unknown'
                self._log(f'手动审批已发送: {decision}')
            except Exception:
                self._disconnect('审批发送失败；需重新确认连接')
                raise

    def snapshot(self):
        with self.lock:
            return {'connected': self.ready and self.active and not (self.proc and self.proc.poll() is not None),
                    'error': self.error, 'slots': [dict(s) for s in self.slots],
                    'approvals': [dict(p) for p in self.pending.values()],
                    'events': list(self.events[-12:])}

    def close(self):
        with self.lock:
            self.closed = True
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self._disconnect('已主动停止')
        if self.proc:
            for stream in (self.proc.stdin, self.proc.stdout, self.proc.stderr):
                if stream and not stream.closed:
                    try: stream.close()
                    except OSError: pass
