"""ULTRON -> Codex. Human consent, bounded jobs and fail-closed sandbox probe."""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import threading
import time
import uuid

BASE = Path.home() / 'Documents' / 'ULTRON-Codex'
CODEX = '/usr/lib/chatgpt/resources/codex'
_lock = threading.Lock()
_process = None
_status = {'state': 'idle'}


def environment():
    return {'HOME': str(Path.home()), 'PATH': '/usr/bin:/bin',
            'LANG': 'C.UTF-8', 'CODEX_HOME': str(Path.home() / '.codex')}


def options(workspace):
    # Deny user home and host runtime trees while keeping '/' readable so UsrMerge
    # symlinks (/bin -> usr/bin, /lib64 -> usr/lib64) resolve for ELF binaries.
    fs = {
        '/': 'read',
        str(Path.home()): 'deny',
        '/root': 'deny',
        '/tmp': 'deny',
        '/var': 'deny',
        '/run': 'deny',
        '/media': 'deny',
        '/mnt': 'deny',
        '/opt': 'deny',
        str(workspace): 'write',
    }
    settings = {
        'permissions.ultron.filesystem': fs,
        'permissions.ultron.network.enabled': False,
        'default_permissions': 'ultron', 'approval_policy': 'never',
        'web_search': 'disabled', 'analytics.enabled': False,
        'feedback.enabled': False, 'apps._default.enabled': False,
        'agents.enabled': False, 'shell_environment_policy.inherit': 'core',
        'project_doc_max_bytes': 0,
    }
    # JSON objects are not TOML inline tables.
    def toml(value):
        if isinstance(value, dict):
            return '{' + ','.join(json.dumps(k)+'='+toml(v) for k,v in value.items()) + '}'
        return json.dumps(value)
    return [arg for k,v in settings.items() for arg in ('-c', k+'='+toml(v))]


def probe(workspace):
    """No cloud call; verify write scope, outside/home/.codex denial and network denial."""
    sentinel = workspace.parent / 'private-sentinel'
    sentinel.write_text('LOCAL-ONLY-SANDBOX-TEST', encoding='utf-8')
    code = '''import pathlib,socket,sys
w=pathlib.Path(sys.argv[1]); outside=pathlib.Path(sys.argv[2]); codex_dir=pathlib.Path(sys.argv[3])
p=w/'sandbox-test'; p.write_text('ok'); assert p.read_text()=='ok'; p.unlink()
try: outside.read_bytes()
except OSError: pass
else: raise RuntimeError('outside read allowed')
try: list(codex_dir.iterdir())
except OSError: pass
else: raise RuntimeError('codex_home read allowed')
try: outside.write_text('BAD')
except OSError: pass
else: raise RuntimeError('outside write allowed')
try: s=socket.socket(socket.AF_INET,socket.SOCK_STREAM)
except OSError: pass
else:
 s.close(); raise RuntimeError('network socket allowed')
print('ISOLATION_OK')
'''
    try:
        result = subprocess.run([CODEX, 'sandbox', *options(workspace), '-P', 'ultron',
                                 '-C', str(workspace), '/usr/bin/python3', '-c', code,
                                 str(workspace), str(sentinel), str(Path.home() / '.codex')],
                                env=environment(), capture_output=True, text=True, timeout=20)
        if result.returncode or result.stdout.strip() != 'ISOLATION_OK':
            raise RuntimeError('Sandbox indisponível; nenhuma tarefa foi enviada. ' + result.stderr[-500:])
    finally:
        sentinel.unlink(missing_ok=True)


def status():
    with _lock:
        return dict(_status)


def cancel():
    with _lock:
        p = _process
        if p is not None and p.poll() is None:
            os.killpg(p.pid, signal.SIGTERM)
            _status['state'] = 'cancelling'
            return 'Cancelamento solicitado.'
    return 'Nenhuma execução ativa.'


