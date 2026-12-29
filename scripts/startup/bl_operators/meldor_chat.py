# SPDX-License-Identifier: GPL-3.0-or-later
"""AI Live text adapters. The worker has no application context or editor API."""
import contextlib
import http.client
import json
import math
import os
from pathlib import Path
import re
import shutil
import ssl
import subprocess
import sys
import tempfile
import threading
import unicodedata

FIELDS = {'op': {'type': 'string', 'enum': ['move','rotate','scale','select','reply']},
          'value': {'type':'array','items':{'type':'number'}}, 'reply':{'type':'string'}}
SCHEMA = {'type':'object','properties':FIELDS,'required':list(FIELDS),'additionalProperties':False}
RULES = """You are a Meldor 3D editor assistant. Respond in the user's language, briefly.
Propose at most ONE operation on the currently selected active object. Never claim it was applied.
Do not use any tools, read files or run commands. No scene context is provided beyond the text.
For move use XYZ scene-unit offsets (right +X, back +Y, up +Z), rotate XYZ degrees added,
scale XYZ positive factors. select means only the current object. For questions, ambiguous
instructions, unsupported actions, other targets or multiple steps use reply with an explanation.
For select and reply use an empty array. Never output code. Keep reply under 160 characters."""

def valid(data):
    if type(data) is not dict or set(data)!=set(FIELDS):
        raise ValueError('format')
    op,v,msg=data['op'],data['value'],data['reply']
    if op not in FIELDS['op']['enum'] or type(msg) is not str or len(msg)>600:
        raise ValueError('format')
    if type(v) is not list or len(v)!=(0 if op in ('select','reply') else 3):
        raise ValueError('format')
    if not all(type(x) in (int,float) and math.isfinite(x) and abs(x)<=100000 for x in v):
        raise ValueError('range')
    if op=='scale' and not all(.001<=x<=100 for x in v):
        raise ValueError('range')
    return dict(op=op,value=v,reply=' '.join(msg.split())[:240])

def local(prompt):
    s=unicodedata.normalize('NFKC',prompt).strip().lower()
    s=re.sub(r'\s+','',s).rstrip('。.!！')
    s=re.sub(r'^(?:これ|それ|選択中の物体|選択中のオブジェクト)を','',s)
    s=re.sub(r'(?:ください|下さい|お願い)$','',s)
    if s in ('select','選択','選択して'):
        return valid(dict(op='select',value=[],reply=''))
    number=r'([+-]?(?:\d+(?:\.\d+)?|\.\d+))'
    direction=re.fullmatch(r'(右|左|上|下|奥|手前)(?:へ|に)?'+number+r'(?:だけ)?(?:移動して|移動|動かして|ずらして)?',s)
    if direction:
        i,k={'右':(0,1),'左':(0,-1),'上':(2,1),'下':(2,-1),'奥':(1,1),'手前':(1,-1)}[direction[1]]
        v=[0,0,0]
        v[i]=float(direction[2])*k
        return valid(dict(op='move',value=v,reply=''))
    match=re.fullmatch(r'([xyz])軸?(?:方向)?(?:に|へ|で|を中心に|周りに|まわりに)?'+number+r'(度|°)?(移動して|移動|動かして|回転して|回転|回して)?',s)
    if match:
        turn=match[4] in ('回転して','回転','回して')
        if not match[4] or (match[3] and not turn):
            raise ValueError('ambiguous')
        v=[0,0,0]
        v['xyz'.index(match[1])]=float(match[2])
        return valid(dict(op='rotate' if turn else 'move',value=v,reply=''))
    # Dimensions refer to the object's local axes. Require an explicit
    # factor so an absolute length is never mistaken for a multiplier.
    dim=re.fullmatch(r'(幅|奥行き|高さ|[xyz]軸?(?:方向)?)(?:だけ)?(?:を|に)?(?:'+number+r'倍|半分)(?:に)?(して|伸ばして|広げて|縮めて|拡大して|縮小して)?',s)
    english=re.fullmatch(r'scale\s+([xyz])\s+(?:by\s+)?'+number,unicodedata.normalize('NFKC',prompt).strip().lower())
    if dim or english:
        if dim:
            axis={'幅':'x','奥行き':'y','高さ':'z'}.get(dim[1],dim[1][0])
            factor=float(dim[2]) if dim[2] else .5
            if ((dim[3] in ('伸ばして','広げて','拡大して') and factor<=1)
                    or (dim[3] in ('縮めて','縮小して') and factor>=1)):
                raise ValueError('ambiguous')
        else:
            axis=english[1]
            factor=float(english[2])
        v=[1,1,1]
        v['xyz'.index(axis)]=factor
        return valid(dict(op='scale',value=v,reply=''))
    match=re.fullmatch(number+r'倍(?:に)?(?:して|拡大して|縮小して)?',s)
    if match:
        return valid(dict(op='scale',value=[float(match[1])]*3,reply=''))
    match=re.fullmatch(r'(move|rotate|scale)\s+'+number+r'\s+'+number+r'\s+'+number,prompt.strip().lower())
    if match:
        return valid(dict(op=match[1],value=list(map(float,match.groups()[1:])),reply=''))
    raise ValueError('unsupported')

