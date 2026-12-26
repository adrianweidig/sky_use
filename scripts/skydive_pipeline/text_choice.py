"""Bounded text choices for local providers. No windows, desktop or credentials in the payload."""
import json
import math
import urllib.request

from .connection import assert_current, capabilities
from .decision import answer_map
from .transport import NoRedirect, _unique, _headers, post


def _decide(ep,context,question,options,*,guard=None):
    body=json.dumps(dict(context=context,question=question,options=options,type="choice"),
                    ensure_ascii=False,allow_nan=False).encode("utf-8")
    headers={"Content-Type":"application/json",**_headers(ep)}
    request=urllib.request.Request(ep.url+"/v1/decide",body,headers)
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
    assert_current(ep)
    if guard is not None:
        guard()
    try:
        with opener.open(request,timeout=ep.timeout_s) as response:
            raw=response.read(65537)
        assert_current(ep)
        if len(raw)>65536:raise ValueError()
        answer=json.loads(raw,object_pairs_hook=_unique)
        if (not isinstance(answer,dict) or answer.get("type","choice")!="choice"
                or ep.checkpoint and answer.get("checkpoint")!=ep.checkpoint):
            raise ValueError()
        return answer
    except (OSError,ValueError,TypeError,KeyError,RecursionError):
        raise RuntimeError("Lokalen Entscheidungsdienst, Modellkennung und Zugang prüfen.") from None


def _systemone(ep,context,question,options,keys,*,guard=None):
    q=dict(type="choice",name="control",instructions=question,
           choices=[dict(value=n,description=v) for n,v in zip(keys,options,strict=True)])
    payload=dict(state={"context":context},images=[],questions={"control":q})
    result=post(ep,"/v1/systemone",payload,**({"guard":guard} if guard is not None else {}))
    answers=answer_map(result)
    if set(answers)!={"control"}:raise ValueError("Unerwartete Antwort auf die Auswahlfrage.")
    answer=answers["control"]
    raw=answer["probabilities"]
    scores=raw if isinstance(raw,dict) else {p["value"]:p["probability"] for p in raw}
    choice=answer["choice"]
    if (len(raw)!=len(keys) or set(scores)!=set(keys) or choice not in keys
            or type(answer.get("confidence")) not in (int,float)
            or type(scores[choice]) not in (int,float)
            or not abs(answer["confidence"]-scores[choice])<=.001):
        raise ValueError("Unvollständige oder widersprüchliche Auswahl.")
    index=keys.index(choice)
    return dict(model=result["model"],choice=options[index],choice_index=index,
                probabilities=[scores[n] for n in keys])


def choose(endpoint,context,question,options,*,keys=None,guard=None):
    if (getattr(endpoint,"remote",False) or "text" not in capabilities(endpoint)
            or not 2<=len(options)<=16 or len(set(options))!=len(options)):
        raise ValueError("Getrennte Optionen und lokaler Entscheidungsdienst erforderlich.")
    if keys is None:keys=[f"A{i}" for i in range(len(options)-2)]+["WAIT","STOP"]
    if len(keys)!=len(options) or len(set(keys))!=len(keys):raise ValueError("Unklare Auswahl.")
    assert_current(endpoint)
    delivery = {"guard":guard} if guard is not None else {}
    if getattr(endpoint,"protocol","systemone")=="decide":
        result=_decide(endpoint,context,question,options,**delivery)
    else:
        result=_systemone(endpoint,context,question,options,keys,**delivery)
    idx,weights=result.get("choice_index"),result.get("probabilities")
    if (result.get("model")!=endpoint.model or type(idx) is not int or not 0<=idx<len(options)
            or result.get("choice")!=options[idx] or type(weights) is not list or len(weights)!=len(options)
            or any(type(p) not in (int,float) or not 0<=p<=1 for p in weights)
            or not math.isclose(sum(weights),1.,abs_tol=.001) or weights[idx]!=max(weights)):
        raise ValueError("Ungültige lokale Auswahl.")
    return result
