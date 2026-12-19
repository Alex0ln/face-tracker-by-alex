"""Pruebas de estabilidad (Fase 1) y de regresion de Face Tracker by Alex.

Uso:  .venv/bin/python tests/test_stability.py face_tracker_alex.py
Sale con codigo 0 si todo pasa. Cada prueba indica el error de la auditoria que cubre (E-xx).
"""
import http.client
import math
import os
import socket
import sys
import tempfile
import threading
import time
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import IDENT, WS, bpy, face_mesh, frame_bin, load_addon, pump, simple_rig  # noqa: E402

ADDON = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else "face_tracker_alex.py")
RESULTS = []
mod = None


SKIP = [x for x in os.environ.get("FTA_SKIP", "").split(",") if x]


def test(name):
    def deco(fn):
        global mod
        if any(name.startswith(x) for x in SKIP):
            RESULTS.append((None, name, "omitida", 0.0))
            return fn
        t0 = time.perf_counter()
        try:
            detail = fn()
            RESULTS.append((True, name, detail or "", time.perf_counter() - t0))
        except AssertionError as e:
            RESULTS.append((False, name, str(e), time.perf_counter() - t0))
        except Exception:
            RESULTS.append((False, name, traceback.format_exc().strip().splitlines()[-1], time.perf_counter() - t0))
        finally:
            if mod is not None and mod._running:
                try:
                    bpy.ops.fta.stop()
                except Exception:
                    pass
        return fn
    return deco


def server():
    if not mod._running:
        bpy.ops.fta.start()
    return mod.HTTP_PORT


def post(path, body, port=None):
    c = http.client.HTTPConnection("127.0.0.1", port or mod.HTTP_PORT, timeout=5)
    try:
        c.request("POST", path, body)
        return c.getresponse().status
    finally:
        c.close()


mod = load_addon(ADDON)
sc = bpy.context.scene
cara = face_mesh(sc)
rig = simple_rig(sc)
cara.parent = rig
sc.fta.target, sc.fta.armature = cara, rig
sc.fta.rec_countdown = 0
mod.fill_rows(cara)
mod.fill_bones(rig)
NAMES = ["jawOpen", "eyeBlinkLeft", "mouthSmileLeft"]


# ------------------------------------------------------------------ ciclo de vida
@test("E-01 registro a medias no bloquea la reactivacion")
def _():
    global mod
    mod.unregister()
    orig = mod.classes

    class Mala(bpy.types.PropertyGroup):
        x: bpy.props.FloatProperty(options={"NO_EXISTE"})
    mod.classes = orig[:5] + (Mala,) + orig[5:]
    try:
        mod.register()
        raise AssertionError("el registro con una clase mala deberia fallar")
    except ValueError:
        pass
    finally:
        mod.classes = orig
    mod.register()
    assert hasattr(bpy.types.Scene, "fta"), "Scene.fta no quedo registrado"
    return "reactivado tras un fallo"


@test("E-01 registro sobre una registracion vieja (recarga sin desactivar)")
def _():
    mod.register()          # sin unregister previo: clases viejas ya registradas
    assert hasattr(bpy.types.Scene, "fta")
    return "ok"


@test("E-12 desactivar y activar 5 veces seguidas")
def _():
    for _ in range(5):
        mod.unregister()
        mod.register()
    sc.fta.target = cara
    return "5 ciclos"


@test("E-02 desactivar el addon mientras graba guarda la toma")
def _():
    sc.fta.target, sc.fta.armature, sc.fta.rec_countdown = cara, rig, 0
    port = server()
    mod.toggle_record()
    ws = WS(port)
    ws.text({"t": "names", "names": NAMES})
    for k in range(30):
        ws.send(frame_bin(100 + k / 30, NAMES, {"jawOpen": 0.3 + 0.2 * math.sin(k / 4)}, IDENT))
    time.sleep(0.4)
    pump(mod)
    ws.close()
    n = len(mod._rec["samples"])
    before = len(sc.fta_takes)
    mod.unregister()
    mod.register()
    after = len(sc.fta_takes)
    sc.fta.target = cara
    assert after == before + 1, "la toma se perdio (%d muestras)" % n
    return "%d muestras guardadas como %s" % (n, sc.fta_takes[-1].name)