def api(prompt,model,key):
    if not re.fullmatch(r'[a-zA-Z0-9._-]{1,80}',model) or not re.fullmatch(r'[!-~]{10,500}',key):
        raise ValueError('settings')
    body=json.dumps(dict(model=model,store=False,instructions=RULES,input=prompt,
        max_output_tokens=1200,text={'format':dict(type='json_schema',name='edit',strict=True,schema=SCHEMA)}))
    conn=http.client.HTTPSConnection('api.openai.com',context=ssl.create_default_context(),timeout=50)
    try:
        conn.request('POST','/v1/responses',body,{'Content-Type':'application/json','Authorization':'Bearer '+key})
        response=conn.getresponse()
        if response.status!=200:
            return {'error':'http '+str(response.status)}
        payload=json.loads(response.read(262144))
        if payload.get('status')!='completed':
            raise ValueError('incomplete')
        out,=[v['text'] for item in payload['output'] if item.get('type')=='message'
              for v in item['content'] if v.get('type')=='output_text']
        return valid(json.loads(out))
    finally:
        conn.close()

def _codex_executable():
    # Search explicit, absolute PATH entries without searching the project folder.
    for folder in os.get_exec_path():
        if os.path.isabs(folder):
            exe=shutil.which(os.path.join(folder,'codex.exe'))
            if exe:
                return exe
    if os.name!='nt':
        return None
    system=os.environ.get('SYSTEMROOT','')
    if not os.path.isabs(system):
        return None
    # The desktop app does not normally add its bundled CLI to PATH. Resolve
    # the current user's package only in the worker and only for Codex.
    ps=Path(system)/'System32/WindowsPowerShell/v1.0/powershell.exe'
    query=('[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false); '
           '(Get-AppxPackage -Name OpenAI.Codex -ErrorAction Stop | '
           'Select-Object -First 1).InstallLocation')
    try:
        folder=subprocess.check_output(
            [ps,'-NoProfile','-NonInteractive','-Command',query],
            cwd=ps.parent,stdin=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
            timeout=8,creationflags=subprocess.CREATE_NO_WINDOW
        ).decode('utf-8-sig').strip()
        exe=Path(folder)/'app/resources/codex.exe'
        if exe.is_absolute() and exe.is_file():
            return str(exe)
    except (OSError,ValueError,subprocess.SubprocessError):
        pass
    return None


