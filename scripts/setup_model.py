"""Explicit CLI-only model setup. No screen capture or desktop input."""
import argparse
import io
import json
import os
from pathlib import Path
import sys
import tempfile
from time import perf_counter

sys.path.insert(0,str(Path(__file__).resolve().parent))
from skydive_pipeline.config import CustomDecision, LiveSchedule, Settings, model_file
from skydive_pipeline.decision import answer_map, trusted_choice
from skydive_pipeline.transport import image_url, post, remote_region, verify


def save(path,data):
    if path.exists() and not path.is_file() or path.is_symlink():
        raise ValueError("Keine reguläre Modellkonfiguration.")
    path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False,mode="w",encoding="utf-8") as handle:
        temp=Path(handle.name)
        json.dump(data,handle,indent=2,ensure_ascii=False)
        handle.write("\n")
    try:temp.replace(path)
    finally:temp.unlink(missing_ok=True)


def check_motion(settings):
    from types import SimpleNamespace
    from skydive_pipeline.motion_service import motion_advisor
    from skydive_pipeline.control import authorized_keys
    model=motion_advisor(settings)
    fake=SimpleNamespace(goal="Align the visible marker with the moving target, then wait.")
    print("Entscheidungsdienst",model.model,"für Bewegungsmerkmale")
    for seen in (True,False):
        start=perf_counter()
        facts=dict(marker_visible=seen,axis="horizontal",motion_target=seen,
                   relative_to_marker="RIGHT" if seen else None)
        answer=model.choose(fake,{"A0":"Move right towards the visible target."},facts)
        keys=authorized_keys(answer,{"A0":("right",)},{"right"},0)
        print("Künstliche Beobachtung",("sichtbar" if seen else "verdeckt"),
              "→",answer["choice"],answer["_gate"],round((perf_counter()-start)*1000),"ms")
        if bool(keys)!=seen:
            raise RuntimeError("Die simulierte Eingabefreigabe war nicht verlässlich.")
    print("2/2 Freigaben korrekt. Kein Bildschirmbild und keine Eingabe verwendet.")


def configure(args):
    path=model_file()
    if args.reset:
        if path.is_file():
            if path.is_symlink():raise ValueError("Keine reguläre Modellkonfiguration.")
            CustomDecision.model_validate_json(path.read_text(encoding="utf-8-sig"))
            path.unlink()
        print("SkyUse liest die vom Modellmanager bereitgestellte Verbindung. Ohne Dienst bleibt die native Bedienung verfügbar.")
        return
    if not any((args.protocol,args.url,args.name,args.checkpoint,args.token_env,args.allow_remote_images,args.compact_vision)):
        print("1  Aktiven Entscheidungsdienst automatisch erkennen")
        print("2  SystemOne-Dienst für Text und Bilder")
        print("3  Lokaler Dienst für Textentscheidungen über /v1/decide")
        print("4  Vision-Modell mit OpenAI-kompatibler Chat-API")
        choice=input("Auswahl [1] ").strip() or "1"
        if choice=="1":
            if path.exists() and input("Eigene Verbindung entfernen und zur automatischen Erkennung wechseln? [j/N] ").strip().lower() not in ("j","ja","y","yes"):
                print("Eigene Verbindung beibehalten.")
                return
            args.reset=True
            return configure(args)
        if choice not in ("2","3","4"):raise ValueError("Bitte 1 bis 4 wählen.")
        args.protocol={"2":"systemone","3":"decide","4":"openai"}[choice]
        args.url=input("Basisadresse des laufenden Servers ").strip()
        args.name=input("Exakte Modell-ID ").strip()
        args.token_env=input("Name der Umgebungsvariable für den Schlüssel, bei Bedarf [leer] ").strip()
        if args.url.startswith("https://") and args.protocol!="decide":
            print("Bei externem Betrieb gehen Ziel, Auswahltexte und die freigegebenen Bildausschnitte an diesen Server.")
            print("Bei kontinuierlicher Analyse können Kosten pro Bild anfallen.")
            args.allow_remote_images=input("Nur bei gewünschter externer Bildanalyse FREIGEBEN eingeben ").strip()=="FREIGEBEN"
    schedule=LiveSchedule(parallel=args.parallel,stagger_ms=args.stagger_ms,latency_target_ms=args.latency_target_ms)
    spec=CustomDecision(protocol=args.protocol,url=args.url,model=args.name,token_env=args.token_env or "",
                        checkpoint=args.checkpoint or "",timeout_s=(3 if args.protocol=="decide" else 15) if args.timeout is None else args.timeout,
                        allow_remote_images=args.allow_remote_images,compact_vision=args.compact_vision,live=schedule)
    # Preserve compatibility with clients that predate this optional flag.
    save(path,spec.model_dump(exclude=set() if spec.compact_vision else {"compact_vision"}))
    print("Modellverbindung gespeichert in",path)
    print("Aktiv ab der nächsten SkyUse-Sitzung. Mit skyuse check zwei künstliche Beispiele prüfen.")
    if spec.token_env and not os.getenv(spec.token_env):
        print("Die Schlüsselvariable fehlt in dieser Umgebung. Nach dem Setzen auch den Client neu starten.")


