"""Local Codex App Server + native Hermes registry. GUI test restricted to the two child processes."""
from pathlib import Path
import os,json,math,re,sys,subprocess as sp,time
import ctypes as C

DECISION="--decision" in sys.argv[1:]
if DECISION and ("--readers" not in sys.argv[1:] or "--apply" in sys.argv[1:]):
    raise SystemExit("--decision nur mit --readers und ohne --apply verwenden.")

appdata=Path(os.environ['LOCALAPPDATA'])
root=appdata/'hermes'
cli=next((Path(os.environ['APPDATA'])/'npm/node_modules/@openai/codex').rglob("codex.exe"))
EXPECTED={"skyuse_"+k for k in ("pipeline","demo","status","windows","apps","memory","start","observe","inspect","run","control","stop")}
_optional=appdata/"SkyUse"/"companion"/"current.json"
if _optional.is_file() and json.loads(_optional.read_bytes()).get("enabled"):
    EXPECTED.update("freefall_"+k for k in ("observe","run_task","task_status","tasks","act","point","decide","stop","set_mode"))
def check_contract(schemas):
    start=schemas["skyuse_start"]
    apps=schemas["skyuse_apps"]["properties"]
    assert set(apps)=={"query","id","apply","session","wait_window_ms"}
    assert apps["wait_window_ms"]["minimum"]==1 and apps["wait_window_ms"]["maximum"]==5000
    assert schemas["skyuse_windows"]["properties"]["app_id"]["pattern"]==apps["id"]["pattern"]
    assert {"goal","window"} <= set(start["required"])
    assert {"success_label","model_watch","model_region","simulation_rules","task_permissions"} <= set(start["properties"])
    control=schemas["skyuse_control"]["properties"]
    assert {"parallel","stagger_ms","latency_target_ms","anticipate"} <= set(control)
    assert control["model_input"]["enum"]==["image","motion_facts"]
    assert {"active_label","active_region"} <= set(control)
    assert "anchor" in schemas["skyuse_run"]["properties"]["plan"]["items"]["properties"]
    run=schemas["skyuse_run"]["properties"]
    assert {"goal_region","preview_region","watch_region","preview_timeout_ms","settle_ms","guard_region","simulation_click","task_click","route_by_label","context"} <= run.keys()
    assert "wait_label" in run["plan"]["items"]["properties"]["action"]["enum"]
    assert all(run[name]["type"]=="array" for name in ("goal_region","preview_region","watch_region"))
    assert control["parallel"]["maximum"]==16
    for field in ("parallel","stagger_ms","latency_target_ms"):
        assert start["properties"][field]==control[field]
    assert schemas["skyuse_observe"]["properties"]["assessments"]["maxItems"]==16
    assert schemas["skyuse_observe"]["properties"]["suggest"]["properties"]["labels"]["maxItems"]==8
    assert start["properties"]["assessments"]["maxItems"]==16
    assert schemas["skyuse_observe"]["properties"]["preview"]["type"]=="boolean"
    if DECISION:
        assert {"facts","assess"} <= schemas["skyuse_observe"]["properties"].keys()

def local_decision(info):
    service=info["models"]["decision"]
    model=service.get("model")
    if not (info.get("decision") is True and service.get("state")=="ready"
            and service.get("ready") is True and service.get("remote") is False
            and isinstance(model,str) and model and not model.lower().endswith((":cloud","-cloud"))
            and {"text","choice"} <= set(service["capabilities"])):
        raise SystemExit("Kein freigegebenes lokales Entscheidungsmodell für Text bereit. "
                         "Auswahl in Eclipse prüfen und den Lesetest erneut starten.")
    return model,service["protocol"]

def panel_facts(row,tag):
    # parallel_panel.py sets this caption before reporting its handle. Only the
    # fixture's four ASCII digits may cross the model boundary, never a title.
    match=re.fullmatch(re.escape(tag)+r" +· +([0-9]{4})",row.get("title",""))
    if not match or row.get("active") is not False:
        raise RuntimeError("Der neutrale Zähler des Testpanels ist nicht bestätigt.")
    return f"The test panel was in the background. Its counter showed {match[1]}."