def codex(action,prompt):
    exe=_codex_executable()
    if not exe:
        return {'error':'cli'}
    env={k:v for k,v in os.environ.items() if k.upper() in {
        'SYSTEMROOT','WINDIR','PROGRAMFILES','PROGRAMFILES(X86)','LOCALAPPDATA','APPDATA',
        'PATHEXT','USERPROFILE','HOME','CODEX_HOME','PATH','TEMP','TMP','SYSTEMDRIVE',
        'PROGRAMDATA','COMSPEC','USERNAME','USERDOMAIN','OS','PROCESSOR_ARCHITECTURE'}}
    owned = (__name__ == '__main__' and os.name == 'nt' and action == 'ask'
             and sys.argv[1:] == ['--editor-owned-cwd'])
    directory = (contextlib.nullcontext(os.getcwd()) if owned
                 else tempfile.TemporaryDirectory(prefix='meldor-'))
    with directory as tmp:
        def run(args,stdin=b'',timeout=15):
            return subprocess.run([exe,*args],input=stdin,cwd=tmp,env=env,timeout=timeout,
                capture_output=True,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        def status():
            r=run(['login','status'])
            return r.returncode==0 and b'logged in using chatgpt' in (r.stdout+r.stderr).lower()
        if not status():
            if action!='login' or run(['login'],timeout=160).returncode or not status():
                return {'error':'login'}
        if action in ('status','login'):
            return {'connected':True}
        if action != 'ask':
            return {'error': 'request'}
        result = isolated(exe, env, tmp, prompt, RULES, SCHEMA)
        if result in ({'error': 'login'}, {'error': 'isolation'}):
            return result
        return valid(result)


def isolated(exe, env, directory, prompt, rules, schema):
    args = [exe, 'app-server', '--stdio', '--forced-login-method', 'chatgpt',
            '--disable', 'apps', '--disable', 'hooks', '--disable', 'plugins',
            '--disable', 'memories', '--disable', 'shell_tool', '--disable', 'unified_exec',
            '-c', 'web_search="disabled"', '-c', 'model_provider="openai"']
    with subprocess.Popen(args, cwd=directory, env=env, stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)) as proc:
        def write(message):
            proc.stdin.write(json.dumps(message, ensure_ascii=False).encode('utf8') + b'\n')
            proc.stdin.flush()

        def read():
            line = proc.stdout.readline(2097153)
            if not line or len(line) > 2097152:
                raise ValueError('connection')
            msg = json.loads(line)
            if 'method' in msg and 'id' in msg:
                raise ValueError('unexpected server request')
            return msg

        def call(index, method, **params):
            write(dict(id=index, method=method, params=params))
            while True:
                msg = read()
                if msg.get('id') != index:
                    continue
                if 'error' in msg:
                    raise ValueError(method)
                return msg['result']

        timer = threading.Timer(100, proc.kill)
        timer.start()
        try:
            call(1, 'initialize', clientInfo=dict(name='meldor_live', title='Meldor AI Live',
                                                  version='0.28.4'),
                 capabilities=dict(experimentalApi=True))
            write(dict(method='initialized', params={}))
            info = call(2, 'account/read', refreshToken=False)
            if (info.get('account') or {}).get('type') != 'chatgpt':
                return {'error': 'login'}
            start = call(3, 'thread/start', cwd=str(directory), ephemeral=True,
                         isolatedDynamicTools=True, dynamicTools=[], environments=[],
                         baseInstructions=rules, developerInstructions='Return the requested JSON object.',
                         modelProvider='openai', sandbox='read-only', approvalPolicy='never')
            thread = start['thread']
            if (start.get('isolatedDynamicTools') is not True
                    or start.get('modelProvider') != 'openai'
                    or start.get('approvalPolicy') != 'never'
                    or thread.get('ephemeral') is not True
                    or thread.get('turns')):
                return {'error': 'isolation'}
            tid = thread['id']
            data = [dict(type='text', text=prompt, text_elements=[])]
            turn = call(4, 'turn/start', threadId=tid, input=data, outputSchema=schema,
                        environments=[])['turn']['id']
            answer = None
            while True:
                msg = read()
                params = msg.get('params') or {}
                if params.get('threadId') != tid:
                    continue
                if msg.get('method') == 'item/completed' and params.get('turnId') == turn:
                    item = params['item']
                    if item['type'] == 'agentMessage' and item.get('phase') != 'commentary':
                        answer = item['text']
                if msg.get('method') == 'turn/completed' and params['turn']['id'] == turn:
                    if params['turn']['status'] != 'completed' or not answer or len(answer) > 8192:
                        raise ValueError('incomplete')
                    return json.loads(answer)
        finally:
            timer.cancel()
            try:
                proc.stdin.close()
                proc.wait(timeout=3)
            except (OSError, subprocess.TimeoutExpired):
                proc.kill()
                proc.wait(timeout=5)



def worker(req):
    if req['provider']=='CODEX':
        return codex(req['action'],req['prompt'])
    if req['provider']=='API' and req['action']=='ask':
        return api(req['prompt'],req['model'],req['key'])
    raise ValueError('provider')

if __name__=='__main__':
    try:
        result=worker(json.loads(sys.stdin.buffer.read(4096)))
    except Exception:
        result={'error':'request'}
    sys.stdout.buffer.write(json.dumps(result,ensure_ascii=True).encode('ascii'))