def check(parallel=None,motion=False):
    from skydive_pipeline.connection import capabilities, require_input
    settings=Settings.load()
    ep=settings.decision
    if motion or "image" not in capabilities(ep):
        if parallel is not None:raise RuntimeError("Paralleltest erfordert einen lokalen Bilddienst.")
        require_input(settings,"text")
        if motion or "motion_facts" in capabilities(ep):return check_motion(settings)
        from skydive_pipeline.text_choice import choose
        for color in ("Red","Blue"):
            result=choose(ep,"Current color: "+color,"What is the current color?",["Red","Blue"],keys=["RED","BLUE"])
            if result["choice"]!=color:raise RuntimeError("Textauswahl nicht verlässlich.")
        print("2/2 Textfragen richtig. Kein Bildschirmbild und keine Eingabe verwendet.")
        return
    from PIL import Image,ImageDraw
    require_input(settings,"image")
    if parallel is not None:
        if type(parallel) is not int or not 1<=parallel<=16:raise ValueError("parallel muss zwischen 1 und 16 liegen.")
        if getattr(ep,"remote",False):raise RuntimeError("Paralleltest nur für lokale Dienste. Keine Anfrage gesendet.")
    print("Modell",ep.model,"   ",getattr(ep,"protocol","systemone"),
          "   ", "externer Dienst" if getattr(ep,"remote",False) else "lokaler Dienst")
    verify(ep)
    choices=[{"value":v,"description":v.title()+" side"} for v in ("LEFT","RIGHT")]
    q={"type":"choice","name":"side","choices":choices,
       "instructions":"On which side of the panel is the large black circle?"}
    def panel(x,y):
        im=Image.new("RGB",(320,180),"white")
        ImageDraw.Draw(im).ellipse([x-36,y-36,x+36,y+36],fill="black")
        data=io.BytesIO()
        im.save(data,format="JPEG",quality=90)
        return image_url(data.getvalue())

    def classify(image):
        started=perf_counter()
        with remote_region():
            result=post(ep,"/v1/systemone",{"state":{"goal":"Locate the circle"},
                        "images":[image],"questions":{"side":q}},
                        **({"compact":True} if getattr(ep,"compact_vision",False) else {}))
        response=answer_map(result)
        if set(response)!={"side"}:raise ValueError("Unerwartete Antwort.")
        ans=response["side"]
        pick,_=trusted_choice(ans,("LEFT","RIGHT"),settings.min_confidence,settings.min_margin)
        return pick,started,perf_counter()

    passed=0
    for side,x in (("LEFT",50),("RIGHT",270)):
        pick,started,done=classify(panel(x,90))
        passed+=pick==side
        print("Künstliches Testbild",side,"→",pick or "unsicher",round((done-started)*1000),"ms")
    if passed!=2:raise RuntimeError("Verbindung steht, aber die Bilderkennung war nicht zuverlässig.")
    print("2/2 richtig. Kein Bildschirmbild und keine Eingabe verwendet.")
    if parallel is None:return
    from concurrent.futures import ThreadPoolExecutor
    from statistics import median
    from threading import Barrier
    gate=Barrier(parallel,timeout=10)
    def assess(i):
        x=55+8*(i//2)
        image=panel(320-x if i%2 else x,55+9*(i%8))
        gate.wait()
        pick,start,end=classify(image)
        return start,end,pick==("RIGHT" if i%2 else "LEFT")
    with ThreadPoolExecutor(max_workers=parallel) as pool:
        rows=list(pool.map(assess,range(parallel)))
    durations=[(end-start)*1000 for start,end,_ in rows]
    elapsed=(max(r[1] for r in rows)-min(r[0] for r in rows))*1000
    correct=sum(r[2] for r in rows)
    print(f"Paralleltest mit {correct}/{parallel} richtigen Antworten. Median {median(durations):.0f} ms.\n"
          f"Alle Antworten nach {elapsed:.0f} ms, {sum(t<1000 for t in durations)}/{parallel} unter 1 s")
    if correct!=parallel:raise RuntimeError("Paralleltest mit unsicheren oder falschen Entscheidungen.")


def main():
    if sys.argv[1:2]==["check"]:
        parser=argparse.ArgumentParser(prog="skyuse check",description="Verbindung mit künstlichen Testdaten prüfen.")
        parser.add_argument("--parallel",type=int,choices=range(1,17),metavar="1–16",
                            help="Danach gleichzeitig weitere Testbilder prüfen. Nur lokal.")
        parser.add_argument("--motion",action="store_true",help="Lokale Bewegungsentscheidungen ohne Bilder prüfen.")
        args=parser.parse_args(sys.argv[2:])
        if args.motion:
            if args.parallel is not None:parser.error("--motion ohne --parallel aufrufen.")
            return check(motion=True)
        return check(args.parallel)
    parser=argparse.ArgumentParser(prog="skyuse model",description="Eigenes Entscheidungsmodell anbinden.")
    parser.add_argument("--protocol",choices=["systemone","openai","decide"])
    parser.add_argument("--compact-vision",action="store_true",
                        help="Nur lokale visuelle Einzelhinweise als Buchstaben mit Token-Wahrscheinlichkeiten anfragen.")
    parser.add_argument("--checkpoint",help="Erwarteter Modellstand am lokalen /v1/decide-Dienst.")
    parser.add_argument("--url",help="Lokale HTTP- oder externe HTTPS-Adresse, optional mit /v1.")
    parser.add_argument("--name",help="Exakte Modell-ID aus /v1/models.")
    parser.add_argument("--token-env",help="Name der Umgebungsvariable, niemals den API-Schlüssel angeben.")
    parser.add_argument("--timeout",type=float,help="Sekunden je Anfrage. Standard 15 für Bilder, 3 für Bewegungen.")
    parser.add_argument("--parallel",type=int,default=1,help="Maximal 1–16 Bildanfragen, externe Dienste nur 1.")
    parser.add_argument("--stagger-ms",type=int,default=0,help="Mindestabstand zwischen den Starts von Bildanfragen.")
    parser.add_argument("--latency-target-ms",type=int,help="Lastregelung nach dem Bildalter einschalten.")
    parser.add_argument("--allow-remote-images",action="store_true",help="Ziel und Bildausschnitte an den angegebenen HTTPS-Dienst senden.")
    parser.add_argument("--reset","--automatic",action="store_true",help="Eigene Verbindung entfernen und den bereitgestellten Dienst automatisch erkennen.")
    configure(parser.parse_args(sys.argv[2:]))


if __name__=="__main__":
    try:main()
    except RuntimeError as ex:
        print(str(ex),file=sys.stderr)
        raise SystemExit(2)
    except (KeyError,StopIteration,TypeError,AttributeError,ValueError,OSError,EOFError):
        print("Modellverbindung ungültig. Server, vollständige Modell-ID, Umgebungsvariable und Bildfreigabe prüfen.",file=sys.stderr)
        raise SystemExit(2)
