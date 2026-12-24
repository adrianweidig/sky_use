"""One reversible click in a child window. --with-model also tests a shared session."""
import ctypes
from ctypes import wintypes
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def surface():
    import tkinter as tk
    root = tk.Tk()
    root.title("Skydive Pipeline Test")
    root.geometry("480x220+220+180")
    label = tk.Label(root, text="Ready", font=("Segoe UI", 22))
    label.pack(pady=25)
    def complete():
        label.configure(text="Completed")
    tk.Button(root, text="Start", command=complete, font=("Segoe UI", 18)).pack()
    root.update()
    user = ctypes.WinDLL("user32")
    user.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    user.GetAncestor.restype = wintypes.HWND
    import os
    print(f"{user.GetAncestor(root.winfo_id(), 2)}.{os.getpid()}", flush=True)
    root.after(90000, root.destroy)
    root.mainloop()


def shared_test(window):
    import skytools
    def invoke(tool, **params):
        response=skytools.invoke("skydive_"+tool,params)
        if response.get("error"):
            raise RuntimeError(response["error"])
        return response
    windows=invoke("windows",query="Skydive Pipeline Test")["windows"]
    assert any(item["window"]==window for item in windows)
    if not invoke("status")["decision"]:
        raise RuntimeError("Lokales Entscheidungsmodell fehlt.")
    session=invoke("start",window=window,goal="Use the Start button to show Completed",
                   activate=True,success_label="Completed",idle_seconds=60)["session"]
    try:
        before=invoke("observe",session=session,verify_goal=True,assess="Click Start")
        assert not before["verification"]["matched"]
        print("Assessment",before["assessment"],flush=True)
        preview=invoke("pipeline",session=session,apply=False,
                       steps=[{"action":"click","target":"Start","effect":"navigate","expect":"Completed"}])
        print("Attached",preview.get("status"),preview.get("reason",""),flush=True)
        assert preview.get("stream",{}).get("task",{}).get("model_calls",0)>=2
        outcome=invoke("run",session=session,plan=[{"action":"click","target":"Start","via":"ocr"}],apply=True)
        assert outcome["steps"][0]["applied"]
        after=invoke("observe",session=session,verify_goal=True)
        print("Verified",after["verification"],after["stream"]["task"],flush=True)
        if not after["verification"]["matched"]:
            print("Visible test labels",invoke("inspect",session=session,ocr=True).get("targets"))
        assert after["verification"]["matched"] and after["stream"]["task"]["actions"]==1
    finally:
        invoke("stop",session=session)
        import sky
        h=sky.K.OpenEventW(0x100000,False,sky.STOP)
        if h:
            sky.K.CloseHandle(h)
            raise RuntimeError("Die abgeschlossene Sitzung blockiert den nächsten Start.")


def main():
    if "--surface" in sys.argv:
        surface()
        return
    sys.path.insert(0, str(ROOT / "scripts"))
    from skydive_pipeline.config import Settings
    from skydive_pipeline.pipeline import Pipeline
    child = subprocess.Popen([sys._base_executable, "-B", __file__, "--surface"],
                             stdout=subprocess.PIPE, text=True,
                             creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        window = child.stdout.readline().strip()
        if not window.endswith("." + str(child.pid)):
            raise RuntimeError("Eigenes Testfenster nicht verfügbar.")
        if "--with-model" in sys.argv:
            return shared_test(window)
        settings = Settings.load()
        settings.decision_mode = "events"
        result = Pipeline(settings).run(window, "Testschaltfläche öffnen",
            [{"action":"click","target":"Start","effect":"navigate","expect":"Completed"}], True)
        print(json.dumps(result, ensure_ascii=False))
        if not result.get("steps") or not result["steps"][0].get("verified"):
            raise SystemExit(1)
    finally:
        child.terminate()
        child.wait(timeout=5)


if __name__ == "__main__":
    main()
