"""Session-local OCR permissions bound to one foreground application and task.

Only a trusted client can translate a user's authorization at start. The
protocol does not deliver the original chat. Screen content, model output and
run requests cannot create or expand a grant. No permission is persisted.
"""
from pathlib import Path
import json
import re
import subprocess
import sys
from time import monotonic as clock

from .anchors import normalized
from .feedback import identity, inside, invalid_dimensions
from risk import CRITICAL, SYSTEM_APPS

EFFECTS = ("send", "pay", "delete")
# Screen labels alone cannot prove application identity or isolation.
BLOCKED = re.compile(r"(?:chrome|chromium|firefox|edge|opera|vivaldi|brave|webkit|safari|browser|"
                     r"webview|steamwebhelper|explorer|finder|terminal|console|settings|wallet|"
                     r"keychain|password|systemui|python|powershell|remote desktop|mstsc)", re.I)
COMMUNICATION = re.compile(r"(?:outlook|slack|teams|discord|telegram|signal|whatsapp|thunderbird|mail)", re.I)
EXTERNAL = re.compile(r"[$€£¥₹₽₿@]|://|\b(?:eur|usd|gbp|cad|aud|jpy|chf|euro|dollars?|paypal|"
                      r"visa|mastercard|credit|debit|iban|bank|wallet|checkout|payment|abo|"
                      r"subscription|billing|account|e-?mail|publish|tweet|recipient|share|"
                      r"password|passwort|login|guthaben|aufladen|refund|trade|gift card)\b",re.I)
LABEL = re.compile(r"[^\W_][\w .,+/()\-]{1,63}")
DENIED = "Keine passende Auftragsfreigabe. Angehalten, keine Eingabe wiederholen."


def require(ok, message=DENIED):
    if not ok:
        raise ValueError(message)


def validate_pair(target, context, *, simulated=True):
    for text in (target, context):
        require(isinstance(text, str) and LABEL.fullmatch(text) and text == text.strip()
                and text.isprintable() and not EXTERNAL.search(text))
    effects = [k for k,p in CRITICAL.items() if re.search(p,target,re.I)]
    require(len(effects)==1 and effects[0] in EFFECTS)
    # Real financial operations retain their separate interactive review.
    require(simulated or effects[0] != "pay")
    require(not any(re.search(p,context,re.I) for p in CRITICAL.values()))
    require(len(context) >= 6 and len(context.split()) >= 2)
    return effects[0]


def check_limit(value):
    require(type(value) is int and value > 0)
    return value


def parse_rules(items, *, simulated=True):
    require(type(items) is list and items and (not simulated or len(items)<=8))
    rules = {}
    for item in items:
        require(type(item) is dict and {"target","context"} <= set(item) <= {"target","context","limit"})
        target,context=item["target"],item["context"]
        validate_pair(target,context,simulated=simulated)
        limit = check_limit(item["limit"]) if "limit" in item else (None if simulated else 1)
        key = normalized(target),normalized(context)
        require(key not in rules and (not simulated or all(t!=key[0] for t,c in rules)))
        rules[key] = limit
    return rules


def parse_grant(grant):
    require(type(grant) is dict and grant.get("scope") in ("local_simulation","exact_actions"))
    app = grant.get("app")
    require(type(app) is str and app.isprintable() and 1 <= len(app) <= 80 and app == app.strip()
            and not any(c in app for c in r"*?\/"))
    if grant["scope"]=="exact_actions":
        require(set(grant)=={"scope","app","actions"})
        return parse_rules(grant["actions"],simulated=False), frozenset(), None
    require({"scope","app","effects"} <= set(grant) <= {"scope","app","effects","limit"})
    effects=grant["effects"]
    require(type(effects) is list and effects and all(e in EFFECTS for e in effects)
            and len(effects)==len(set(effects)))
    return {}, frozenset(effects), check_limit(grant["limit"]) if "limit" in grant else None


def validate_start(items=None,grant=None):
    if grant is not None:
        require(items is None,"task_permissions und simulation_rules sind Alternativen.")
        parse_grant(grant)
    elif items is not None:
        parse_rules(items)


