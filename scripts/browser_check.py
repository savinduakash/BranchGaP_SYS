"""Optional real-Chrome smoke test. Uses a temporary profile and isolated synthetic workspace.
Requires the Python `websockets` package and an installed Google Chrome executable.
"""
import base64
import json
import os
from pathlib import Path
import socket
import subprocess
import tempfile
import time
import urllib.request
from websockets.sync.client import connect

ROOT=Path(__file__).resolve().parent.parent
LOCAL_HTTP=urllib.request.build_opener(urllib.request.ProxyHandler({}))

def free_port():
    with socket.socket() as s:s.bind(('127.0.0.1',0));return s.getsockname()[1]

class Browser:
    def __init__(self,websocket):self.ws=websocket;self.sequence=0;self.errors=[];self.tile_requests=[]
    def call(self,method,params=None):
        self.sequence+=1;seq=self.sequence;self.ws.send(json.dumps({'id':seq,'method':method,'params':params or {}}))
        while True:
            message=json.loads(self.ws.recv(timeout=20))
            if message.get('method')=='Fetch.requestPaused':
                # Never exercise OSM's community tiles in automated tests.
                self.tile_requests.append(message['params']['request'])
                self.sequence+=1
                self.ws.send(json.dumps({'id':self.sequence,'method':'Fetch.failRequest','params':{'requestId':message['params']['requestId'],'errorReason':'AccessDenied'}}))
            if message.get('method')=='Runtime.exceptionThrown':self.errors.append(message)
            if message.get('id')==seq:
                if message.get('error'):raise RuntimeError(message['error'])
                return message.get('result',{})
    def js(self,expression):
        result=self.call('Runtime.evaluate',{'expression':expression,'awaitPromise':True,'returnByValue':True})
        if result.get('exceptionDetails'):raise RuntimeError(result['exceptionDetails'])
        return result.get('result',{}).get('value')
    def wait(self,expression):
        deadline=time.time()+15
        while time.time()<deadline:
            if self.js(expression):return
            time.sleep(.1)
        raise AssertionError('Browser condition timed out: '+expression+' | '+str(self.js('({url:location.href,text:document.body?.innerText.slice(0,1200)})'))+' | errors '+str(self.errors))
    def fill(self,values):
        self.js('Object.entries('+json.dumps(values)+').forEach(([name,value])=>{const e=document.querySelector(`[name="${name}"]`);if(!e)throw Error(name);e.value=value;e.dispatchEvent(new Event("input",{bubbles:true}))})')
    def click(self,selector):self.js(f'document.querySelector({json.dumps(selector)}).click()')
    def screenshot(self,path):
        data=self.call('Page.captureScreenshot',{'format':'png','captureBeyondViewport':False})['data'];Path(path).write_bytes(base64.b64decode(data))