@test("E-04 detener durante la cuenta regresiva no graba solo al reiniciar")
def _():
    server()
    sc.fta.rec_countdown = 3
    mod.toggle_record()
    assert mod._rec.get("cd_until"), "no empezo la cuenta regresiva"
    bpy.ops.fta.stop()
    if mod._rec.get("cd_until"):
        mod._rec["cd_until"] = time.time() - 1      # el usuario reinicia cuando la cuenta ya habria terminado
    bpy.ops.fta.start()
    time.sleep(0.05)
    pump(mod, 2)
    grabando = mod._rec["on"]
    sc.fta.rec_countdown = 0
    if grabando:
        mod.toggle_record()
    assert not grabando, "empezo a grabar solo"
    return "sin grabacion fantasma"


@test("E-11 puerto ocupado: mensaje claro y sin servidores a medias")
def _():
    blocker = socket.socket()
    blocker.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)   # el puerto puede estar en TIME_WAIT
    blocker.bind(("0.0.0.0", mod.HTTP_PORT))
    blocker.listen(1)
    msg = ""
    try:
        try:
            bpy.ops.fta.start()
        except RuntimeError as e:
            msg = str(e)
    finally:
        blocker.close()
    assert not mod._running and not mod._servers, "quedo un servidor a medias"
    assert "en uso" in msg, "mensaje poco claro: %s" % msg[:80]
    return msg.split("Error: ")[-1][:70]


@test("E-10 detener el servidor cierra las conexiones abiertas")
def _():
    port = server()
    ws = WS(port)
    ws.text({"t": "hello", "dev": "prueba"})
    time.sleep(0.2)
    t0 = time.time()
    bpy.ops.fta.stop()
    ws.s.settimeout(0.5)
    cerrada = None
    while time.time() - t0 < 5 and cerrada is None:
        try:
            if ws.s.recv(4096) == b"":        # los mensajes de estado pendientes se descartan
                cerrada = time.time() - t0
        except TimeoutError:
            continue
        except OSError:
            cerrada = time.time() - t0
    ws.close()
    assert cerrada is not None, "la conexion siguio abierta 5 s con el servidor detenido"
    return "cerrada a los %.1f s: la pagina se entera y se reconecta" % cerrada


@test("E-13 en reposo el temporizador consulta menos")
def _():
    server()
    mod._stats["last_rx"] = 0.0
    iv = mod.poll()
    assert iv and iv >= 0.04, "intervalo en reposo %.4f s" % (iv or 0)
    mod._stats["last_rx"] = time.time()
    iv2 = mod.poll()
    assert iv2 and iv2 < 0.02, "intervalo con datos %.4f s" % (iv2 or 0)
    return "reposo %.0f Hz · con datos %.0f Hz" % (1 / iv, 1 / iv2)


@test("E-18 calibrar con la cabeza girada no hace saltar el cuello")
def _():
    bpy.ops.fta.take_live()
    sc.fta.target, sc.fta.armature = cara, rig

    def M(y):
        c, s_ = math.cos(y), math.sin(y)
        return [c, 0, -s_, 0, 0, 1, 0, 0, s_, 0, c, 0, 0, 0, -50, 1]

    def ang(a, b):
        return math.degrees(2 * math.acos(min(1.0, abs(sum(x * y for x, y in zip(a, b))))))
    mod.begin_calibration()
    t, prev, peor = 700.0, None, 0.0
    for _k in range(40):
        t += 1 / 30
        mod.process({"latest": {"jawOpen": 0.5}, "matrix": M(0.2), "pose": None, "vis": None, "pn": None,
                     "hands": None, "ts": t, "seq": 0})
        q = tuple(rig.pose.bones["Neck"].rotation_quaternion)
        if prev:
            peor = max(peor, ang(prev, q))
        prev = q
    assert peor < 0.5, "el cuello salto %.1f grados al terminar de calibrar" % peor
    return "maximo cambio por cuadro %.2f grados" % peor


# ------------------------------------------------------------------ datos invalidos
@test("E-03 mensajes mal formados no cortan la conexion")
def _():
    import array
    import struct
    port = server()
    ws = WS(port)
    ws.text({"t": "names", "names": NAMES})
    ws.send(b"\x00" * 7)
    ws.send(struct.pack("<d", 1.0) + array.array("f", [2, 16, 0, 1e9]).tobytes())
    ws.send(struct.pack("<d", 1.0) + array.array("f", [2, 1, 3]).tobytes())       # dice 3 gestos, no trae
    ws.text([1, 2, 3])
    ws.send(b"\xff\xfe", op=1)
    time.sleep(0.2)
    c0 = mod._state["count"]
    ws.send(frame_bin(200, NAMES, {"jawOpen": 0.2}, IDENT))
    time.sleep(0.3)
    ok = mod._state["count"] > c0
    ws.close()
    assert ok, "la conexion murio tras un mensaje malo"
    return "%d mensajes malos descartados, conexion viva" % mod._stats.get("bad", 0)