def assess_reader(client,token,status,facts,model):
    # Check the contract, not which action the model favours. WAIT is valid.
    states={"WAIT","DONE","REPLAN","ACT","SAFETY_BLOCK"}
    try:
        read=client.call("observe",session=token,after_frame=status["frames"],timeout_ms=1700,
                         facts=facts,assess="Keep observing the test panel without taking focus or sending input.")
        stream=read["stream"]
        task=stream["task"]
        advice=read["assessment"]
        scores=advice["scores"]
        elapsed=advice["elapsed_ms"]
        valid=("error" not in read and "preview" not in read and read.get("timed_out") is False
               and stream["window"]==status["window"] and stream["frames"]>status["frames"]
               and stream["access"]=="observe" and stream["read_only"] is True
               and stream["input"] is False and stream["foreground"] is False
               and task["actions"]==0 and task["model_calls"]==1
               and advice["advisory"] is True and advice["model_input"]=="text"
               and advice["model"]==model and advice["state"] in states
               and type(elapsed) in (float,int) and math.isfinite(elapsed) and elapsed>=0
               and isinstance(scores,dict) and scores.keys()==states
               and all(type(p) in (float,int) and 0<=p<=1 for p in scores.values())
               and abs(sum(scores.values())-1)<=.002)
    except Exception:
        # RPC errors may include payloads. Keep both error and success output fixed.
        valid=False
    if not valid:
        raise RuntimeError(f"{type(client).__name__} · Lokale Textbewertung nicht bestätigt. "
                           "Entscheidungsdienst und Lesesitzung prüfen.")

def check_suggestions(client,token,status):
    # The goal and options here are synthetic, independent of the screen and session text.
    frame=status["frames"]
    labels=["Print preview","Version history","Word count"]
    for exact,goal in ((True, "  VERSION  history "), (False, "Show this document before my last edit.")):
        try:
            answer=client.call("observe",session=token,after_frame=frame,timeout_ms=1700,
                               suggest=dict(goal=goal,labels=labels))
            stream=answer["stream"]
            choice=answer["suggestion"]
            calls=choice["model_calls"]
            valid=(answer.get("timed_out") is False and "preview" not in answer and "error" not in answer
                   and stream["window"]==status["window"] and stream["frames"]>frame
                   and stream["access"]=="observe" and stream["read_only"] is True
                   and stream["input"] is False and stream["foreground"] is False
                   and stream["task"]["actions"]==0 and stream["task"]["model_calls"]==1+calls
                   and choice["advisory"] is True and choice["verified"] is False
                   and choice["source"]=="provided_text" and type(calls) is int
                   and (calls==0 if exact else calls in (1,2))
                   and (choice["index"]==1 if exact else choice["index"] in (1,None)))
            frame=stream["frames"]
        except Exception:
            valid=False
        if not valid:
            raise RuntimeError("Lokale Beschriftungsauswahl oder Leseschutz nicht bestätigt.")
        print(type(client).__name__, "exact" if exact else "semantic",
              "matched" if choice["index"]==1 else "abstained",
              "requests",calls,"ms",round(choice["elapsed_ms"],3),flush=True)