def local_confirmation(app, window, items):
    """Separate process keeps platform GUI event loops out of the capture worker."""
    try:
        prompt = Path(__file__).with_name("simulation_ui.py")
        p = subprocess.run([sys.executable,"-I","-B",str(prompt)],
            input=json.dumps(dict(app=app,window=window,items=items)).encode("ascii"),
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=100,
            creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        return p.returncode==0 and p.stdout==b"approved"
    except (OSError,subprocess.SubprocessError):
        return False


def request(items, state, owner, *, grant=None):
    if grant is not None:
        require(items is None)
        rules,effects,limit=parse_grant(grant)
        mode=grant["scope"]
    else:
        rules,effects,limit=parse_rules(items),frozenset(),None
        mode="simulation_rules"
    binding = identity(state())
    app,title = owner()
    require(isinstance(app,str) and app.isprintable() and 1 <= len(app.strip()) <= 80
            and app.casefold() not in SYSTEM_APPS and not BLOCKED.search(app)
            and (mode=="exact_actions" or not COMMUNICATION.search(app))
            and app.casefold() not in ("steam","steam.exe","store","store.exe")
            and isinstance(title,str) and title.strip() and not EXTERNAL.search(title),
            "Für diese Anwendung ist keine Auftragsfreigabe verfügbar.")
    if grant is not None:
        require(app.casefold()==grant["app"].casefold(),"Freigabe passt nicht zur aktiven Anwendung.")
    else:
        require(local_confirmation(app,binding[0],items) is True,
                "Testfreigabe fehlt, wurde abgelehnt oder das lokale Dialogfenster ist nicht verfügbar.")
    scope = Scope(rules,binding,(app,title),state,owner,mode,effects,limit)
    scope.check()
    return scope


def validate_request(req):
    # Older workers must reject this operation before touching the desktop.
    keys={"op","session","plan","apply"}
    if req.get("task_click") is True:
        require(set(req)<=keys|{"task_click","context"} and type(req.get("context")) is str)
    else:
        require(set(req)<=keys|{"simulation_click"} and req.get("simulation_click") is True)
    require(req.get("apply") is True)
    plan = req.get("plan")
    require(type(plan) is list and len(plan)==1 and type(plan[0]) is dict)
    step = plan[0]
    require(set(step)=={"action","via","target","anchor"} and step["action"]=="click"
            and step["via"]=="ocr" and isinstance(step["target"],str)
            and isinstance(step["anchor"],str) and re.fullmatch("[0-9a-f]{16}",step["anchor"]))
    return step


class Scope:
    def __init__(self,rules,binding,application,state,owner,mode,effects,limit):
        self.rules,self.mode,self.effects,self.limit = rules,mode,effects,limit
        self.binding,self.application = binding,application
        self.state,self.owner = state,owner
        self.closed = False
        self.consumed = 0

    @property
    def field(self):
        return "simulation" if self.mode=="simulation_rules" else "task_permissions"

    @property
    def flag(self):
        return "simulation_click" if self.mode=="simulation_rules" else "task_click"

    def close(self):
        self.closed = True
        self.rules.clear()
        self.effects=frozenset()

    def status(self):
        remaining = self.limit if self.effects else (
            None if None in self.rules.values() else sum(self.rules.values()))
        return dict(active=not self.closed and remaining!=0,scope=self.mode,remaining=remaining,
                    consumed=self.consumed)

    def check(self):
        try:
            require(self.status()["active"] and identity(self.state())==self.binding
                    and self.owner()==self.application)
        except Exception:
            self.close()
            raise ValueError(DENIED) from None

    def authorize_pair(self,target,context):
        self.check()
        require(self.mode!="simulation_rules")
        effect=validate_pair(target,context,simulated=self.mode=="local_simulation")
        require(effect in self.effects or (normalized(target),normalized(context)) in self.rules)

    def prepare(self,req,anchors):
        step = validate_request(req)
        self.check()
        require(req.get(self.flag) is True)
        label = normalized(step["target"])
        if self.mode=="simulation_rules":
            context=next((c for t,c in self.rules if t==label),None)
            require(context is not None)
        else:
            self.authorize_pair(step["target"],req["context"])
            context=normalized(req["context"])
        exact, _ = anchors.restrict(self.state(),step)
        box = exact.get("region")
        require(box and not invalid_dimensions(box) and box[2]*box[3] <= 1_000_000
                and inside(box,(0,0,*self.binding[2][2:]))
                and tuple(box[2:]) != self.binding[2][2:])
        return Ticket(self,dict(step),box,context,anchors)


class Ticket:
    """One exact step. A fresh OCR pass must verify *both* labels before dispatch."""
    def __init__(self,scope,step,box,context,anchors):
        self.scope,self.step,self.box,self.context = scope,step,tuple(box),context
        self.anchors = anchors
        self.confirmed = False
        self.started = clock()

    def verify(self,step,rows):
        self.confirmed=False
        self.scope.check()
        require(step.get("via")=="ocr" and tuple(step["region"])==self.box)
        require({k:v for k,v in step.items() if k!="region"}==self.step)
        wanted = normalized(step["target"])
        require(not any(EXTERNAL.search(r["label"]) or re.search(CRITICAL["system"],r["label"],re.I) for r in rows))
        boxes = []
        for label in (wanted,self.context):
            hits = [r for r in rows if normalized(r["label"])==label]
            require(len(hits)==1 and hits[0].get("confidence",100)>=80)
            box = hits[0]["box"]
            require(len(box)==4 and min(box[2:])>=4 and inside(box,self.box))
            boxes.append(box)
        a,b = boxes
        require(any(a[i]+a[i+2] <= b[i] or b[i]+b[i+2] <= a[i] for i in (0,1)))
        self.confirmed=True
        return b

    def spend(self,step):
        self.scope.check()
        pair=normalized(self.step["target"]),self.context
        require(self.confirmed and self.step==step and clock()-self.started<=2
                and (self.scope.effects or pair in self.scope.rules))
        self.confirmed=False
        # A failed send is ambiguous. Consume before dispatch. Evicting from
        # the bounded anchor table also invalidates a second prepared ticket.
        self.anchors.consume(self.scope.state(),step)
        self.scope.consumed+=1
        if self.scope.effects:
            if self.scope.limit is not None:self.scope.limit-=1
        else:
            count=self.scope.rules[pair]
            if count==1:
                del self.scope.rules[pair]
            elif count is not None:
                self.scope.rules[pair]=count-1


def ticket(task,req):
    scope = getattr(task,"simulation",None)
    require(isinstance(scope,Scope))
    return scope.prepare(req,task.anchors)