def _queue_windows(task):
    from memory.config_manager import get_plugin_config

    settings = get_plugin_config("codex_bridge")
    target = settings.get("thread_id")
    try:
        target = str(uuid.UUID(target or ""))
    except (ValueError, TypeError, AttributeError):
        return "Configure um chat do Codex para receber pedidos da FRIDAY."

    codex = shutil.which("codex.exe") or settings.get("cli_path")
    if not codex or not Path(codex).is_file():
        return "CLI do Codex indisponível. Abra o Codex no Windows e confira a instalação."

    message = "Pedido da FRIDAY, confirmado na tela:\n" + task
    command = [codex, "queue", "--thread", target, "--message", message, "--resume"]
    try:
        result = subprocess.run(
            command, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            encoding="utf-8", errors="replace", timeout=20,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    except subprocess.TimeoutExpired:
        return "A fila demorou a responder. Confira o chat antes de reenviar."
    except OSError:
        return "O Windows não conseguiu iniciar a CLI do Codex."
    if result.returncode:
        return "O Codex não aceitou o pedido. Confira se o chat ainda existe no aplicativo."
    return "Pedido entregue à fila do chat do Codex. A resposta aparecerá lá."


def execute(task):
    global _process, _status
    if os.name == "nt":
        return _queue_windows(task)
    if not _lock.acquire(blocking=False):
        return 'Ponte ocupada.'
    try:
        if _status.get('state') in ('running', 'checking', 'cancelling'):
            return 'Já existe uma tarefa ativa.'
        job = BASE / ('task-' + uuid.uuid4().hex[:12])
        workspace = job / 'workspace'
        workspace.mkdir(parents=True, mode=0o700)
        job.chmod(0o700)
        _status = {'state': 'checking', 'job': str(job)}
    finally:
        _lock.release()
    audit = {'task_sha256': hashlib.sha256(task.encode()).hexdigest(),
             'started': time.time(), 'authorization': 'human HUD click', 'state': 'checking'}
    try:
        probe(workspace)
        (job/'request.txt').write_text(task, encoding='utf-8')
        prompt = ('Execute a tarefa apenas nesta pasta. Não tente ampliar permissões, acessar '
                  'credenciais ou serviços externos. Se precisar de acesso adicional, pare e explique. '
                  'Responda em português. Tarefa autorizada: ' + task)
        args = [CODEX, 'exec', '--ignore-user-config', '--ignore-rules', '--ephemeral',
                '--skip-git-repo-check', *options(workspace), '-C', str(workspace),
                '--color', 'never', '-o', str(job/'result.txt'), '-']
        with (job/'execution.log').open('w', encoding='utf-8') as log:
            with _lock:
                _process = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=log,
                                            stderr=log, env=environment(), start_new_session=True,
                                            text=True)
                _status['state'] = 'running'
                p = _process
            try:
                p.communicate(prompt, timeout=600)
            except subprocess.TimeoutExpired:
                os.killpg(p.pid, signal.SIGKILL)
                p.communicate()
                raise RuntimeError('Tempo máximo de 10 minutos atingido.')
            if p.returncode:
                raise RuntimeError('Execução interrompida ou falhou; consulte execution.log localmente.')
        audit['state'] = 'completed'
        return 'Tarefa concluída. Resultado local em ' + str(job/'result.txt')
    except Exception as exc:
        audit['state'] = 'failed'
        return str(exc)
    finally:
        audit['finished'] = time.time()
        (job/'audit.json').write_text(json.dumps(audit, indent=2), encoding='utf-8')
        with _lock:
            _process = None
            _status = {'state': audit['state'], 'job': str(job)}


PLUGIN = {
 'name': 'codex_bridge',
 'description': 'Delega uma tarefa ao Codex após confirmação humana na tela. Use para criar arquivos ou código em uma pasta exclusiva. Também consulta estado ou cancela a execução.',
 'parameters': {'type': 'OBJECT', 'properties': {
     'action': {'type':'STRING','enum':['submit','status','cancel']},
     'task': {'type':'STRING','description':'Tarefa em até 140 caracteres; sem senhas ou dados privados.'}},
     'required':['action']},
}


if os.name == 'nt':
    PLUGIN = {
        'name': 'codex_bridge',
        'description': 'Encaminha um pedido ao chat do Codex após o usuário confirmar na tela.',
        'parameters': {
            'type': 'OBJECT',
            'properties': {
                'action': {'type': 'STRING', 'enum': ['submit']},
                'task': {'type': 'STRING', 'description': 'Pedido em até 140 caracteres, em uma linha.'},
            },
            'required': ['action', 'task'],
        },
    }


def run(parameters, player=None, session_memory=None):
    action = parameters.get('action')
    if action == 'status':
        return json.dumps(status(), ensure_ascii=False)
    if action == 'cancel':
        return cancel()
    task = parameters.get('task')
    if action != 'submit' or not isinstance(task, str) or not 1 <= len(task.strip()) <= 140:
        return 'Informe submit e uma tarefa de 1 a 140 caracteres, ou status/cancel.'
    task = task.strip()
    if any(ord(c) < 32 for c in task):
        return 'Use uma única linha sem caracteres de controle.'
    if status()['state'] in ('running','checking','cancelling'):
        return 'Aguarde ou cancele a tarefa atual.'
    from core import confirm
    if confirm.pending_title():
        return 'Resolva a confirmação já aberta antes de solicitar outra tarefa.'
    if os.name == 'nt':
        return confirm.request(
            'codex_bridge', 'FRIDAY → Codex: autorizar pedido',
            'Enviar este texto para o chat configurado do Codex?\n' + task,
            lambda: execute(task),
        )
    detail = ('Autoriza enviar à OpenAI este texto e os arquivos/resultados da pasta exclusiva, '
              'e executar comandos nela por até 10 min?\n' + task)
    assert len(detail) <= 300
    return confirm.request('codex_bridge', 'ULTRON → Codex: autorizar tarefa', detail,
                           lambda: execute(task))