@test("E-06 NaN e infinito nunca llegan a los huesos ni a las shape keys")
def _():
    port = server()
    bpy.ops.fta.take_live()

    def M(y):   # cabeza girada (con la cabeza recta un NaN no se nota)
        c, s_ = math.cos(y), math.sin(y)
        return [c, 0, -s_, 0, 0, 1, 0, 0, s_, 0, c, 0, 0, 0, -50, 1]
    mod.begin_calibration()
    ws = WS(port)
    ws.text({"t": "names", "names": NAMES})
    for k in range(25):
        ws.send(frame_bin(300 + k / 30, NAMES, {"jawOpen": 0.5}, M(0.2)))
        time.sleep(0.01)
        pump(mod, 1)
    time.sleep(0.2)
    pump(mod)
    neck0 = tuple(rig.pose.bones["Neck"].rotation_quaternion)
    bad = M(0.2)
    bad[0] = float("nan")
    ws.send(frame_bin(301.5, NAMES, {"jawOpen": float("nan"), "eyeBlinkLeft": float("inf")}, bad))
    time.sleep(0.3)
    pump(mod)
    neck1 = tuple(rig.pose.bones["Neck"].rotation_quaternion)
    jaw = cara.data.shape_keys.key_blocks["jawOpen"].value
    ws.close()
    assert all(math.isfinite(x) for x in neck1) and math.isfinite(jaw)
    salto = math.degrees(2 * math.acos(min(1.0, abs(sum(a * b for a, b in zip(neck0, neck1))))))
    assert salto < 0.5, "el cuello salto %.1f grados con un cuadro NaN" % salto
    return "cuello estable (%.2f grados)" % salto


