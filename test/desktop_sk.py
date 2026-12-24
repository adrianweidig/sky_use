"""Time individual SkyUse MCP calls on the companion Input Lab, with UIA readback."""
import argparse
import base64
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
import time
sys.path.insert(0,str(Path(__file__).parent.resolve()))
from desktop_panel import TITLE, TRIALS, BUTTONS
import visual_panel


def measure(proc, pid, blocks, events, out, *, visual=False, feedback_first=None, guard=False, settle=False):
    serial = 0

    def rpc(method, params):
        nonlocal serial
        serial += 1
        args = dict(jsonrpc="2.0", id=serial, method=method, params=params)
        proc.stdin.write(json.dumps(args).encode()+b"\n")
        proc.stdin.flush()
        result = json.loads(proc.stdout.readline())
        if result.get("id") != serial:
            raise RuntimeError("Bad RPC id.")
        return result["result"]

    def call(tool, *, expect_stop=False, expect_unstable=False, **kw):
        start = time.perf_counter()
        response = rpc("tools/call", dict(name="skydive_"+tool, arguments=kw))
        data = json.loads(response["content"][0]["text"])
        elapsed = round(1000*(time.perf_counter()-start),3)
        if expect_stop and data.get("code")=="scene_changed" and data.get("stopped"):
            if len(response["content"])!=1:raise RuntimeError("Unexpected image after interruption.")
            return data,elapsed
        if response.get("isError") or "error" in data:
            raise RuntimeError(data.get("error", "MCP error"))
        if expect_unstable:
            if (len(response["content"])!=1 or "preview" in data or not data.get("check_effect_before_retry")
                    or data.get("feedback",{}).get("state")!="unstable"):
                raise RuntimeError("Still moving. Expected an input receipt without an image.")
            return data,elapsed
        if kw.get("preview") or "preview_region" in kw:
            if len(response["content"])!=2 or response["content"][1]["type"]!="image":
                raise RuntimeError("Missing visual preview.")
            if not response["content"][1]["data"]:
                raise RuntimeError("Empty visual preview.")
            # Only the companion fixture's explicit MCP preview is decoded.
            # Verify content outside elapsed RPC time. No image is saved.
            from PIL import Image
            with Image.open(BytesIO(base64.b64decode(response["content"][1]["data"]))) as im:
                roi=im.convert("RGB")
                if settle:data["preview"]["center"]=roi.getpixel((roi.width//2,roi.height//2))
                mask=roi.getchannel("G").point(lambda x:255 if x>170 else 0)
                from PIL import ImageChops
                mask=ImageChops.multiply(mask,roi.getchannel("R").point(lambda x:255 if x<65 else 0))
                box=mask.getbbox()
            data["preview"]["highlight"]=box
        return data, elapsed

    header = rpc("initialize", dict(protocolVersion="2025-11-25",
                 clientInfo=dict(name="skyuse-desktop-lab",version="1"), capabilities={}))
    proc.stdin.write(b'{"jsonrpc":"2.0","method":"notifications/initialized"}\n')
    proc.stdin.flush()
    title = visual_panel.NAME if visual else TITLE
    windows, lookup_ms = call("windows", query=title,titles=True)
    apps = ("tk",) if sys.platform=="linux" else ("python.exe","pythonw.exe")
    found = [w for w in windows["windows"] if w["title"] == title
             and w["app"].lower() in apps and w["window"].endswith("."+str(pid))]
    if len(found) != 1:
        raise RuntimeError("No unique running lab process.")
    window = found[0]["window"]
    goal = ("Select the green circle in the visual lab six times." if visual else
            "Test button order and fixed text in SkyUse Input Lab only.")
    start, start_ms = call("start", window=window, activate=True, idle_seconds=60,goal=goal)
    token = start["session"]
    width,height=start["stream"]["bounds"][2:]
    crop=[8,8,width-16,height-16]
    rows = []
    def log():
        return [json.loads(line)["event"] for line in events.read_text(encoding="utf-8").splitlines()]
    def inspect(after=None):
        if visual:
            opts={} if after is None else dict(after_frame=after,threshold=.005)
            info, ms=call("observe",session=token,preview=True,region=crop,timeout_ms=1200,**opts)
            if not info.get("preview") or info.get("timed_out"):
                raise RuntimeError("No current observation from the visual lab.")
            return info["preview"],ms
        info, ms = call("inspect",session=token,ocr=False)
        if info["stream"]["window"] != window or not info["stream"]["foreground"]:
            raise RuntimeError("Focus changed.")
        return [x["label"] for x in info["targets"]],ms
    try:
        labels, first_ms = inspect()
        data = {"client":"SkyUse MCP", "version":header["serverInfo"]["version"],
            "setup_ms":{"lookup":lookup_ms,"activate_session":start_ms,"inspect":first_ms}, "rows":rows}
        expected = log()
        if visual:
            if expected:raise RuntimeError("Use a fresh visual lab for each client.")
            data.update(capture_size=[width,height],preview_size=[labels["width"],labels["height"]])
            if feedback_first is not None:
                data.update(feedback_first=feedback_first)
        if settle:
            # The panel shows an intermediate value, then a different final
            # swatch. On the third pair the swatch never stops changing.
            if not visual or guard or feedback_first is not None:
                raise ValueError("Use the dedicated settling trial.")
            strip=[435,height-381,140,31]
            cue=dict(action="click",via="color",target="green",colors={"green":visual_panel.TARGET},region=crop)
            for n,color in enumerate(((32,105,237),(190,82,161),None),1):
                opts=dict(guard_region=[86,height-384,80,40]) if n==2 else {}
                receipt,ms=call("run",session=token,plan=[cue,dict(cue,wait_ms=95)],apply=True,
                                preview_region=strip,settle_ms=100,preview_timeout_ms=550,
                                expect_unstable=color is None,**opts)
                expected.extend([f"Hit {n*2-1}",f"Hit {n*2}"])
                facts=receipt.get("feedback",{})
                seen=receipt.get("preview",{}).get("center")
                if (len(receipt.get("steps",[]))!=2 or not all(i["applied"] for i in receipt["steps"])
                        or log()!=expected or facts.get("settle_ms")!=100):
                    raise RuntimeError("Plan disagrees with panel click log or settling contract.")
                if color and (facts["state"]!="changed" or facts.get("quiet_ms",0)<100 or not seen or
                              max(abs(i-j) for i,j in zip(seen,color))>12):
                    raise RuntimeError(f"Intermediate or wrong value returned: {seen}, {facts}")
                rows.append(dict(events=len(expected),guard=bool(opts),state=facts["state"],
                                 quiet_ms=facts.get("quiet_ms"),rgb=seen,ms=ms))
            out.write_text(json.dumps(data,indent=2)+"\n",encoding="utf-8")
            return
        if guard:
            if not visual or feedback_first is not None:
                raise ValueError("Guard trials use a dedicated visual panel.")
            step=dict(action="click",via="color",target="green",colors={"green":visual_panel.TARGET},region=crop)
            # This strip covers only the dialog, well above the target rows.
            strip=[435,height-381,140,31]
            for condition, count in (("appears",1),("stable",2),("disappears",1),("stable",2)):
                if log()!=expected:raise RuntimeError("Unexpected preceding event.")
                receipt,ms=call("run",session=token,plan=[step,step],apply=True,
                                guard_region=strip,expect_stop=count==1)
                events_seen=receipt.get("steps",[])
                if (len(events_seen)!=count or not all(item.get("applied") for item in events_seen)
                        or receipt.get("guard",{}).get("checks")!=count
                        or (receipt.get("code")=="scene_changed")!=(count==1)):
                    raise RuntimeError(f"Unexpected receipt for {condition}: {receipt.get('code')}, {len(events_seen)} inputs")
                for _ in range(count):
                    expected.append(f"Hit {len(expected)+1}")
                # Observe long enough to detect an unexpected delayed click.
                time.sleep(.15)
                if log()!=expected:raise RuntimeError("Plan disagrees with panel click log.")
                rows.append(dict(condition=condition,requested=2,applied=count,events=len(log()),
                                 stopped=bool(receipt.get("stopped")),ms=ms))
            out.write_text(json.dumps(data,indent=2)+"\n",encoding="utf-8")
            return
        if visual:blocks=[1]
        for block in blocks:
            cues = ["green"]*visual_panel.COUNT if visual else TRIALS[block-1]
            for index,name in enumerate(cues):
                typing = index == 7
                if visual:
                    step=dict(action="click",via="color",target=name,colors={name:visual_panel.TARGET},region=crop)
                    witness=f"Hit {index+1}"
                elif typing:
                    if expected[-1] != "Eingabe":
                        raise RuntimeError("No preceding focus event.")
                    step = dict(action="type", text=name)
                    witness = "Text A" if block==1 else "Text B"
                else:
                    if name not in BUTTONS or labels.count(name) != 1:
                        raise RuntimeError("No unambiguous label.")
                    step = dict(action="click",via="uia",target=name)
                    witness = name
                if log()!=expected:
                    raise RuntimeError("Unexpected event before input.")
                joint=visual and feedback_first is not None and (index % 2 == 0) == feedback_first
                opts=dict(preview_region=crop, preview_timeout_ms=1200) if joint else {}
                result, ms = call("run",session=token,plan=[step],apply=True,**opts)
                before=labels
                after=result["steps"][0]["input_frame"] if visual else None
                if joint:
                    labels, ms_state = result["preview"], 0
                    if result["feedback"]["state"] != "changed":
                        raise RuntimeError("No visible change confirmed by the feedback sampler.")
                else:
                    labels, ms_state = inspect(after)
                expected.append(witness)
                until = time.perf_counter()+.35
                while len(log())<len(expected) and time.perf_counter()<until:
                    time.sleep(.005)
                ok = bool(result["steps"][0]["applied"]) and log() == expected
                rows.append(dict(block=block, position=index+1, kind=step["action"], event=witness,
                                 action_ms=ms, state_ms=ms_state, accepted=ok))
                if feedback_first is not None:
                    rows[-1].update(mode="joint" if joint else "separate",cycle_ms=round(ms+ms_state,3))
                    if joint:
                        del rows[-1]["action_ms"], rows[-1]["state_ms"]
                        rows[-1].update(wait_and_crop_ms=result["feedback"]["elapsed_ms"])
                if visual:
                    old,new=before["highlight"],labels["highlight"]
                    changed=bool(old) and ((not new and index+1==visual_panel.COUNT)
                        or (bool(new) and max(abs(i-j) for i,j in zip(old,new))>40))
                    rows[-1].update(input_frame=after,observed_frame=labels["frame"],
                                    changed=changed)
                    ok=ok and changed and labels["frame"]>after
                out.write_text(json.dumps(data,indent=2)+"\n", encoding="utf-8")
                if not ok:
                    raise RuntimeError("Application receipt did not match stimulus.")
                if feedback_first is None:time.sleep(.23)
    finally:
        call("stop",session=token)
    print("Validated",len(rows),"receipts from the lab.",data["setup_ms"])


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--pid",type=int,required=True)
    p.add_argument("--blocks",nargs="+",type=int,choices=(1,2),default=(1,2))
    p.add_argument("--events",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--apply",action="store_true")
    p.add_argument("--visual",action="store_true")
    args=p.parse_args()
    if not args.apply or args.out.exists() or not args.events.exists():
        p.error("Requires --apply, a live panel log and a fresh output file.")
    server=Path(__file__).resolve().parents[1]/"scripts"/"skytools.py"
    with subprocess.Popen([sys.executable,"-I","-B","-X","utf8",str(server)],stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE,creationflags=subprocess.CREATE_NO_WINDOW) as child:
        try:
            measure(child,args.pid,args.blocks,args.events,args.out,visual=args.visual)
        finally:
            child.stdin.close()