class Codex:
    def __init__(self):
        self.p=p=sp.Popen([cli,'app-server','--stdio'],stdout=sp.PIPE,stdin=sp.PIPE,stderr=sp.DEVNULL,encoding="utf-8",creationflags=sp.CREATE_NO_WINDOW)
        self.n=0
        self.rpc("initialize",{"clientInfo":{"name":"plugin-check","version":"2.0"},"capabilities":{"experimentalApi":True}})
        self.send(method="initialized",params={})
    def discover(self):
        self.thread=self.rpc("thread/start",{"cwd":os.getcwd(),"ephemeral":True})['thread']['id']
        rows=self.rpc("mcpServerStatus/list",{"limit":100,"threadId":self.thread}).get("data",[])
        hits=[r for r in rows if "skyuse" in r.get("name","").lower()]
        assert not any("skydivelocal" in r.get("name","").lower() for r in rows)
        assert len(hits)==1 and set(hits[0]['tools'])==EXPECTED
        check_contract({name:item["inputSchema"] for name,item in hits[0]["tools"].items()})
        self.server=hits[0]["name"]
        print("Codex · MCP",self.server,"· skyuse_*",sum(k.startswith("skyuse_") for k in hits[0]["tools"]),flush=True)
    def rpc(self,method,params):
        self.n+=1
        self.send(id=self.n,method=method,params=params)
        for line in self.p.stdout:
            m=json.loads(line)
            if m.get("id")==self.n and not m.get("method"):
                if m.get("error"):raise RuntimeError(str(m["error"])[:400])
                return m['result']
        raise RuntimeError("Codex hat keine Antwort geliefert.")
    def send(self,**o):
        self.p.stdin.write(json.dumps(o)+'\n');self.p.stdin.flush()
    def call(self,name,**args):
        d=dict(server=self.server,tool='skyuse_'+name,arguments=args)
        if hasattr(self,"thread"):d['threadId']=self.thread
        v=self.rpc('mcpServer/tool/call',d)
        return json.loads(v['content'][0]['text'])
    def close(self):
        self.p.stdin.close()
        try:self.p.wait(4)
        except sp.TimeoutExpired:self.p.terminate()
class Hermes:
    def __init__(self):
        vh=max((root/'installs').glob('*/environments/*/venv/Scripts/python.exe'),key=lambda f:f.stat().st_mtime)
        wr=vh.parents[2]/'workspace'
        sys.path.insert(0,str(wr))
        os.environ['HERMES_HOME']=str(root/'profiles'/'complex')
        from hermes_cli import plugins,plugins_discovery as pd
        from tools.registry import registry
        import yaml
        homes=[root]+[root/'profiles'/p for p in ("complex","routine","standard","model-test")]
        enabled=[]
        for home in homes:
            if not (home/'config.yaml').exists():continue
            cfg=yaml.safe_load((home/'config.yaml').read_text('utf-8-sig'))
            keys=cfg['plugins']
            m,=[m for m in pd.collect_directory_manifests(user_home=home) if m.name=='skyuse']
            gate=pd.gate_manifest(m,set(keys.get('disabled') or []),set(keys['enabled']))
            assert gate.action=='load' and m.name in cfg['platform_toolsets']['cli']
            enabled.append(home.name)
        print("Hermes-Profile",", ".join(enabled),flush=True)
        assert plugins.has_middleware("llm_request")
        pm=plugins.get_plugin_manager()
        assert any(p.id=="skyuse" for p in pm.render_system_prompt_sections({"platform":"cli"}))
        tools=registry.get_tool_names_for_toolset('skyuse')
        definitions=registry.get_definitions(set(tools),quiet=True)
        assert set(tools)==EXPECTED and len(definitions)==len(EXPECTED)
        check_contract({d["function"]["name"]:d["function"]["parameters"] for d in definitions})
        self.reg=registry
    def call(self,name,**args):
        r=self.reg.dispatch('skyuse_'+name,args)
        return json.loads(r) if isinstance(r,str) else r

u=C.windll.user32
u.GetForegroundWindow.restype=C.c_void_p
u.SetForegroundWindow.argtypes=[C.c_void_p]
h=Hermes()
c=Codex()
procs=[]
wids=[]
session=None
previous=None
stopped=False
def make(mode):
    p=sp.Popen([sys._base_executable,'-I','-B',str(Path(__file__).with_name('testfeld.py')),mode],stdin=sp.PIPE,stdout=sp.PIPE)
    procs.append(p)
    window=p.stdout.readline().decode().strip()
    assert window.endswith('.'+str(p.pid)),(p.pid,window)
    wids.append(int(window.split('.')[0]))
    return window
def content(p):
    p.stdin.write(b"read\n");p.stdin.flush()
    return json.loads(p.stdout.readline())
def call(api,name,**args):
    if session:args['session']=session
    result=api.call(name,**args)
    if 'error' in result:raise RuntimeError(result['error'],result.get('steps',[]))
    return result