@test("E-05 mensaje fragmentado sin fin: el servidor lo corta")
def _():
    port = server()
    ws = WS(port)
    cortado = False
    try:
        ws.send(b"x" * 60000, op=2, fin=False)
        for _ in range(80):
            ws.send(b"x" * 60000, op=0, fin=False)
        time.sleep(0.3)
        ws.s.settimeout(1.0)
        cortado = ws.s.recv(10) == b""
    except (ConnectionError, OSError):
        cortado = True
    ws.close()
    assert cortado, "acepto mas de 4.8 MB sin terminar"
    return "cortado al pasar %d MB" % (mod.WS_MAX_MSG // (1024 * 1024))


@test("HTTP con datos invalidos no rompe el servidor")
def _():
    server()
    casos = ((b"{no json", 400), (b"[1, 2]", 400), (b'{"_p": ' + b'["a"]' * 1 + b'}', 200),
             (b'{"_m": [' + b'"x",' * 15 + b'"x"]}', 400), (b'{"_h": [{"s": "L", "w": 5}]}', 200))
    got = [post("/data", b) for b, _ in casos]
    esperado = [c for _, c in casos]
    assert got == esperado, "obtenido %s, esperado %s" % (got, esperado)
    assert post("/range", b'{"max": 5}') == 200
    assert post("/data", b'{"jawOpen": 0.3, "_ts": 5.0}') == 200, "el servidor no sigue respondiendo"
    return "invalido=400, ignorable=200, servidor sigue vivo"


# ------------------------------------------------------------------ audio
@test("E-07 audio sin toma se borra del disco")
def _():
    server()
    assert post("/audio?ts=1&ext=webm", b"0" * 1000) == 200
    fp = mod._state["audio_q"][-1][0]
    mod._state["audio_q"] = [(p, t, ti - 60) for p, t, ti in mod._state["audio_q"]]
    pump(mod, 1)
    assert not os.path.exists(fp), "quedo el archivo %s" % os.path.basename(fp)
    return "archivo temporal borrado"


@test("E-08 audios que llegan a la vez no se pierden")
def _():
    server()
    mod._state["audio_q"] = []
    errs = []

    def up(i):
        try:
            post("/audio?ts=%d&ext=webm" % (5000 + i), b"1" * 200)
        except Exception as e:
            errs.append(e)
    ths = [threading.Thread(target=up, args=(i,)) for i in range(12)]
    for t in ths:
        t.start()
    for _ in range(6):
        pump(mod, 1)
    for t in ths:
        t.join()
    pump(mod, 1)
    n = len(mod._state["audio_q"])
    for fp, _ts, _t in mod._state["audio_q"]:
        mod._rm(fp)
    mod._state["audio_q"] = []
    assert n == 12 and not errs, "llegaron 12, quedaron %d" % n
    return "12 de 12 conservados"


@test("Tope de audio temporal en disco")
def _():
    server()
    old = mod.AUDIO_TMP_MAX
    mod.AUDIO_TMP_MAX = 1500
    try:
        st = post("/audio?ts=1&ext=webm", b"0" * 2000)
    finally:
        mod.AUDIO_TMP_MAX = old
    assert st == 507, "acepto audio por encima del tope (%s)" % st
    return "rechazado con 507"


# ------------------------------------------------------------------ regresion
@test("Regresion: la cara llega a las shape keys")
def _():
    bpy.ops.fta.take_live()
    mod._calib["R0"] = None          # sin calibracion previa (otra prueba dejo una cara neutra distinta)
    port = server()
    ws = WS(port)
    ws.text({"t": "names", "names": NAMES})
    for k in range(15):
        ws.send(frame_bin(400 + k / 30, NAMES, {"jawOpen": 0.7, "mouthSmileLeft": 0.4}, IDENT))
    time.sleep(0.3)
    pump(mod)
    ws.close()
    jaw = cara.data.shape_keys.key_blocks["jawOpen"].value
    assert jaw > 0.4, "jawOpen=%.3f" % jaw
    return "jawOpen=%.2f" % jaw


@test("Regresion: cuadros de cuerpo (pose + imagen) se aceptan intactos")
def _():
    port = server()
    ws = WS(port)
    ws.text({"t": "names", "names": NAMES})
    pose = [((i % 7) - 3) * 0.05 for i in range(99)]
    vis = [0.9] * 33
    img = [640, 480] + [0.5] * 66
    bad0 = mod._stats.get("bad", 0)
    c0 = mod._state["count"]
    ws.send(frame_bin(800, NAMES, {"jawOpen": 0.3}, IDENT, pose, vis, img))
    time.sleep(0.3)
    fr = mod._state["frame"]
    ws.close()
    assert mod._state["count"] == c0 + 1, "el cuadro no llego"
    assert mod._stats.get("bad", 0) == bad0, "se marco como malo: %s" % mod._stats.get("bad_why")
    assert len(fr["pose"]) == 99 and len(fr["vis"]) == 33 and len(fr["img"]) == 68
    assert abs(fr["pose"][1] - pose[1]) < 1e-6
    return "pose 99 + visibilidad 33 + imagen 68 valores"


@test("Regresion: grabar, revisar, limpiar, exportar y borrar una toma")
def _():
    server()
    sc.fta.rec_countdown = 0
    mod.toggle_record()
    t = 500.0
    for k in range(45):
        t += 1 / 30
        mod.process({"latest": {"jawOpen": 0.4 + 0.3 * math.sin(k / 5)}, "matrix": IDENT, "pose": None, "vis": None,
                     "pn": None, "hands": None, "ts": t, "seq": 0})
    mod.toggle_record()
    tk = sc.fta_takes[-1]
    sc.fta_take_idx = len(sc.fta_takes) - 1
    assert bpy.ops.fta.take_use() == {"FINISHED"}
    assert bpy.ops.fta.take_clean() == {"FINISHED"}
    d = tempfile.mkdtemp()
    fbx, bvh = os.path.join(d, "t.fbx"), os.path.join(d, "t.bvh")
    sc.fta_take_idx = len(sc.fta_takes) - 2
    assert bpy.ops.fta.take_export(filepath=fbx, fmt="FBX") == {"FINISHED"}
    assert bpy.ops.fta.take_export(filepath=bvh, fmt="BVH") == {"FINISHED"}
    assert os.path.getsize(fbx) > 1000 and os.path.getsize(bvh) > 100
    n = len(sc.fta_takes)
    assert bpy.ops.fta.take_delete("EXEC_DEFAULT") == {"FINISHED"}
    assert len(sc.fta_takes) == n - 1
    bpy.ops.fta.take_live()
    return "%s: %s" % (tk.name, tk.info)


@test("Regresion: perfil de personaje ida y vuelta")
def _():
    fp = os.path.join(tempfile.mkdtemp(), "perfil.json")
    cara.fta_rows[0].gain = 1.7
    assert bpy.ops.fta.profile_save(filepath=fp) == {"FINISHED"}
    cara.fta_rows[0].gain = 1.0
    assert bpy.ops.fta.profile_load(filepath=fp) == {"FINISHED"}
    assert abs(cara.fta_rows[0].gain - 1.7) < 1e-4
    return "ganancia restaurada"


@test("Regresion: rango de expresiones por la red")
def _():
    server()
    assert post("/range", b'{"max": {"jawOpen": 0.6, "x": "no"}}') == 200
    pump(mod, 1)
    r = mod.get_range(sc)
    mod.set_range(sc, None)
    assert r and abs(r.get("jawOpen", 0) - 0.6) < 1e-4 and "x" not in r, r
    return "jawOpen=0.6 guardado en el .blend"


@test("Regresion: todos los paneles se dibujan sin error")
def _():
    class L:
        def __getattr__(self, n):
            return self

        def __call__(self, *a, **k):
            return self

        def __setattr__(self, n, v):
            pass

    class Ctx:
        scene = sc
        active_object = None
        object = None
    fails = []
    for c in mod.classes:
        if issubclass(c, bpy.types.Panel):
            try:
                c.draw(type("P", (), {"layout": L()})(), Ctx())
            except Exception as e:
                fails.append("%s: %s" % (c.__name__, e))
    assert not fails, "; ".join(fails)
    return "%d paneles" % sum(issubclass(c, bpy.types.Panel) for c in mod.classes)


@test("Estres: 3 000 cuadros y 25 conexiones abiertas y cerradas")
def _():
    import tracemalloc
    port = server()
    base_threads = threading.active_count()
    tracemalloc.start()
    m0 = tracemalloc.get_traced_memory()[0]
    c0 = mod._state["count"]
    for _c in range(25):
        ws = WS(port)
        ws.text({"t": "names", "names": NAMES})
        for k in range(120):
            ws.send(frame_bin(900 + _c + k / 30, NAMES, {"jawOpen": 0.3 + 0.2 * math.sin(k / 5)}, IDENT))
        pump(mod, 1)
        ws.drain()      # como un navegador: lee las respuestas antes de cerrar
        ws.close()
    time.sleep(0.8)
    pump(mod, 3)
    m1 = tracemalloc.get_traced_memory()[0]
    tracemalloc.stop()
    extra = threading.active_count() - base_threads
    q = len(mod._state["queue"])
    assert extra <= 2, "quedaron %d hilos de conexion vivos" % extra
    assert q <= 64, "cola de %d cuadros" % q
    assert (m1 - m0) < 20e6, "la memoria crecio %.1f MB" % ((m1 - m0) / 1e6)
    got = mod._state["count"] - c0
    assert got >= 0.99 * 3000, "llegaron %d de 3000 cuadros" % got
    return "%d de 3000 cuadros · hilos extra %d · memoria +%.1f MB" % (got, extra, (m1 - m0) / 1e6)


@test("Desactivar al final deja Blender limpio")
def _():
    mod.unregister()
    left = [c.__name__ for c in mod.classes if getattr(bpy.types, c.__name__, None) is not None]
    alive = [t for t in threading.enumerate() if "serve" in (t.name or "") or "process_request" in (t.name or "")]
    assert not left, "clases que quedaron: %s" % left
    assert not hasattr(bpy.types.Scene, "fta")
    assert not mod._servers
    return "sin clases, propiedades ni servidores (%d hilos de conexion terminando)" % len(alive)


# ------------------------------------------------------------------ informe
ok = sum(1 for r in RESULTS if r[0])
ran = sum(1 for r in RESULTS if r[0] is not None)
print("\nFace Tracker by Alex %s — pruebas de estabilidad en Blender %s\n" % (
    ".".join(map(str, mod.bl_info["version"])), bpy.app.version_string))
for passed, name, detail, dt in RESULTS:
    print("%s  %-62s %5.2fs  %s" % ({True: "PASA ", False: "FALLA", None: "OMITE"}[passed], name, dt, detail))
print("\n%d de %d pruebas pasan" % (ok, ran))
sys.exit(0 if ok == ran else 1)
