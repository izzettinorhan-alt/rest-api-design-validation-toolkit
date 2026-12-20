"""Real local curl observations; no live credentials or external targets."""
import json
import subprocess
import tempfile
from pathlib import Path
from gateway_model import Origin, gateway_handler, server
from h2_wire_probe import probe as h2_probe
from h3_timeout_probe import probe as h3_probe

FORMAT = ('%{http_version}\t%{http_code}\t%{time_connect}\t'
          '%{time_starttransfer}\t%{time_total}\t%{size_download}')


def observe(port,path,fail=False):
    with tempfile.TemporaryDirectory() as tmp:
        dest=Path(tmp)/'body'
        cmd=['curl','-q','--noproxy','*','--http1.1','--silent','--show-error',
             '--max-time','2','--output',str(dest),'--write-out',FORMAT]
        if fail:
            cmd.append('--fail')
        cmd.append(f'http://127.0.0.1:{port}{path}')
        r=subprocess.run(cmd,capture_output=True,text=True,timeout=4)
        version,code,connect,first,total,size=r.stdout.split('\t')
        return dict(version=version,code=int(code),exit=r.returncode,
                    connect=float(connect),first=float(first),total=float(total),
                    download=float(size),stored_bytes=dest.stat().st_size if dest.exists() else 0,
                    stderr=r.stderr.strip())


def run():
    result={}
    with server(Origin) as origin:
        with server(gateway_handler(origin)) as gateway:
            for name,port,path,fail,expected in [
                ('direct_ok',origin,'/observe',False,(200,0)),
                ('direct_404',origin,'/missing',False,(404,0)),
                ('direct_404_fail',origin,'/missing',True,(404,22)),
                ('direct_truncated',origin,'/truncated',False,(200,18)),
                ('gateway_truncated',gateway,'/truncated',False,(502,0)),
                ('gateway_slow',gateway,'/slow',False,(504,0)),
            ]:
                o=observe(port,path,fail)
                if (o['code'],o['exit'])!=expected or o['version']!='1.1':
                    raise RuntimeError(f'{name}: {o}')
                result[name]=o
    result['h2_single_stream']=h2_probe()
    result['h3_silent_peer']=h3_probe()
    return result


if __name__=='__main__':
    print(json.dumps(run(),indent=2))