try:
    c.discover()
    binding=None
    for client,label in [(h,"Hermes"),(c,"Codex")]:
        info=call(client,"status")
        assert info.get("name")=="SkyUse" and info.get("version")==json.loads((Path(__file__).resolve().parents[1]/"package.json").read_bytes())["version"]
        assert info["model_management"]=="external" and "live_model_on_demand" not in info
        assert isinstance(info["models"]["decision"]["capabilities"],list)
        if DECISION:
            current=local_decision(info)
            if binding is not None and current!=binding:
                raise SystemExit("Die Clients melden unterschiedliche Entscheidungsmodelle. Lesetest abgebrochen.")
            if info.get("desktop")!="interactive":
                raise SystemExit("Der Lesetest benötigt einen entsperrten Windows-Desktop.")
            binding=current
        search=call(client,"apps",query="SkyUseNeutralDoesNotExist1976A")
        assert isinstance(search["enabled"],bool) and search["matches"]==[]
        assert set(search)<={"enabled","matches","unique","next"}
        assert {"focus","type","key","click","wait_change","wait_label"} <= set(info["actions"])
        print(label,"·",info["name"],info["version"],"·",len(EXPECTED),"Werkzeuge ·",info["state"],"· Desktop",info["desktop"],"· Modellverwaltung",info["model_management"],"· Verbindung",info["models"]["decision"]["state"],flush=True)
    if "--readers" in sys.argv:
        # A true second MCP host. Only this fixture's window is selected.
        p=sp.Popen([sys._base_executable,"-I","-B",str(Path(__file__).with_name("parallel_panel.py"))],
                   stdin=sp.PIPE,stdout=sp.PIPE,creationflags=sp.CREATE_NO_WINDOW)
        procs.append(p)
        window,tag=p.stdout.readline().decode().strip().split()
        if not window.endswith("."+str(p.pid)):
            raise RuntimeError("Das Testfenster gehört nicht zum gestarteten Testprozess.")
        sessions=[]
        facts={}
        try:
            for client in (c,h):
                matches=client.call("windows",query=tag,**({"titles":True} if DECISION else {}))["windows"]
                if len(matches)!=1 or matches[0]["window"]!=window or matches[0]["active"]:
                    raise RuntimeError("Das Testpanel ist nicht eindeutig im Hintergrund verfügbar.")
                if DECISION:
                    facts[client]=panel_facts(matches[0],tag)
                reply=client.call("start",window=window,goal="Observe the separate SkyUse test panel.",
                                  access="observe",activate=False,idle_seconds=25)
                assert "session" in reply, (type(client).__name__,reply.get("error","Missing session"))
                sessions.append((client,reply["session"]))
                assert reply.get("access")=="observe" and reply.get("read_only") and not reply.get("focus_step")
            assert sessions[0][1]!=sessions[1][1]
            for client,token in sessions:
                status=client.call("status",session=token)
                if status["access"]!="observe" or status["input"] or status["foreground"] or status["window"]!=window:
                    raise RuntimeError("Keine reine Lesesitzung am Testpanel im Hintergrund.")
                assert status["indicator"] and status["overlay"]["visible"]
                assert status["overlay"]["access"]=="observe" and not status["overlay"]["cursor_visible"]
                if DECISION:
                    if status["task"]["model_calls"] or status["task"]["actions"]:
                        raise RuntimeError("Die Lesesitzung hat bereits Aktionen oder Modellaufrufe ausgeführt.")
                    assess_reader(client,token,status,facts[client],binding[0])
                    check_suggestions(client,token,client.call("status",session=token))
                    continue
                read=client.call("observe",session=token,after_frame=status["frames"],timeout_ms=1700)
                assert read.get("stream",{}).get("frames",0)>status["frames"], read.get("error","No newer frame")
                # Even a dry-run must fail closed in a read-only session.
                refused=client.call("run",session=token,apply=False,plan=[dict(action="move",point=[20,20])])
                assert refused.get("code")=="read_only",refused.get("code","No read-only marker")
            if not c.call("stop",session=sessions[0][1]).get("stopped"):
                raise RuntimeError("Codex hat den Stopp der eigenen Lesesitzung nicht bestätigt.")
            sessions.pop(0)
            assert h.call("status",session=sessions[0][1])["access"]=="observe"
        finally:
            unconfirmed=False
            for client,token in sessions:
                try:
                    if not client.call("stop",session=token).get("stopped"):
                        unconfirmed=True
                except Exception:
                    unconfirmed=True
            if unconfirmed:
                raise RuntimeError("Stopp der eigenen Lesesitzungen nicht vollständig bestätigt.")
        print("Two independent readers · fresh frames · both indicators visible · no focus or input · stop isolated",flush=True)
        if DECISION:
            print("Codex und Hermes · je eine lokale Textbewertung bestätigt · keine Bildausgabe",flush=True)
        raise SystemExit(0)
    if "--apply" not in sys.argv:
        print("Beide Plugins sind erreichbar. Keine Aufnahme und keine Eingabe.")
        raise SystemExit(0)
    if info["desktop"]!="interactive":
        print("Der Eingabetest benötigt einen entsperrten Windows-Desktop. Keine Aufnahme und keine Eingabe.")
        raise SystemExit(2)
    print("Zwei Testfenster werden geöffnet. Bitte die Maus ruhen lassen. Esc bricht ab.",flush=True)
    last=(C.c_uint*2)(8,0)
    u.GetLastInputInfo(C.byref(last))
    time.sleep(2)
    if u.GetLastInputInfo(C.byref(last)) and (C.windll.kernel32.GetTickCount()-last[1])%2**32<1800:raise RuntimeError('Manuelle Eingabe erkannt. Test gestoppt.')
    previous=u.GetForegroundWindow()
    b,a=map(make,"BA")
    time.sleep(.16)
    assert {a,b} <= set(i['window'] for i in call(h,'windows',query="SkyUse Lab")['windows'])
    v=call(c,'start',window=a,activate=True,idle_seconds=0,goal="Text über zwei Testfenster hinweg schreiben und prüfen",success_label="Test")
    assert v["stream"]["task"]["goal_set"] and v["stream"]["overlay"]["edges"]==4
    session=v['session']
    print("Codex hat die Sitzung geöffnet. Der Encoder lädt.",flush=True)
    s=call(h,'observe',threshold=0,timeout_ms=45000)['stream']
    print("Hermes sieht die erste Bildquelle nach",s["vision_stream"].get("warmup_ms"),"ms.",flush=True)
    assert s['vision_stream']['state']=='live' and s['vision_stream']['generation']==1
    assert u.GetForegroundWindow()==int(a.split('.')[0])
    plan=[dict(action="type",text="Erste App"),dict(action="focus",window=b),dict(action="type",text="Übertrag"),dict(action="key",key="home"),dict(action="type",text="2 ")]
    t=time.perf_counter()
    res=call(c,'run',plan=plan,apply=True)
    print("Codex hat fünf Schritte in",round((time.perf_counter()-t)*1000,1),"ms ausgeführt.",flush=True)
    assert len(res["steps"])==5 and all(x.get("applied") for x in res["steps"])
    sf=call(h,'observe',threshold=0,timeout_ms=1800)['stream']
    print("Hermes sieht Bildquelle",sf["vision_stream"]["generation"],flush=True)
    assert sf['vision_stream']['generation']==2 and sf['vision_stream']['processed']>s["vision_stream"]['processed']
    assert sf['task']['goal_set'] and sf['task']['actions']==5
    time.sleep(.26)
    vals=[content(p) for p in procs]
    assert vals==["2 Übertrag","Erste App"],vals
    go=call(c,'status')['vision_stream']
    print("Eingaben",vals,"· Verarbeitete Frames",go["processed"],flush=True)
    assert go['processed']>sf['vision_stream']['processed']
finally:
    if session:
        try:
            if not call(h,'stop').get('stopped'):raise RuntimeError("Stopp nicht bestätigt.")
            stopped=True
            print("Hermes hat die Sitzung beendet.")
        except Exception as e:
            print("Stopp konnte nicht bestätigt werden. Esc stoppt die lokale Sitzung.",str(e))
    if u.GetForegroundWindow() in wids and previous:u.SetForegroundWindow(previous)
    for p in procs:p.stdin.close()
    for p in procs:p.wait(timeout=4)
    c.close()
if not stopped:raise RuntimeError("Für die Testsitzung fehlt die Stoppbestätigung.")
print("Fensterwechsel, Texte und fortlaufende Vision erfolgreich geprüft.")
