"""Opt-in Xvfb integration test. Only use in the isolated Linux test image."""
import base64
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
TITLE = "SkyUse X11 Synthetic"


def panel():
    import gi
    gi.require_version("Gtk","3.0")
    from gi.repository import Gtk, Gdk, GLib
    controls = []
    def report(event):
        Path("/tmp/skyuse-events").open("a").write(event+"\n")
    for number in (1,2):
        window = Gtk.Window(title=f"{TITLE} {number}")
        window.set_default_size(535,310)
        window.move(15+550*(number-1),80)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=16)
        box.set_border_width(18)
        window.add(box)
        status = Gtk.Label()
        status.set_markup('<span font="DejaVu Sans 26">READY</span>')
        entry = Gtk.Entry()
        entry.get_accessible().set_name("Sample")
        entry.connect("changed",lambda obj: report("typed-"+obj.get_text()))
        button = Gtk.Button(label=f"Activate{number}")
        def clicked(btn,status=status,k=number):
            btn.grab_focus()
            report(f"clicked-{k}")
            def updated():
                status.set_markup('<span font="DejaVu Sans 26">UPDATED</span>')
                if "--label-only" in sys.argv:report("caption-updated")
                return False
            if "--label-only" in sys.argv:
                GLib.timeout_add(180,updated)
            else:
                updated()
        button.connect("clicked",clicked)
        if "--drag-only" in sys.argv:
            button.add_events(Gdk.EventMask.BUTTON1_MOTION_MASK|Gdk.EventMask.BUTTON_RELEASE_MASK)
            for kind in ("button-press-event","motion-notify-event","button-release-event"):
                def receipt(_,event,kind=kind):
                    if kind!="motion-notify-event" or event.state & Gdk.ModifierType.BUTTON1_MASK:
                        report(f"{kind} {int(event.x)} {int(event.y)}")
                    return False
                button.connect(kind,receipt)
        secret = Gtk.Entry()
        secret.set_visibility(False)
        secret.set_text("synthetic")
        secret.get_accessible().set_name("Private")
        secret.connect("changed",lambda *_: report("unexpected"))
        for widget in (status,entry,button,secret):
            box.pack_start(widget,True,True,0)
        window.connect("key-press-event",lambda _,event: report("down-"+Gdk.keyval_name(event.keyval)))
        window.connect("key-release-event",lambda _,event: report("up-"+Gdk.keyval_name(event.keyval)))
        window.show_all()
        controls.append(window)
    GLib.timeout_add(450,lambda: Path("/tmp/skyuse-ready").touch())
    Gtk.main()


