"""Volatile, locally approved OCR pairs for isolated test applications.

No caller-supplied "approved" bit, wildcard or application detection. Ordinary
actions, the decision model and the planner cannot spend this permission.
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

TTL = 1800
# Defence in depth only. The person at the local dialog must confirm that the
# chosen application is an isolated simulation with no real effects.
NON_TEST = re.compile(r"(?:chrome|chromium|firefox|edge|opera|vivaldi|brave|webkit|safari|browser|"
                      r"webview|outlook|slack|teams|discord|telegram|signal|whatsapp|thunderbird|"
                      r"mail|steamwebhelper|explorer|finder|terminal|console|settings|wallet|"
                      r"keychain|password|systemui|python|powershell|remote desktop|mstsc)", re.I)
EXTERNAL = re.compile(r"[$€£¥₹₽₿@]|://|\b(?:eur|usd|gbp|cad|aud|jpy|chf|euro|dollars?|paypal|"
                      r"visa|mastercard|credit|debit|iban|bank|wallet|checkout|payment|abo|"
                      r"subscription|billing|account|e-?mail|publish|tweet|recipient|share|"
                      r"password|passwort|login|guthaben|aufladen|refund|trade|gift card)\b",re.I)
LABEL = re.compile(r"[^\W_][\w .,+/()\-]{1,63}")
DENIED = "Keine passende lokale Testfreigabe. Angehalten, keine Eingabe wiederholen."


def require(ok, message=DENIED):
    if not ok:
        raise ValueError(message)


def parse_rules(items):
    require(type(items) is list and 1 <= len(items) <= 8)
    rules = {}
    for item in items:
        require(type(item) is dict and set(item) == {"target", "context", "limit"})
        target, context, limit = item["target"], item["context"], item["limit"]
        for text in (target, context):
            require(isinstance(text, str) and LABEL.fullmatch(text) and text == text.strip()
                    and text.isprintable() and not EXTERNAL.search(text))
        effects = [k for k,p in CRITICAL.items() if re.search(p,target,re.I)]
        require(len(effects)==1 and effects[0] in ("send","pay","delete"))
        require(not any(re.search(p,context,re.I) for p in CRITICAL.values()))
        require(len(context) >= 6 and len(context.split()) >= 2)
        require(type(limit) is int and 1 <= limit <= 20)
        key = normalized(target)
        require(key not in rules)
        rules[key] = (normalized(context),limit)
    require(sum(cap for _,cap in rules.values()) <= 20)
    return rules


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


def request(items, state, owner):
    # This function is called by the local session owner, never for a run or
    # a model response. Declining, missing GUI and changed windows all fail closed.
    rules = parse_rules(items)
    binding = identity(state())
    app,title = owner()
    require(isinstance(app,str) and app.isprintable() and 1 <= len(app.strip()) <= 80
            and app.casefold() not in SYSTEM_APPS and not NON_TEST.search(app)
            and app.casefold() not in ("steam","steam.exe","store","store.exe")
            and isinstance(title,str) and title.strip() and not EXTERNAL.search(title),
            "Für diese Anwendung ist kein lokaler Simulationsbereich verfügbar.")
    require(local_confirmation(app,binding[0],items) is True,
            "Testfreigabe fehlt, wurde abgelehnt oder das lokale Dialogfenster ist nicht verfügbar.")
    scope = Scope(rules,binding,(app,title),state,owner)
    scope.check()
    return scope


def validate_request(req):
    # Deliberately separate wire operation. Older workers must not treat a
    # permission request as a normal click without checking its constraints.
    require(set(req) <= {"op","session","plan","apply","simulation_click"}
            and req.get("apply") is True and req.get("simulation_click") is True)
    plan = req.get("plan")
    require(type(plan) is list and len(plan)==1 and type(plan[0]) is dict)
    step = plan[0]
    require(set(step)=={"action","via","target","anchor"} and step["action"]=="click"
            and step["via"]=="ocr" and isinstance(step["target"],str)
            and isinstance(step["anchor"],str) and re.fullmatch("[0-9a-f]{16}",step["anchor"]))
    return step


class Scope:
    def __init__(self,rules,binding,application,state,owner):
        self.rules = rules
        self.binding,self.application = binding,application
        self.state,self.owner = state,owner
        self.expires = clock()+TTL
        self.used = set()
        self.closed = False

    def close(self):
        self.closed = True
        self.rules.clear()

    def status(self):
        if self.closed or clock() >= self.expires:
            self.close()
        return dict(active=bool(self.rules), remaining=sum(v[1] for v in self.rules.values()),
                    seconds_left=max(0,int(self.expires-clock())) if self.rules else 0)

    def check(self):
        try:
            require(self.status()["active"] and identity(self.state())==self.binding
                    and self.owner()==self.application)
        except Exception:
            self.close()
            raise ValueError(DENIED) from None

    def prepare(self,req,anchors):
        step = validate_request(req)
        self.check()
        label = normalized(step["target"])
        require(label in self.rules and step["anchor"] not in self.used)
        exact, _ = anchors.restrict(self.state(),step)
        box = exact.get("region")
        require(box and not invalid_dimensions(box) and box[2]*box[3] <= 1_000_000
                and inside(box,(0,0,*self.binding[2][2:]))
                and tuple(box[2:]) != self.binding[2][2:])
        return Ticket(self,dict(step),box,self.rules[label][0])


class Ticket:
    """One exact step. A fresh OCR pass must verify *both* labels before dispatch."""
    def __init__(self,scope,step,box,context):
        self.scope,self.step,self.box,self.context = scope,step,tuple(box),context
        self.confirmed = False
        self.started = clock()

    def verify(self,step,rows):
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
        key,anchor = normalized(self.step["target"]),self.step["anchor"]
        require(self.confirmed and self.step==step and clock()-self.started<=2
                and anchor not in self.scope.used and key in self.scope.rules)
        self.confirmed=False
        context,count = self.scope.rules[key]
        require(context==self.context and count>0)
        # A failed send is ambiguous. Consume now, never replay a click.
        self.scope.used.add(anchor)
        if count==1:
            del self.scope.rules[key]
        else:
            self.scope.rules[key]=(context,count-1)


def ticket(task,req):
    scope = getattr(task,"simulation",None)
    require(isinstance(scope,Scope))
    return scope.prepare(req,task.anchors)
