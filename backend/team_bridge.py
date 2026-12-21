"""Codex stdio adapter for a private token file, for Macs without shell env."""
import json
import sys
import urllib.request
from pathlib import Path


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def main():
    client=urllib.request.build_opener(NoRedirect())
    for line in sys.stdin.buffer:
        msg=json.loads(line)
        if 'id' not in msg:
            continue
        try:
            token=(Path.home()/'.config/pvs-team/agent.token').read_text().strip()
            req=urllib.request.Request('https://www.wbdashboard.ru/team/mcp',data=line,
                headers={'Authorization':'Bearer '+token,'Content-Type':'application/json',
                         'Accept':'application/json, text/event-stream'})
            with client.open(req,timeout=60) as resp:
                result=json.load(resp)
        except Exception:
            result=dict(jsonrpc='2.0',id=msg['id'],error=dict(code=-32000,message='Проверь доступ PVS и подключение к серверу'))
        print(json.dumps(result,ensure_ascii=False),flush=True)


if __name__=='__main__':
    main()