def exercise():
    from PIL import Image
    from Xlib import display, X, XK
    from Xlib.ext import xtest
    if "--dpi-only" in sys.argv:
        # Only the disposable Xvfb instance in this test owns this property.
        from Xlib import Xatom
        sys.path.insert(0,str(ROOT/"scripts"))
        from skydive_pipeline.cursor_surface import XLayer
        from skydive_pipeline.pointer import Pointer
        d=display.Display()
        try:
            for dpi in (144,480):
                d.screen().root.change_property(Xatom.RESOURCE_MANAGER,Xatom.STRING,8,
                                                f"Xft.dpi:\t{dpi}.00\n".encode("ascii"))
                d.sync()
                layer=XLayer()
                try:
                    assert layer.dpi==dpi,layer.dpi
                    p=Pointer()
                    p.show("click",(490,400),0)
                    frame=p.frame((490,400),True,dpi,.09)
                    layer.draw(*frame)
                    rect=layer.win.get_geometry()
                    assert rect.width==rect.height==round(68*dpi/96)
                    assert (rect.x+rect.width//2,rect.y+rect.height//2)==(490,400)
                    assert not layer.win.shape_get_rectangles(layer.shape.SK.Input).rectangles
                    print("Verified X11 pointer and empty input region",dpi,rect.width,rect.height)
                finally:layer.close()
        finally:d.close()
        return
    app = subprocess.Popen([sys.executable,"-I","-B",__file__,"--panel"]+
                           [opt for opt in ("--drag-only","--label-only") if opt in sys.argv])
    server = subprocess.Popen([sys.executable,"-I","-B",str(ROOT/"scripts"/"skytools.py")],
                              stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True,encoding="utf-8")
    n = 0
    def call(tool, expect=None, **args):
        nonlocal n
        n += 1
        req = dict(jsonrpc="2.0",id=n,method="tools/call",
                   params=dict(name="skyuse_"+tool,arguments=args))
        if tool not in ("windows","start","status"):
            args["session"] = token
        server.stdin.write(json.dumps(req)+"\n")
        server.stdin.flush()
        body = json.loads(server.stdout.readline())["result"]
        data = json.loads(body["content"][0]["text"])
        if expect:
            assert body["isError"] and expect in data["error"], data
        else:
            assert not body["isError"], (tool,data)
        if args.get("preview") or args.get("preview_region"):
            return data, Image.open(io.BytesIO(base64.b64decode(body["content"][1]["data"])))
        assert len(body["content"]) == 1
        return data
    def run(*steps,apply=True,**kw):
        return call("run",plan=list(steps),apply=apply,**kw)
    def events():
        path=Path("/tmp/skyuse-events")
        return path.read_text().splitlines() if path.exists() else []
    try:
        until=time.monotonic()+5
        while not Path("/tmp/skyuse-ready").exists() and time.monotonic()<until:
            time.sleep(.04)
        windows = call("windows",query=TITLE,titles=True)["windows"]
        assert len(windows)==2,windows
        one,two = sorted(windows,key=lambda w:w["title"])
        assert all(w["window"].endswith("."+str(app.pid)) for w in windows)
        caption=[12,10,502,78]
        switch_only="--switch-only" in sys.argv
        if not switch_only:
            begin = call("start",window=one["window"],goal="Verify local control",activate=True,success_label="UPDATED")
            token=begin["session"]
            assert begin["stream"]["foreground"]
            print("selected",begin["stream"]["backend"],begin["stream"]["bounds"],flush=True)
            if "--unicode-only" in sys.argv:
                text = "It’s „gut“ – Grüße 東京 🌍"
                run(dict(action="type", text="AB"), dict(action="key", key="left", wait_ms=80))
                run(dict(action="type", text=text, wait_ms=80))
                run(dict(action="type", text="!"))
                wanted = "typed-A" + text + "!B"
                until = time.monotonic() + 1
                while wanted not in events() and time.monotonic() < until:
                    time.sleep(.02)
                assert [e for e in events() if e.startswith("typed-")][-1:] == [wanted], events()
                run(dict(action="key", key="ctrl+a", wait_ms=80))
                run(dict(action="type", text="Ä"), expect="Auswahl")
                assert [e for e in events() if e.startswith("typed-")][-1:] == [wanted]
                run(dict(action="key", key="tab", wait_ms=80),
                    dict(action="key", key="tab", wait_ms=80))
                blocked = run(dict(action="type", text="präzise"), expect="Tastaturziel")
                assert blocked["input_state"] == "stopped" and "unexpected" not in events(), events()
                assert call("stop")["already_ended"]
                print("Verified Unicode, caret, adjacent text, selection and password refusal")
                return
            if "--label-only" in sys.argv:
                # Check the panel's own events, not just the input adapter's
                # success response. The caption changes 180 ms after the click.
                time.sleep(.42)
                item,preview=call("observe",region=[10,130,495,116],preview=True)
                step=dict(action="click",via="preview",target="Center button",
                          point=[245,58],anchor=item["preview"]["anchor"])
                gate=dict(action="wait_label",region=caption,target="UPDATED",timeout_ms=1700)
                final=dict(action="key",key="right")
                early=call("run",plan=[step,dict(action="click",target="Purchase")],apply=True,
                           expect="ersten Eingabe")
                assert early["preflight"] and not early["steps"] and not events(),early
                started=time.perf_counter()
                data=run(step,gate,final)
                duration=round((time.perf_counter()-started)*1000,2)
                a,b,c=data["steps"]
                assert a["applied"] and b["matched"] and not b["applied"] and c["applied"],data
                assert b["frame"]>a["input_frame"] and b["source"]=="ocr"
                late=call("run",plan=[dict(gate,target="MISSING",timeout_ms=230),final],apply=True,
                          expect="rechtzeitig")
                assert late["code"]=="label_timeout" and not late["steps"],late
                assert events()==["clicked-1","caption-updated","down-Right","up-Right"],events()
                call("stop")
                print(json.dumps(dict(events=events(),delay_ms=180,call_ms=duration,
                        wait_ms=b["elapsed_ms"],checks=b["checks"],ocr_skipped=b["ocr_skipped"],preflight=early["preflight"],
                        absent=late["code"],verified=True)))
                return
            if "--drag-only" in sys.argv:
                time.sleep(.42)
                item,_=call("observe",region=[10,130,495,116],preview=True)
                # Both points sit on the printed button glyphs, not an empty panel.
                step=dict(action="drag",via="preview",target="Center button",point=[237,49],
                          to=[289,49],duration_ms=380,anchor=item["preview"]["anchor"])
                response=run(step)["steps"][0]
                time.sleep(.08)
                lines=[s.split() for s in events() if "-event " in s]
                assert response["applied"] and response["end_point"]==[299,179],response
                assert lines[0][0]=="button-press-event" and lines[-1][0]=="button-release-event",lines
                assert 50<=int(lines[-1][1])-int(lines[0][1])<=54,lines
                assert any(a[0]=="motion-notify-event" for a in lines),lines
                call("stop")
                print("Verified drag",len(lines),"app events, including press, motion and release")
                return
            if "--goal-only" in sys.argv:
                time.sleep(.42)
                item,preview=call("observe",region=[10,130,495,116],preview=True)
                step=dict(action="click",via="preview",target="Center button",
                          point=[245,58],anchor=item["preview"]["anchor"])
                data=run(step,goal_region=caption)
                assert data["feedback"]["state"]=="matched",data
                assert data["verification"]["matches"]==1 and data["verification"]["source"]=="ocr"
                assert data["verification"]["frame"]>data["feedback"]["after_frame"]
                assert "preview" not in data and "_preview_jpeg" not in data
                assert events().count("clicked-1")==1,events()
                call("stop")
                print("Verified X11 one-call text receipt, one click and UPDATED label",
                      data["feedback"]["elapsed_ms"],"ms after input")
                return
            if "--feedback-only" in sys.argv:
                # The Xvfb fixture reports both the actual button event and a
                # new visible caption. Its two roles use different rectangles.
                time.sleep(.42)
                item,preview=call("observe",region=[10,130,495,116],preview=True)
                step=dict(action="click",via="preview",target="Center button",
                          point=[245,58],anchor=item["preview"]["anchor"])
                data,screen=run(step,preview_region=caption,watch_region=[125,18,262,64],
                                preview_timeout_ms=900)
                assert screen.size==(502,78)
                assert data["feedback"]["state"]=="changed",data
                assert data["preview"]["frame"]>data["feedback"]["after_frame"]
                assert events().count("clicked-1")==1,events()
                assert call("inspect",region=caption,ocr=True,match="UPDATED")["count"]==1
                call("stop")
                print("Verified X11 one-call feedback, one application receipt and UPDATED caption",
                      data["feedback"]["elapsed_ms"],"ms after input")
                return
            if "--preview-only" in sys.argv:
                # The fixture places the button in the third band. No UIA, AT-SPI or OCR.
                time.sleep(.42)  # let the initial GTK focus transition finish
                item,preview=call("observe",region=[10,130,495,116],preview=True)
                step=dict(action="click",via="preview",target="Center button",
                          point=[245,58],anchor=item["preview"]["anchor"])
                assert not run(step,apply=False)["steps"][0]["applied"]
                run(step,dict(action="wait_change",region=caption,threshold=.003,timeout_ms=1500))
                assert events().count("clicked-1")==1,events()
                call("stop")
                print("Verified crop-relative targeting and application receipt")
                return
            item, preview = call("observe",region=caption,preview=True)
            assert preview.size==(502,78)
            assert call("inspect",region=caption,ocr=True,match="READY")["count"]==1
            item=call("inspect",match="Activate1",ocr=False)
            assert item["count"]==1 and item["source"]=="accessibility",item
            button=item["targets"][0]
            step=dict(action="click",target="Activate1",anchor=button["anchor"])
            plan=run(step,apply=False)
            assert not plan["steps"][0]["applied"] and not events()
            run(dict(step,action="move"))
            until=time.monotonic()+.6
            while not call("observe")["stream"]["overlay"]["cursor_visible"]:
                assert time.monotonic()<until,"No visible mouse feedback"
                time.sleep(.015)
            applied=run(step,dict(action="wait_change",region=caption,threshold=.003,timeout_ms=1500))
            assert applied["steps"][0]["applied"]
            assert call("observe",region=caption,verify_goal=True)["verification"]["matched"]
            print("preview, OCR, accessibility, dry run, anchored click, visual feedback OK",flush=True)
            run(dict(action="hold",keys=["right","j"],duration_ms=80))
            assert "down-j" in events() and "up-j" in events(),events()
            run(dict(action="key",key="shift+tab"),dict(action="type",text="Rosa 42",wait_ms=120))
            # XTest flush precedes the GTK entry change callback.
            until=time.monotonic()+1
            while "typed-Rosa 42" not in events() and time.monotonic()<until:time.sleep(.01)
            assert "typed-Rosa 42" in events(), events()
            blocked=run(dict(action="hold",keys=["p"],duration_ms=100),expect="Textfeld")
            assert "down-p" not in events() and blocked["input_state"]=="stopped"
            call("stop")
            print("simultaneous keys, type, text field guard OK",flush=True)
        first_clicks=events().count("clicked-1")
        assert first_clicks==int(not switch_only)
        step=dict(action="click",target="Activate1")
        token=call("start",window=one["window"],goal="Verify window switch",activate=True)["session"]
        step["anchor"]=call("inspect",match="Activate1",ocr=False)["targets"][0]["anchor"]
        run(dict(action="focus",window=two["window"]))
        run(step,expect="Zielreferenz")
        # A flush to XTest need not mean GTK has delivered the event. Wait
        # for the neutral application's change in the second window.
        run(dict(action="click",target="Activate2",via="accessibility"),
            dict(action="wait_change",region=caption,threshold=.003,timeout_ms=1500))
        assert events().count("clicked-1")==first_clicks and events().count("clicked-2")==1, events()
        run(dict(action="key",key="tab"),dict(action="type",text="Test",wait_ms=120),expect="Tastaturziel")
        assert "unexpected" not in events()
        call("stop")
        print("switch, stale target and secure field OK",flush=True)
        token=call("start",window=two["window"],goal="Check stop gesture",activate=True)["session"]
        d=display.Display()
        code=d.keysym_to_keycode(XK.string_to_keysym("Escape"))
        xtest.fake_input(d,X.KeyPress,code)
        d.sync()
        time.sleep(.18)
        xtest.fake_input(d,X.KeyRelease,code)
        d.sync()
        blocked=call("inspect",expect="Esc")
        assert blocked["requires_user_resume"]
        call("stop")
        d.close()
        print("Esc OK",n,"stdio calls",flush=True)
    finally:
        server.stdin.close()
        server.wait(timeout=4)
        app.terminate()
        app.wait(timeout=4)


if __name__=="__main__":
    if os.getenv("SKYUSE_ISOLATED_XVFB")!="1" or not Path("/.dockerenv").exists():
        raise SystemExit("Run only inside the disposable Xvfb container.")
    if "--panel" in sys.argv:
        panel()
    else:
        exercise()