def main():
    output=ROOT/'docs/screenshots';output.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='branchgap-browser-') as temporary:
        temp=Path(temporary);port=free_port();debug=free_port()
        env={**os.environ,'PYTHONPATH':f'{ROOT}/.dependencies:{ROOT}','BRANCHGAP_STORAGE':str(temp/'storage'),'BRANCHGAP_TOKEN':'synthetic-browser-fixture-key','PORT':str(port)}
        logs=(temp/'server.log').open('w')
        server=subprocess.Popen(['python3','-m','api.main'],cwd=ROOT,env=env,stdout=logs,stderr=logs)
        chrome=None
        b=None
        try:
            for _ in range(100):
                try:
                    with LOCAL_HTTP.open(f'http://127.0.0.1:{port}/api/v1/health',timeout=.5) as r:
                        if r.status==200:break
                except OSError:time.sleep(.1)
            chrome=subprocess.Popen(['/usr/bin/google-chrome','--headless=new','--no-sandbox','--disable-gpu','--no-first-run','--no-proxy-server','--disable-dev-shm-usage',f'--user-data-dir={temp}/chrome',f'--remote-debugging-port={debug}','about:blank'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            target=None
            for _ in range(100):
                try:
                    with LOCAL_HTTP.open(f'http://127.0.0.1:{debug}/json',timeout=.5) as r:target=next(t for t in json.load(r) if t.get('type')=='page')
                    break
                except (OSError,IndexError,StopIteration):time.sleep(.1)
            if not target:raise RuntimeError('Chrome did not start')
            with connect(target['webSocketDebuggerUrl'],proxy=None,max_size=20_000_000) as ws:
                b=Browser(ws);b.call('Runtime.enable');b.call('Page.enable');b.call('Emulation.setDeviceMetricsOverride',{'width':1440,'height':1050,'deviceScaleFactor':1,'mobile':False})
                b.call('Fetch.enable',{'patterns':[{'urlPattern':'*://tile.openstreetmap.org/*','requestStage':'Request'}]})
                b.call('Page.navigate',{'url':f'http://127.0.0.1:{port}'})
                b.wait('Boolean(document.querySelector("#login-form"))')
                b.fill({'key':'synthetic-browser-fixture-key'});b.click('#login-form button');b.wait('document.body.innerText.includes("A clearer view")')
                b.screenshot(output/'overview.png')
                b.click('[data-action="new-study"]');b.wait('document.querySelector("#modal").open')
                b.fill({'title':'SYNTHETIC browser QA study','client':'Test fixture only','scope':'Kurunegala','budget':'50000','lat':'7.4863','lng':'80.3647'})
                b.click('#dialog-form [type=submit]');b.wait('Boolean(document.querySelector("#workspace-map"))')
                b.click('[data-action="add-site"]');b.fill({'label':'SYNTHETIC candidate','lat':'7.4863','lng':'80.3647','rent':'45000'});b.click('#dialog-form [type=submit]');b.wait('document.body.innerText.includes("SYNTHETIC candidate")&&!document.querySelector("#modal").open')
                b.click('[data-action="analyze"]');b.wait('document.body.innerText.includes("Insufficient data")')
                b.wait('Boolean(document.querySelector(".basemap-status"))')
                assert b.js('Boolean(workspaceMap)&&Object.values(workspaceMap._layers).every(l=>!l._url)'),'Failed tile layer was retained'
                assert b.tile_requests,'Expected intercepted tile requests'
                assert any(r.get('headers',{}).get('Referer')==f'http://127.0.0.1:{port}/' for r in b.tile_requests),b.tile_requests
                b.screenshot(output/'study.png')
                b.click('[data-evidence]');b.fill({'factor':'access','value':'Synthetic inspection fixture','score':'75','verification':'verified','source':'Synthetic evidence fixture','observed_at':'2026-11-01T10:00','rule':'Synthetic rubric used only for QA'});b.click('#dialog-form [type=submit]');b.wait('!document.querySelector("#modal").open')
                b.click('[data-action="analyze"]');b.wait('document.body.innerText.includes("20%")')
                b.click('[data-action="review"]');b.wait('document.querySelector("#modal").open');b.click('#dialog-form [type=submit]');b.wait('Boolean(document.querySelector("[data-action=report]"))')
                pdf=b.js('fetch(`/api/v1/studies/${selected}/report`,{headers:{"X-API-Key":key}}).then(async r=>({status:r.status,size:(await r.blob()).size}))')
                assert pdf['status']==200 and pdf['size']>1000,pdf
                b.click('[data-view="properties"]');b.click('[data-action="new-property"]');b.fill({'label':'SYNTHETIC property lead','lat':'7.4863','lng':'80.3647','area':'60','rent':'40000','source':'Synthetic fixture owner','usage_rights':'Synthetic QA permission'});b.click('#dialog-form [type=submit]');b.wait('document.body.innerText.includes("SYNTHETIC property lead")&&!document.querySelector("#modal").open')
                b.click('[data-check]');b.fill({'status':'verified','verified_at':'2026-11-12T18:00','evidence':'Synthetic direct confirmation for QA'});b.click('#dialog-form [type=submit]');b.wait('!document.querySelector("#modal").open')
                b.click('[data-view="data"]');b.click('[data-action="import"]');b.wait('document.querySelector("#modal").open')
                fixture=temp/'fixture.geojson';fixture.write_text(json.dumps({'type':'FeatureCollection','features':[{'type':'Feature','geometry':{'type':'Point','coordinates':[80.3647,7.4863]},'properties':{'name':'SYNTHETIC POI','@id':'node/fixture'}}]}))
                document=b.call('DOM.getDocument');node=b.call('DOM.querySelector',{'nodeId':document['root']['nodeId'],'selector':'input[type=file]'})['nodeId'];b.call('DOM.setFileInputFiles',{'nodeId':node,'files':[str(fixture)]})
                b.fill({'source':'Synthetic browser fixture','license':'Synthetic QA only','retrieved_at':'2026-11-01T10:00'});b.click('#dialog-form [type=submit]');b.wait('document.body.innerText.includes("Synthetic browser fixture")&&!document.querySelector("#modal").open')
                b.click('[data-action="new-anchor"]');b.fill({'label':'SYNTHETIC clinic anchor','category':'clinic','lat':'7.4863','lng':'80.3647','source':'Synthetic reusable clinic source','license':'Synthetic permission only','observed_at':'2026-11-01T10:00'});b.click('#dialog-form [type=submit]');b.wait('document.body.innerText.includes("Synthetic reusable clinic source")&&!document.querySelector("#modal").open')
                census=temp/'gn-fixture.csv'
                census.write_text('district_code,ds_code,gn_code,gn_name,ds_name,total_population,census_year,source\n'
                                  '61,03,05,SYNTHETIC GN,SYNTHETIC DS,500,2024,Synthetic QA fixture\n')
                subprocess.run(['python3','scripts/import_gn_census.py',str(census),'--version','synthetic-gn'],
                               cwd=ROOT,env=env,check=True,capture_output=True)
                b.click('[data-view="population"]');b.wait('Boolean(document.querySelector("#gn-upload"))')
                b.click('#gn-upload')
                gn_file=temp/'gn-fixture.geojson'
                gn_file.write_text(json.dumps({'type':'FeatureCollection','features':[
                    {'type':'Feature','id':'synthetic-gn','properties':{'gn_name':'SYNTHETIC GN','ds_name':'SYNTHETIC DS'},
                     'geometry':{'type':'Polygon','coordinates':[[[80.35,7.47],[80.38,7.47],[80.38,7.50],[80.35,7.50],[80.35,7.47]]]}}
                ]}))
                document=b.call('DOM.getDocument')
                node=b.call('DOM.querySelector',{'nodeId':document['root']['nodeId'],'selector':'input[type=file]'})['nodeId']
                b.call('DOM.setFileInputFiles',{'nodeId':node,'files':[str(gn_file)]})
                b.fill({'source':'Synthetic GN boundary fixture','license':'Synthetic QA only','retrieved_at':'2026-11-01T10:00'})
                b.click('#dialog-form [type=submit]');b.wait('document.body.innerText.includes("Synthetic GN boundary fixture")')
                b.click('#gn-propose')
                b.wait('document.querySelector("#gn-matches").innerText.includes("candidate")')
                b.click('[data-gn-preview]');b.wait('Boolean(document.querySelector("#gn-map .leaflet-overlay-pane path"))')
                b.click('[data-gn-decision]');b.wait('document.querySelector("#modal").open')
                b.fill({'status':'verified','reviewer':'Synthetic analyst','source':'Synthetic QA crosswalk',
                        'evidence':'Synthetic authoritative code evidence for the browser fixture'})
                b.click('[name=authority]');b.click('#dialog-form [type=submit]')
                b.wait('document.querySelector("#gn-matches")?.innerText.includes("verified")&&!document.querySelector("#modal").open')
                b.js('document.querySelector("[name=target]").selectedIndex=2')
                b.click('#gn-calculate button');b.wait('document.querySelector("#gn-result").innerText.includes("Verified-link estimate")')
                b.click('#gn-approve');b.fill({'reviewer':'Synthetic analyst','evidence':'Synthetic coverage reviewed in browser'})
                b.click('#dialog-form [type=submit]')
                b.wait('document.querySelector("#gn-saved")?.options.length>1&&!document.querySelector("#modal").open')
                b.js('document.querySelector("#gn-saved").selectedIndex=1;document.querySelector("#gn-saved").dispatchEvent(new Event("change"));true')
                b.wait('Boolean(document.querySelector("#gn-attach"))');b.click('#gn-attach')
                b.js('document.querySelector("[name=study]").selectedIndex=1')
                b.click('#dialog-form [type=submit]')
                b.wait('!document.querySelector("#modal").open')
                b.click('[data-view="reports"]');b.wait('document.body.innerText.includes("SYNTHETIC browser QA study")&&Boolean(document.querySelector("[data-download]"))')
                b.click('[data-view="studies"]');b.click('[data-action="new-study"]');b.fill({'title':'SYNTHETIC discovery QA','mode':'DISCOVERY_NO_SITE','lat':'7.4863','lng':'80.3647','budget':'50000'});b.click('#dialog-form [type=submit]');b.wait('Boolean(document.querySelector("[data-action=add-area]"))&&!document.querySelector("#modal").open')
                b.wait('document.body.innerText.includes("AUTOMATIC DISCOVERY")&&document.body.innerText.includes("Automatically discovered search zone")')
                assert b.js('state.studies.find(s=>s.id===selected).areas.some(a=>a.generated)'),'No areas generated from saved data'
                b.click('[data-action="discover"]');b.wait('document.body.innerText.includes("AUTOMATIC DISCOVERY")')
                b.click('[data-action="add-area"]');b.fill({'label':'SYNTHETIC market polygon','source':'Synthetic boundary reference','observed_at':'2026-11-01T10:00','geometry':json.dumps({'type':'Polygon','coordinates':[[[80.36,7.48],[80.37,7.48],[80.37,7.49],[80.36,7.49],[80.36,7.48]]]})});b.click('#dialog-form [type=submit]');b.wait('document.body.innerText.includes("SYNTHETIC market polygon")&&!document.querySelector("#modal").open')
                b.click('[data-action="analyze"]');b.wait('document.body.innerText.includes("No defensible area shortlist")')
                b.screenshot(output/'discovery.png')
                b.click('[data-action="shortlist"]');b.wait('document.querySelector("#modal").open');assert b.js('document.querySelector("#modal").innerText.includes("No verified matching property")');b.click('#close-modal')
                time.sleep(4.3)
                b.call('Emulation.setDeviceMetricsOverride',{'width':390,'height':844,'deviceScaleFactor':1,'mobile':True});b.click('[data-view="dashboard"]');b.wait('document.body.innerText.includes("A clearer view")');b.screenshot(output/'mobile.png')
                assert b.js('document.documentElement.scrollWidth<=window.innerWidth'),'Mobile layout overflows'
                b.click('#lock');b.click('[data-view="studies"]');assert b.js('Boolean(document.querySelector("#login-form"))'),'Locked workspace exposed private records'
                assert not b.errors,b.errors
                print('PASS: real Chrome login, study/candidate creation, map, analysis, evidence, review, PDF, report archive, property, availability, import, automatic discovery, reusable demand data, discovery polygons/abstention, GN import/review/map/catchment/attachment, mobile layout and lock. Screenshots: docs/screenshots/')
        except Exception:
            if b:
                try:b.screenshot(output/'failure.png')
                except Exception:pass
            print((temp/'server.log').read_text()[-3000:])
            raise
        finally:
            if chrome:chrome.terminate();chrome.wait(timeout=10)
            server.terminate();server.wait(timeout=10);logs.close()

if __name__=='__main__':main()
