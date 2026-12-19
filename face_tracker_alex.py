
bl_info = {
    "name": "Face Tracker by Alex",
    "author": "Alex",
    "version": (4, 1, 0),
    "blender": (4, 0, 0),
    "location": "Vista 3D > Barra lateral (N) > Face Tracker",
    "description": "Captura facial y corporal en tiempo real con la camara de tu PC o celular: "
                   "tomas, audio, limpieza y exportacion FBX/BVH",
    "doc_url": "https://github.com/Alex0ln/face-tracker-by-alex#readme",
    "tracker_url": "https://github.com/Alex0ln/face-tracker-by-alex/issues",
    "category": "Animation",
}

import bpy
from bpy_extras.io_utils import ExportHelper, ImportHelper
import ssl
import errno
import json
import tempfile
import math
import base64
import hashlib
import struct
import sys
from array import array
from collections import deque
import os
import shutil
import socket
import subprocess
import re
import threading
import time
import traceback
import unicodedata
import webbrowser
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from mathutils import Matrix, Vector, Quaternion
from bpy.props import (PointerProperty, BoolProperty, FloatProperty, StringProperty, EnumProperty, IntProperty,
                       CollectionProperty)

HTTP_PORT = 8765
HTTPS_PORT = 8766

_B = Matrix(((1, 0, 0), (0, 0, -1), (0, 1, 0)))
_MX = Matrix(((-1, 0, 0), (0, 1, 0), (0, 0, 1)))

_state = {"frame": None, "done_seq": 0, "mode": "FACE", "use_hands": False, "count": 0, "cmds": [],
          "last_ts": None, "dt": 1.0 / 30.0, "queue": deque(maxlen=64), "lock": threading.Lock()}
# Calibracion promediada: se juntan varios cuadros en vez de fiarse de uno solo (que puede venir con temblor).
CALIB_FRAMES = 15
_cal_acc = {"n": 0, "B": {}, "q": None, "t": None, "face": False}
# Estado del solver que debe sobrevivir entre cuadros.
_vis_on = {}
_twist = {}
_stats = {"t": 0.0, "c": 0, "fps": 0.0, "lat": 0.0, "applied": 0, "a0": 0, "afps": 0.0, "ms": 0.0,
          "ws": 0, "http": 0, "busy": 0.0, "last_end": 0.0, "last_apply": 0.0, "measuring": False}
WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
WS_MAX_MSG = 2 * 1024 * 1024        # tope de un mensaje WebSocket (un cuadro real pesa ~1 KB)
_netlog = deque(maxlen=30)          # ultimos problemas de red (para diagnostico)
_conns = set()                      # sockets abiertos: se cierran al detener el servidor
_conns_lock = threading.Lock()


def _net_log(msg):
    _netlog.append("%s %s" % (time.strftime("%H:%M:%S"), msg))
CMDS_OK = ("calibrate", "record", "mode_FACE", "mode_BODY", "mode_BOTH", "hands_0", "hands_1", "tpose")
# Estabilidad: (factor de corte de los filtros, zona muerta de gestos). Menor factor = mas estable.
STAB = {"LOW": (1.6, 0.0), "MED": (1.0, 0.02), "HIGH": (0.55, 0.04), "CINE": (0.3, 0.06)}
# Zona de retencion final: (shape keys, rotacion en radianes, posicion en metros)
GATE = {"LOW": (0.0, 0.0, 0.0), "MED": (0.01, 0.004, 0.001), "HIGH": (0.02, 0.009, 0.002),
        "CINE": (0.035, 0.016, 0.004)}
_gate = {}
_oe = {}
_written = {}
_pend = {}   # rotaciones calculadas en este cuadro, aun sin escribir: (armature, hueso, ruta) -> (pb, valor)
_servers = []
_running = False
_current = {}
class _Calib(dict):
    # Al borrar R0 (calibrar de nuevo) se olvida tambien la calibracion de torso y hombros.
    def __setitem__(self, k, v):
        if k == "R0" and v is None:
            self.clear()
        dict.__setitem__(self, k, v)

    def reset_pose(self):
        # Olvida la calibracion de cabeza y cuerpo pero conserva la de la expresion neutra (B).
        base = self.get("B")
        self["R0"] = None
        self["t0"] = None
        if base is not None:
            dict.__setitem__(self, "B", base)


_calib = _Calib({"R0": None, "t0": None})
_rec = {"on": False, "t0": None, "f0": 1, "n": 0, "samples": [], "last": ""}
_info = {"ip": "", "https": False, "note": "", "phone_url": "", "error": "", "device": ""}
_clients = {}
_hold = {"on": False}


# ---------------------------------------------------------------- pagina web
PAGE = r"""<!doctype html>
<html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="theme-color" content="#E7E8E6" media="(prefers-color-scheme: light)">
<meta name="theme-color" content="#121414" media="(prefers-color-scheme: dark)">
<title>Face Tracker by Alex</title>
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'%3E%3Crect width='64' height='64' rx='18' fill='%2316181A'/%3E%3Cpath d='M18 26v-8h8M46 26v-8h-8M18 38v8h8M46 38v8h-8' stroke='%2335E0BB' stroke-width='4' fill='none' stroke-linecap='round'/%3E%3C/svg%3E">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Geist:wght@300;400;500;600&display=swap" rel="stylesheet">
<style>
:root{--bg:#E7E8E6;--ink:#16181A;--mut:#6C7074;--line:rgba(22,24,26,.12);--view:#0F1112;
  --sig:#35E0BB;--sigi:#0A8F76;--wait:#D99A1E;--bad:#D9483D;--r:16px;color-scheme:light dark}
@media (prefers-color-scheme:dark){:root{--bg:#121414;--ink:#ECEFEE;--mut:#8C9294;--line:rgba(255,255,255,.11);
  --view:#0A0B0B;--sigi:#35E0BB;--wait:#E5AC3A;--bad:#EF6A5F}}
*{box-sizing:border-box}
html,body{margin:0}
body{min-height:100dvh;background:var(--bg);color:var(--ink);
  font:400 15px/1.45 "Geist","Inter",system-ui,-apple-system,"Segoe UI",sans-serif;
  font-variant-numeric:tabular-nums;-webkit-font-smoothing:antialiased;
  padding:max(28px,env(safe-area-inset-top)) clamp(16px,4vw,56px) max(28px,env(safe-area-inset-bottom))}
.app{max-width:1240px;margin:0 auto;display:grid;gap:clamp(24px,4vw,44px)}
header{display:flex;flex-wrap:wrap;align-items:flex-end;justify-content:space-between;gap:24px}
h1{margin:0;font-weight:300;font-size:clamp(2.6rem,7vw,5rem);letter-spacing:-.05em;line-height:.95}
h1 .w{display:inline-block;overflow:hidden;vertical-align:top;padding-bottom:.1em}
h1 .w i{display:inline-block;font-style:normal;animation:rise 1s cubic-bezier(.2,.8,.2,1) both}
h1 .w:nth-child(2) i{animation-delay:.09s}
.by{display:block;margin-top:12px;font-size:.95rem;font-weight:400;letter-spacing:0;color:var(--mut);animation:fade 1s .5s both}
@keyframes rise{from{transform:translateY(105%)}}
@keyframes fade{from{opacity:0}}
@keyframes pulse{50%{opacity:.35}}

.seg{position:relative;display:inline-grid;grid-template-columns:repeat(3,1fr);padding:3px;
  border:1px solid var(--line);border-radius:999px;animation:fade 1s .5s both}
.seg::before{content:"";position:absolute;top:3px;bottom:3px;left:3px;width:calc((100% - 6px)/3);border-radius:999px;
  background:var(--ink);transform:translateX(calc(var(--i,0)*100%));transition:transform .4s cubic-bezier(.3,.9,.3,1)}
.seg button{position:relative;display:inline-flex;align-items:center;justify-content:center;gap:8px;border:0;background:none;padding:9px 20px;border-radius:999px;font:inherit;
  font-size:.9rem;color:var(--mut);cursor:pointer;transition:color .3s}
.seg button[aria-checked="true"]{color:var(--bg)}

.ic{width:17px;height:17px;flex:none;fill:none;stroke:currentColor;stroke-width:1.5;stroke-linecap:round;stroke-linejoin:round}
.stage{display:grid;grid-template-columns:minmax(0,1fr) 320px;gap:clamp(24px,4vw,56px);align-items:start}
.frame{position:relative;width:min(100%,calc(76vh*4/3));aspect-ratio:4/3;border-radius:var(--r);animation:fade 1s .35s both}
.mirror{position:absolute;inset:0;border-radius:inherit;overflow:hidden;isolation:isolate;background:var(--view);color:#fff}
video,canvas{position:absolute;inset:0;width:100%;height:100%;object-fit:cover;transform:scaleX(-1)}
video{opacity:0;transition:opacity .6s}
.on video{opacity:1}
.ghost{position:absolute;inset:0;width:100%;height:100%;color:rgba(255,255,255,.26);transition:opacity .3s}
.ghost{display:none}
.frame[data-mode="FACE"] .ghost.face,.frame[data-mode="BODY"] .ghost.body,.frame[data-mode="BOTH"] .ghost.both{display:block}
.on .ghost{opacity:0}
.c{position:absolute;width:22px;height:22px;border:1.5px solid rgba(255,255,255,.5);z-index:2;
  transition:transform .6s cubic-bezier(.3,.9,.3,1),border-color .4s}
.c.tl{top:14px;left:14px;border-right:0;border-bottom:0;border-top-left-radius:7px}
.c.tr{top:14px;right:14px;border-left:0;border-bottom:0;border-top-right-radius:7px}
.c.bl{bottom:14px;left:14px;border-right:0;border-top:0;border-bottom-left-radius:7px}
.c.br{bottom:14px;right:14px;border-left:0;border-top:0;border-bottom-right-radius:7px}
.frame[data-state="live"] .c{border-color:var(--sig)}
.frame[data-state="live"] .c.tl{transform:translate(8px,8px)}
.frame[data-state="live"] .c.tr{transform:translate(-8px,8px)}
.frame[data-state="live"] .c.bl{transform:translate(8px,-8px)}
.frame[data-state="live"] .c.br{transform:translate(-8px,-8px)}
.hud{position:absolute;left:24px;right:24px;top:24px;z-index:3;display:flex;justify-content:space-between;gap:12px;font-size:.82rem}
.hud>*{display:inline-flex;align-items:center;gap:8px;padding:6px 12px;border-radius:999px;
  background:rgba(15,17,18,.6);backdrop-filter:blur(8px);color:rgba(255,255,255,.88)}
.dot{flex:none;width:7px;height:7px;border-radius:50%;background:#7b8083}
.cam .t-on{display:none}
.on .cam .t-on{display:inline}
.on .cam .t-off{display:none}
.on .cam .dot{background:var(--sig);animation:pulse 2s ease-in-out infinite}
.status[data-s="loading"] .dot,.status[data-s="search"] .dot{background:var(--wait)}
.status[data-s="live"] .dot{background:var(--sig)}
.status[data-s="error"] .dot{background:var(--bad)}
.go{position:absolute;left:50%;top:50%;transform:translate(-50%,-50%);z-index:3;padding:14px 26px;border:0;
  border-radius:999px;background:#fff;color:#111;font:inherit;font-weight:500;cursor:pointer;white-space:nowrap;
  transition:transform .25s cubic-bezier(.3,.9,.3,1)}
.go:hover{transform:translate(-50%,-50%) scale(1.04)}
.go:active{transform:translate(-50%,-50%) scale(.97)}
.on .go,.busy .go{display:none}
.stopb{display:none;position:absolute;right:24px;bottom:24px;z-index:3;align-items:center;padding:8px 16px;border:0;
  border-radius:999px;background:rgba(15,17,18,.6);backdrop-filter:blur(8px);color:#fff;font:inherit;font-size:.85rem;cursor:pointer}
.on .stopb{display:inline-flex}
.stopb:hover{background:var(--bad)}
.hint{position:absolute;left:24px;bottom:24px;right:120px;z-index:3;margin:0;font-size:.85rem;line-height:1.5;color:rgba(255,255,255,.72)}
.notice{position:absolute;inset:0;z-index:4;display:grid;place-content:center;justify-items:center;gap:8px;padding:32px;
  text-align:center;background:rgba(15,17,18,.86)}
.notice[hidden]{display:none}
.notice b{font-weight:500;font-size:1.15rem}
.notice button{margin-top:10px;padding:10px 20px;border:0;border-radius:999px;background:#fff;color:#111;font:inherit;cursor:pointer}
.notice p{margin:0;max-width:36ch;color:rgba(255,255,255,.72)}

.panel{display:grid;animation:fade 1s .5s both}
.sec{padding:22px 0;border-top:1px solid var(--line)}
.sec:first-child{padding-top:0;border-top:0}
.sec[hidden]{display:none}
.sec h2{margin:0 0 14px;font-size:.95rem;font-weight:500}
.actions{display:grid;grid-template-columns:repeat(3,1fr);gap:8px}
.actions button{padding:11px 6px;border-radius:11px;border:1px solid var(--line);background:none;color:var(--ink);
  font:inherit;font-size:.9rem;cursor:pointer;transition:border-color .2s,background .2s,color .2s,transform .15s}
.actions button:hover:not(:disabled){border-color:var(--ink)}
.actions button:active:not(:disabled){transform:scale(.96)}
.actions button:disabled{opacity:.35;cursor:not-allowed}
.actions #rec[data-on="1"]{background:var(--bad);border-color:var(--bad);color:#fff;animation:pulse 1.6s ease-in-out infinite}
.actions #tp[data-on="1"]{background:var(--ink);border-color:var(--ink);color:var(--bg)}
.mgrid{display:grid;grid-template-columns:1fr 1fr;gap:16px 24px}
.m span,.ori span{display:block;font-size:.85rem;color:var(--mut);margin-bottom:8px}
.bar{height:2px;border-radius:2px;background:var(--line);overflow:hidden}
.bar b{display:block;height:100%;background:var(--sigi);transform-origin:left;transform:scaleX(0);transition:transform .08s linear}
.ori{display:grid;grid-template-columns:1fr auto;align-items:baseline;gap:0 12px;margin-bottom:16px}
.ori:last-child{margin-bottom:0}
.ori span{margin:0}
.ori b{font-weight:500}
.zero{grid-column:1/-1;position:relative;height:2px;margin-top:12px;background:var(--line)}
.zero::before{content:"";position:absolute;left:50%;top:-3px;width:1px;height:8px;background:var(--mut);opacity:.5}
.zero i{position:absolute;top:-2.5px;width:7px;height:7px;margin-left:-3.5px;border-radius:50%;background:var(--sigi);
  left:calc(50% + var(--v,0)*50%);transition:left .1s linear}
.diag{display:grid;gap:6px}
.nums{display:grid;grid-template-columns:repeat(3,1fr);gap:12px;margin-bottom:8px}
.nums b{display:block;font-size:1.7rem;font-weight:300;letter-spacing:-.03em;line-height:1.1}
.nums span{font-size:.8rem;color:var(--mut)}
.diag-title{font-weight:500}
.diag-title::before{content:"";display:inline-block;width:7px;height:7px;margin-right:9px;border-radius:50%;background:var(--mut);vertical-align:middle;position:relative;top:-1px}
.diag[data-level="ok"] .diag-title::before{background:var(--sigi)}
.diag[data-level="slow"] .diag-title::before{background:var(--wait)}
.diag[data-level="error"] .diag-title::before{background:var(--bad)}
.diag-tip{color:var(--mut);font-size:.88rem;line-height:1.5}
.diag-tip:empty,.diag-ms:empty{display:none}
.diag-ms{color:var(--mut);font-size:.78rem;opacity:.8}
.sws{display:grid;gap:12px}
.sw{display:flex;align-items:center;justify-content:space-between;gap:12px;width:100%;border:0;background:none;padding:0;
  font:inherit;color:var(--ink);cursor:pointer;text-align:left}
.sw i{position:relative;flex:none;width:36px;height:20px;border-radius:99px;background:var(--line);transition:background .25s}
.sw i::after{content:"";position:absolute;top:2px;left:2px;width:16px;height:16px;border-radius:50%;background:var(--bg);
  box-shadow:0 1px 3px rgba(0,0,0,.3);transition:transform .3s cubic-bezier(.3,.9,.3,1)}
.sw[aria-checked="true"] i{background:var(--sigi)}
.sw[aria-checked="true"] i::after{transform:translateX(16px)}
.cdown,.wiz{position:absolute;inset:0;z-index:6;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:10px;border-radius:var(--r);background:rgba(8,10,14,.55);color:#fff;text-align:center;pointer-events:none}
.cdown[hidden],.wiz[hidden],.recbadge[hidden]{display:none}
.cdown b{font-size:clamp(5rem,18vw,9rem);line-height:1;font-weight:700;letter-spacing:-.04em;animation:pop 1s infinite}
.cdown span{font-size:1rem;opacity:.8}
@keyframes pop{0%{transform:scale(1.25);opacity:.4}25%{transform:scale(1);opacity:1}100%{opacity:.85}}
.wiz{pointer-events:auto;padding:24px}
.wiz b{font-size:clamp(1.4rem,4vw,2.1rem);max-width:22ch}
.wiz-step{font-size:.85rem;opacity:.75}
.wiz-bar{width:min(320px,70%);height:6px;border-radius:3px;background:rgba(255,255,255,.18);overflow:hidden}
.wiz-bar i{display:block;height:100%;width:100%;background:var(--sig);transform-origin:left;transform:scaleX(0)}
.wiz button{margin-top:6px;padding:8px 16px;border-radius:10px;border:1px solid rgba(255,255,255,.35);background:none;color:#fff;font:inherit;cursor:pointer}
.recbadge{position:absolute;top:14px;left:50%;transform:translateX(-50%);z-index:5;display:flex;align-items:center;gap:8px;padding:6px 12px;border-radius:99px;background:rgba(220,40,60,.9);color:#fff;font-size:.8rem;font-weight:600;letter-spacing:.06em}
.recbadge i{width:8px;height:8px;border-radius:50%;background:#fff;animation:blink 1s infinite}
@keyframes blink{50%{opacity:.25}}
.wide{width:100%;margin-top:8px;padding:11px 6px;border-radius:11px;border:1px solid var(--line);background:none;color:var(--ink);font:inherit;cursor:pointer}
.wide:disabled{opacity:.45;cursor:default}
.keys{margin:10px 0 0;font-size:.76rem;color:var(--mut);line-height:1.9}
kbd{display:inline-block;min-width:1.5em;padding:0 5px;margin:0 1px;border-radius:5px;border:1px solid var(--line);font:inherit;font-size:.72rem;text-align:center}
.dev{margin:16px 0 0;font-size:.82rem;line-height:1.5;color:var(--mut)}
.link{border:0;background:none;padding:0;font:inherit;color:var(--sigi);cursor:pointer;text-decoration:underline}
.toast{position:fixed;left:50%;bottom:max(24px,env(safe-area-inset-bottom));z-index:9;transform:translate(-50%,16px);opacity:0;
  pointer-events:none;padding:10px 18px;border-radius:999px;background:var(--ink);color:var(--bg);font-size:.88rem;
  transition:opacity .3s,transform .4s cubic-bezier(.3,.9,.3,1)}
.toast.show{opacity:1;transform:translate(-50%,0)}
button:focus-visible{outline:2px solid var(--sigi);outline-offset:3px}
@media (max-width:900px){
  .stage{grid-template-columns:1fr}
  .frame{width:100%}
  header{align-items:flex-start}
  .seg button{padding:9px 14px}
  .hint{right:24px;bottom:64px}
}
@media (prefers-reduced-motion:reduce){*{animation:none !important;transition:none !important}}
</style></head>
<body>
<div class="app">
  <header>
    <h1><span class="w"><i>Face</i></span> <span class="w"><i>Tracker</i></span><span class="by">by Alex</span></h1>
    <div class="seg" id="seg" role="radiogroup" aria-label="Qué seguir">
      <button role="radio" aria-checked="true" data-m="FACE"><svg class="ic" viewBox="0 0 20 20" aria-hidden="true"><path d="M10 2.5c-3.3 0-5 2.4-5 5.6 0 3.6 1.8 7.4 5 8.4 3.2-1 5-4.8 5-8.4 0-3.2-1.7-5.6-5-5.6z"/><path d="M7.6 8.2h.01M12.4 8.2h.01M8 12.2q2 1.4 4 0"/></svg>Rostro</button>
      <button role="radio" aria-checked="false" data-m="BODY"><svg class="ic" viewBox="0 0 20 20" aria-hidden="true"><circle cx="10" cy="3.8" r="1.8"/><path d="M5 8.2h10M10 6v6M5 8.2l-1.6 5.2M15 8.2l1.6 5.2M10 12l-2.4 5.5M10 12l2.4 5.5"/></svg>Cuerpo</button>
      <button role="radio" aria-checked="false" data-m="BOTH"><svg class="ic" viewBox="0 0 20 20" aria-hidden="true"><circle cx="10" cy="4.6" r="3"/><path d="M9 4.4h.01M11 4.4h.01M10 7.6v4.4M5 9.6h10M5 9.6l-1.4 4M15 9.6l1.4 4M10 12l-2.4 5.5M10 12l2.4 5.5"/></svg>Los dos</button>
    </div>
  </header>

  <div class="stage">
    <div class="frame" id="frame" data-state="idle" data-mode="FACE">
      <div class="mirror" id="mirror">
        <video id="v" autoplay playsinline muted></video>
        <canvas id="cv"></canvas>
        <svg class="ghost face" viewBox="0 0 100 125" fill="none" stroke="currentColor" stroke-width="1" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M50 14c-16 0-26 12-26 31 0 20 9 41 26 47 17-6 26-27 26-47 0-19-10-31-26-31z"/><path d="M24 50q-5 2-4 9 1 5 4 6M76 50q5 2 4 9-1 5-4 6"/><path d="M35 43q6-4 12 0M53 43q6-4 12 0"/><circle cx="41" cy="49" r="1.7"/><circle cx="59" cy="49" r="1.7"/><path d="M50 52v13q-3 3 0 3M42 78q8 6 16 0"/><path d="M50 4v6M50 98v6M10 49h6M84 49h6" opacity=".5"/></svg>
        <svg class="ghost body" viewBox="0 0 100 150" fill="none" stroke="currentColor" stroke-width="1" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="40" y="5" width="20" height="23" rx="9"/><path d="M45 28v6M55 28v6"/><path d="M22 44q28-12 56 0"/><path d="M30 40l-1 42h42l-1-42"/><path d="M29 82v13q21 8 42 0V82"/><circle cx="25" cy="44" r="4.5"/><circle cx="75" cy="44" r="4.5"/><path d="M21 46l-8 30M30 47l-6 29M79 46l8 30M70 47l6 29"/><circle cx="18" cy="78" r="4"/><circle cx="82" cy="78" r="4"/><path d="M14 82l-5 24M22 82l-3 24M86 82l5 24M78 82l3 24"/><circle cx="9" cy="109" r="3.5"/><circle cx="91" cy="109" r="3.5"/><path d="M33 98l-3 46M48 100l-2 44M67 98l3 46M52 100l2 44"/><circle cx="39" cy="122" r="5.5"/><circle cx="61" cy="122" r="5.5"/><path d="M45 15h3M52 15h3M46 22q4 2 8 0"/></svg>
        <svg class="ghost both" viewBox="0 0 100 150" fill="none" stroke="currentColor" stroke-width="1" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="40" y="5" width="20" height="23" rx="9"/><path d="M45 28v6M55 28v6"/><path d="M22 44q28-12 56 0"/><path d="M30 40l-1 42h42l-1-42"/><path d="M29 82v13q21 8 42 0V82"/><circle cx="25" cy="44" r="4.5"/><circle cx="75" cy="44" r="4.5"/><path d="M21 46l-8 30M30 47l-6 29M79 46l8 30M70 47l6 29"/><circle cx="18" cy="78" r="4"/><circle cx="82" cy="78" r="4"/><path d="M14 82l-5 24M22 82l-3 24M86 82l5 24M78 82l3 24"/><circle cx="9" cy="109" r="3.5"/><circle cx="91" cy="109" r="3.5"/><path d="M33 98l-3 46M48 100l-2 44M67 98l3 46M52 100l2 44"/><circle cx="39" cy="122" r="5.5"/><circle cx="61" cy="122" r="5.5"/><circle cx="50" cy="16.5" r="16" stroke-dasharray="2 3"/><path d="M44 14h.01M56 14h.01M50 18h.01M45 22h.01M55 22h.01M50 23.5h.01" stroke-width="2.2"/></svg>
        <i class="c tl"></i><i class="c tr"></i><i class="c bl"></i><i class="c br"></i>
        <div class="hud">
          <div class="cam"><i class="dot"></i><span class="t-off">Cámara apagada</span><span class="t-on">Cámara activa</span></div>
          <div class="status" id="stat" data-s="idle" role="status"><i class="dot"></i><span id="st">Listo para empezar</span></div>
        </div>
        <button class="go" id="go">Encender cámara</button>
        <button class="stopb" id="stop">Detener</button>
        <p class="hint" id="hint"></p>
        <div class="notice" id="notice" hidden><b id="nt">No se pudo iniciar</b><p id="nm"></p><button id="nok">Intentar de nuevo</button></div>
      </div>
      <div class="cdown" id="cdown" hidden><b id="cdn">3</b><span>Prepárate</span></div>
      <div class="wiz" id="wiz" hidden><span class="wiz-step" id="wizs">Paso 1 de 7</span><b id="wizt">Cara neutra</b><div class="wiz-bar"><i id="wizb"></i></div><button id="wizx">Cancelar</button></div>
      <div class="recbadge" id="recbadge" hidden><i></i>REC <span id="rect">0.0 s</span></div>
    </div>

    <aside class="panel">
      <section class="sec">
        <h2>Acciones</h2>
        <div class="actions">
          <button id="cal" disabled>Calibrar</button>
          <button id="rec" disabled data-on="0">Grabar</button>
          <button id="tp" disabled data-on="0">Pose T</button>
        </div>
        <button class="wide" id="exp" disabled>Calibrar expresiones (rango de tu cara)</button>
        <p class="keys">Atajos: <kbd>Espacio</kbd> grabar · <kbd>C</kbd> calibrar · <kbd>P</kbd> pausa · <kbd>1</kbd><kbd>2</kbd><kbd>3</kbd> modo · <kbd>H</kbd> dedos</p>
      </section>
      <section class="sec" id="meters" aria-label="Gestos que detecta la cámara">
        <h2>Gestos</h2>
        <div class="mgrid">
          <div class="m"><span>Boca</span><div class="bar"><b id="m-jaw"></b></div></div>
          <div class="m"><span>Sonrisa</span><div class="bar"><b id="m-smile"></b></div></div>
          <div class="m"><span>Cejas</span><div class="bar"><b id="m-brow"></b></div></div>
          <div class="m"><span>Parpadeo</span><div class="bar"><b id="m-blink"></b></div></div>
        </div>
      </section>
      <section class="sec" id="ori">
        <h2>Orientación de la cabeza</h2>
        <div class="ori"><span>Giro</span><b id="o-yaw">–</b><div class="zero" id="ob-yaw"><i></i></div></div>
        <div class="ori"><span>Inclinación</span><b id="o-pitch">–</b><div class="zero" id="ob-pitch"><i></i></div></div>
        <div class="ori"><span>Ladeo</span><b id="o-roll">–</b><div class="zero" id="ob-roll"><i></i></div></div>
      </section>
      <section class="sec">
        <h2>Rendimiento</h2>
        <div class="diag" id="diag" data-level="idle" aria-live="polite">
          <div class="nums" id="diag-nums">
            <div><b id="d-cam">–</b><span>fps cámara</span></div>
            <div><b id="d-ia">–</b><span>fps detección</span></div>
            <div><b id="d-bl">–</b><span>fps Blender</span></div>
          </div>
          <div class="diag-title" id="diag-title">Enciende la cámara y aquí verás cuántos fps tienes y por qué.</div>
          <div class="diag-tip" id="diag-tip"></div>
          <div class="diag-ms" id="diag-ms"></div>
        </div>
      </section>
      <section class="sec">
        <h2>Ajustes</h2>
        <div class="sws">
          <button class="sw" id="hands" role="switch" aria-checked="false">Detectar dedos<i></i></button>
          <button class="sw" id="mesh" role="switch" aria-checked="true">Ver malla del rostro<i></i></button>
          <button class="sw" id="stab" role="switch" aria-checked="true">Estabilizar movimiento<i></i></button>
          <button class="sw" id="prec" role="switch" aria-checked="false">Cuerpo en precisión máxima<i></i></button>
          <button class="sw" id="voice" role="switch" aria-checked="false">Grabar mi voz con la toma<i></i></button>
          <button class="sw" id="hires" role="switch" aria-checked="false">Cámara en alta resolución (720p)<i></i></button>
          <button class="sw" id="f60" role="switch" aria-checked="false">Cámara a 60 fps (si tu cámara puede)<i></i></button>
        </div>
        <p class="dev"><span id="dev">Detectando tu equipo…</span> <button class="link" id="redetect">Detectar de nuevo</button></p>
      </section>
    </aside>
  </div>
</div>
<div class="toast" id="toast" role="status"></div>

<script type="module">
const $ = (id) => document.getElementById(id);
const frame = $("frame"), mirror = $("mirror"), v = $("v"), cv = $("cv");
const st = $("st"), stat = $("stat"), hint = $("hint"), metersBox = $("meters");
const go = $("go"), cal = $("cal"), rec = $("rec"), tp = $("tp");
const meters = { jaw: $("m-jaw"), smile: $("m-smile"), brow: $("m-brow"), blink: $("m-blink") };
const HINTS = {
  FACE: "Sigue tu cara y tu cabeza. Mira al frente y pulsa Calibrar.",
  BODY: "Sigue brazos, torso y piernas. Aléjate hasta verte de cuerpo entero: puedes caminar por la habitación.",
  BOTH: "Sigue cuerpo y cara a la vez. Pesa más: si va lento, usa solo uno."
};
const BASE = "https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.14";
const FACE_MODEL = "https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task";
// "full" por defecto: mucho mas preciso que "lite" en codos, munecas y rodillas. "heavy" con alta precision.
const POSE_MODEL = "https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_full/float16/1/pose_landmarker_full.task";

const ctx = cv.getContext("2d");
let mode = "FACE", started = false, loadingModels = false;
let handsOn = false, hand = null, meshOn = true, lite = false, usedCpu = false;
const perf = {};
const ema = (k, ms) => { perf[k] = perf[k] ? perf[k] * 0.8 + ms * 0.2 : ms; };
const T = (fn) => { const a = performance.now(); fn(); return performance.now() - a; };

function diagnose(cam, ia, bl) {
  const total = perf.total || 0;
  const heavy = mode === "BOTH" || handsOn;
  if (fails > 2) return ["error", "Blender no responde.", "Revisa que el servidor siga activo en Blender (panel Face Tracker)."];
  if (usedCpu) return ["slow", "Tu navegador usa el procesador (CPU) en vez de la tarjeta gráfica.",
    "Es la causa más común de fps bajos. Usa Chrome o Edge actualizado y activa la aceleración por hardware en sus ajustes."];
  const cap = total > 0 ? 1000 / total : 99;
  if (cap < 26) {
    const parts = [
      ["la detección de cuerpo", (perf.cuerpo || 0) / (heavy ? 2 : 1), "Prueba el modo Rostro o apaga Detectar dedos."],
      ["la detección de cara", perf.cara || 0, "Cierra otras pestañas o programas que usen la tarjeta gráfica."],
      ["la detección de dedos", (perf.manos || 0) / 2, "Apaga Detectar dedos si no los necesitas."],
      ["dibujar la malla y el esqueleto", perf.dibujo || 0, "Apaga Ver malla."]
    ].sort((a, b) => b[1] - a[1]);
    const t = parts[0];
    return ["slow", "Tu equipo procesa cada cuadro en " + Math.round(total) + " ms (máximo " + Math.round(cap) + " fps).",
      "Lo que más pesa es " + t[0] + " (" + Math.round(t[1]) + " ms). " + t[2]];
  }
  if (cam && cam < 24) return ["slow", "La cámara solo entrega " + cam + " fps.",
    "Casi siempre es por poca luz: enciende más luz o acércate a una ventana."];
  if (ia > 0 && bl < ia * 0.7) return ["slow", "La conexión con Blender va lenta: salen " + bl + " de " + ia + " cuadros.",
    wsOk ? "Acerca el celular al router (mejor wifi de 5 GHz), o usa la webcam de la PC."
         : "Tu navegador no pudo usar la conexión rápida (WebSocket) y va por HTTP. Prueba con Chrome o Edge."];
  if (bstat && bl > 0 && bstat.bfps < bl * 0.7) return ["slow", "Blender aplica " + Math.round(bstat.bfps) + " de " + bl + " cuadros (ocupado " + Math.round(bstat.busy || bstat.ms) + " ms por cuadro).",
    "Tu escena es pesada para Blender: oculta en el viewport la subdivisión, las físicas o las mallas que no necesites mientras capturas."];
  if (ia < 24) return ["slow", "El seguimiento va a " + ia + " fps.", "Prueba con menos modos activos."];
  return ["ok", "Todo va bien.", ""];
}
function renderDiag(cam, ia, bl) {
  const r = diagnose(cam, ia, bl);
  $("diag").dataset.level = r[0];
  $("d-cam").textContent = cam || "–"; $("d-ia").textContent = ia;
  $("d-bl").textContent = bstat ? Math.round(Math.min(bl || 0, bstat.bfps)) : bl;
  $("diag-title").textContent = r[1];
  $("diag-tip").textContent = r[2];
  $("diag-ms").textContent = (wsOk ? "WebSocket" : "HTTP") + " · " + (v.videoWidth || 0) + "×" + (v.videoHeight || 0) +
    (dropped ? " · " + dropped + " descartados" : "") + " · " +
    Object.keys(perf).map((k) => k + " " + Math.round(perf[k]) + " ms").join(", ");
}
const r4 = (x) => Math.round(x * 10000) / 10000;
const HAND_MODEL = "https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task";
let tasks = null, fileset = null, face = null, pose = null;
let busy = false, retryAt = 0, sent = 0, det = 0, camFrames = 0, fails = 0, seenFace = false, seenPose = false;

function setState(s, msg) {
  frame.dataset.state = s; stat.dataset.s = s; st.textContent = msg;
  $("notice").hidden = !(s === "error" && !started);
  $("nm").textContent = msg;
}
function setMeter(k, val) { meters[k].style.transform = "scaleX(" + Math.max(0, Math.min(1, val)) + ")"; }
function setRec(on, n) {
  rec.dataset.on = on ? "1" : "0"; rec.textContent = on ? "Parar (" + n + ")" : "Grabar";
  if (on !== recPrev) { recPrev = on; toast(on ? "Grabando" : "Grabación terminada"); }
}
const ACC = "#35E0BB";
// Filtro One Euro: quita el temblor cuando estas quieto y casi no agrega retraso cuando te mueves rapido.
// minC puede ser un numero o una lista (un corte distinto por canal).
let stabK = 0.55;  // lo ajusta Blender (Estabilidad): menor = mas estable
class OneEuro {
  constructor(minC, beta, dC) { this.minC = minC; this.beta = beta; this.dC = dC || 1; this.x = null; this.dx = null; this.t = 0; }
  static a(c, dt) { const r = 2 * Math.PI * c * dt; return r / (r + 1); }
  f(v, t) {
    if (!this.x || this.x.length !== v.length) { this.x = v.slice(); this.dx = v.map(() => 0); this.t = t; return v.slice(); }
    const dt = Math.min(0.25, Math.max(1e-3, t - this.t)); this.t = t;
    const ad = OneEuro.a(this.dC, dt), arr = Array.isArray(this.minC), arrB = Array.isArray(this.beta);
    for (let i = 0; i < v.length; i++) {
      this.dx[i] += ad * ((v[i] - this.x[i]) / dt - this.dx[i]);
      const mc = arr ? this.minC[i] : this.minC, b = arrB ? this.beta[i] : this.beta;
      this.x[i] += OneEuro.a(mc * stabK + b * Math.abs(this.dx[i]), dt) * (v[i] - this.x[i]);
    }
    return this.x.slice();
  }
  reset() { this.x = null; }
}
// Cada grupo de gestos tiene su propia respuesta: los parpados tienen que ser instantaneos,
// la boca rapida y las cejas/mejillas mas estables (son las que mas tiemblan).
// [corte minimo (Hz), beta]. Beta baja = el ruido no "abre" el filtro (era la causa del temblor);
// los movimientos reales siguen siendo rapidos porque su velocidad es muchisimo mayor que la del ruido.
function blendProfile(name) {
  if (/^eyeBlink/.test(name)) return [5.0, 8];
  if (/^eye(Look|Wide|Squint)/.test(name)) return [2.5, 2];
  if (/^(jaw|mouthClose|mouthFunnel|mouthPucker)/.test(name)) return [3.5, 2.5];
  if (/^mouth/.test(name)) return [2.5, 2];
  if (/^brow/.test(name)) return [1.6, 1.5];
  return [1.5, 1.5];
}
let fBlend = null;
function blendFilter(cats) {
  if (!fBlend || fBlend.n !== cats.length) {
    const pr = cats.map((c) => blendProfile(c.categoryName));
    fBlend = new OneEuro(pr.map((p) => p[0]), pr.map((p) => p[1]));
    fBlend.n = cats.length;
  }
  return fBlend;
}
// Rotacion de la cabeza: se filtra como cuaternion (no los 16 numeros de la matriz por separado),
// asi no se deforma ni "tiembla" en diagonal; la posicion se filtra aparte con mas suavizado.
function mat2quat(m) {
  // m: 4x4 en orden de columnas (MediaPipe). Se normalizan las columnas para quitar la escala.
  const c = [0, 1, 2].map((j) => { const x = m[j * 4], y = m[j * 4 + 1], z = m[j * 4 + 2], n = Math.hypot(x, y, z) || 1; return [x / n, y / n, z / n]; });
  const r00 = c[0][0], r10 = c[0][1], r20 = c[0][2], r01 = c[1][0], r11 = c[1][1], r21 = c[1][2], r02 = c[2][0], r12 = c[2][1], r22 = c[2][2];
  const tr = r00 + r11 + r22; let w, x, y, z;
  if (tr > 0) { const s = Math.sqrt(tr + 1) * 2; w = .25 * s; x = (r21 - r12) / s; y = (r02 - r20) / s; z = (r10 - r01) / s; }
  else if (r00 > r11 && r00 > r22) { const s = Math.sqrt(1 + r00 - r11 - r22) * 2; w = (r21 - r12) / s; x = .25 * s; y = (r01 + r10) / s; z = (r02 + r20) / s; }
  else if (r11 > r22) { const s = Math.sqrt(1 + r11 - r00 - r22) * 2; w = (r02 - r20) / s; x = (r01 + r10) / s; y = .25 * s; z = (r12 + r21) / s; }
  else { const s = Math.sqrt(1 + r22 - r00 - r11) * 2; w = (r10 - r01) / s; x = (r02 + r20) / s; y = (r12 + r21) / s; z = .25 * s; }
  return [w, x, y, z];
}
function quat2mat(q, t) {
  const [w, x, y, z] = q;
  // columnas
  return [1 - 2 * (y * y + z * z), 2 * (x * y + w * z), 2 * (x * z - w * y), 0,
          2 * (x * y - w * z), 1 - 2 * (x * x + z * z), 2 * (y * z + w * x), 0,
          2 * (x * z + w * y), 2 * (y * z - w * x), 1 - 2 * (x * x + y * y), 0,
          t[0], t[1], t[2], 1];
}
let lastQ = null;
function filterHead(md, t) {
  let q = mat2quat(md);
  if (lastQ && q[0] * lastQ[0] + q[1] * lastQ[1] + q[2] * lastQ[2] + q[3] * lastQ[3] < 0) q = q.map((a) => -a);
  const tr = [md[12], md[13], md[14]];
  let qf = q, tf = tr;
  if (smooth) { qf = fQuat.f(q, t); tf = fPos.f(tr, t); }
  const n = Math.hypot(qf[0], qf[1], qf[2], qf[3]) || 1;
  qf = qf.map((a) => a / n);
  lastQ = qf;
  return quat2mat(qf, tf);
}
let smooth = true, precise = false, poseBase = "full";
// Pose: la profundidad (z) de MediaPipe tiembla ~3 veces mas que x/y, asi que se filtra mas fuerte.
const POSE_MC = []; for (let i = 0; i < 33; i++) POSE_MC.push(1.4, 1.4, 0.55);
const fQuat = new OneEuro(2.2, 3.5), fPos = new OneEuro(0.8, 0.04), fPose = new OneEuro(POSE_MC, 2), fPn = new OneEuro(1.2, 0.03);
let prevP0 = null;
function setStab(k) { if (typeof k === "number" && k > 0 && Math.abs(k - stabK) > 1e-3) { stabK = k; } }
const fHand = { L: new OneEuro(1.8, 2.5), R: new OneEuro(1.8, 2.5) };
const fImg = new OneEuro(1.4, 2);
function resetFilters() { [fQuat, fPos, fPose, fPn, fImg, fHand.L, fHand.R].forEach((f) => f.reset()); if (fBlend) fBlend.reset(); lastQ = null; prevP0 = null; }
$("stab").onclick = () => {
  smooth = !smooth;
  $("stab").setAttribute("aria-checked", smooth ? "true" : "false");
  savePref("stab", smooth);
  resetFilters();
  toast(smooth ? "Movimiento estabilizado" : "Movimiento sin filtrar");
};
$("f60").onclick = () => {
  fps60 = !fps60;
  $("f60").setAttribute("aria-checked", fps60 ? "true" : "false");
  applyCam(); savePref("f60", fps60);
  toast(fps60 ? "Pidiendo 60 fps a la cámara" : "Cámara a 30 fps");
};
$("hires").onclick = () => {
  hiRes = !hiRes;
  $("hires").setAttribute("aria-checked", hiRes ? "true" : "false");
  applyCam(); savePref("hires", hiRes);
  toast(hiRes ? "Cámara a 720p: más detalle, pide más al equipo" : "Cámara a 640×480 (más rápido)");
};
$("prec").onclick = () => {
  precise = !precise;
  $("prec").setAttribute("aria-checked", precise ? "true" : "false");
  try { if (pose) pose.close(); } catch (e) {}
  pose = null; fPose.reset();
  toast(precise ? "Cuerpo en precisión máxima (modelo heavy): usa más recursos" : "Cuerpo en precisión estándar");
  savePref("prec", precise);
  if (started) ensureModels();
};
let stream = null, timer = null, raf = 0, active = false, runId = 0, toastT = 0, recPrev = false;
let ticker = null, stepFn = null, fps60 = false, hiRes = false, schedId = 0;
try {
  // Reloj de respaldo en un Worker: un solo disparo por vez (nunca se acumulan avisos).
  ticker = new Worker(URL.createObjectURL(new Blob(
    ["onmessage=(e)=>{setTimeout(()=>postMessage(e.data[0]),e.data[1]);};"], { type: "text/javascript" })));
  ticker.onmessage = (e) => { if (e.data === schedId && active && stepFn) stepFn(); };
} catch (e) { ticker = null; }
// Ritmo del seguimiento:
//  - pagina visible: un paso por cada cuadro NUEVO de la camara (requestVideoFrameCallback), sin trabajo de mas;
//  - pagina oculta (detras de Blender o minimizada): el Worker sigue marcando el ritmo, porque Chrome
//    congela la animacion de las pestanas ocultas.
function schedule() {
  if (!active || !stepFn) return;
  const id = ++schedId;
  const run = () => { if (id === schedId && active) stepFn(); };
  if (document.hidden && ticker) { ticker.postMessage([id, 8]); return; }
  if (v.requestVideoFrameCallback) v.requestVideoFrameCallback(run);
  else raf = requestAnimationFrame(run);
  // Red de seguridad: si el navegador deja de avisar (video fuera de pantalla al hacer scroll en el
  // celular, ahorro de energia...), el Worker relanza el paso a los 150 ms.
  if (ticker) ticker.postMessage([id, 150]);
}
document.addEventListener("visibilitychange", () => schedule());
function camConstraints() {
  return { facingMode: "user", width: { ideal: hiRes ? 1280 : 640 }, height: { ideal: hiRes ? 720 : 480 },
           frameRate: { ideal: fps60 ? 60 : 30 } };
}
function applyCam() {
  // Solo cuando TU cambias un ajuste (nunca automaticamente: reconfigurar la camara en marcha puede trabarla).
  const tr = stream && stream.getVideoTracks()[0];
  if (tr) tr.applyConstraints(camConstraints()).catch(() => toast("Tu cámara no admite ese modo"));
}
// ---------------- dispositivo: perfil automatico segun tu equipo
function detectDevice() {
  const ua = navigator.userAgent || "", mtp = navigator.maxTouchPoints || 0;
  const ios = /iPhone|iPad|iPod/.test(ua) || (mtp > 1 && /Macintosh/.test(ua));
  const android = /Android/.test(ua);
  const mobile = ios || android || !!(navigator.userAgentData && navigator.userAgentData.mobile) || /Mobile/.test(ua);
  let gpu = "";
  try {
    const c = document.createElement("canvas"), gl = c.getContext("webgl2") || c.getContext("webgl");
    if (gl) {
      const ext = gl.getExtension("WEBGL_debug_renderer_info");
      gpu = String(ext ? gl.getParameter(ext.UNMASKED_RENDERER_WEBGL) : gl.getParameter(gl.RENDERER));
      const lose = gl.getExtension("WEBGL_lose_context"); if (lose) lose.loseContext();
    }
  } catch (e) {}
  const cores = navigator.hardwareConcurrency || 4, mem = navigator.deviceMemory || 4, g = gpu.toLowerCase();
  let score = 0;
  if (/swiftshader|llvmpipe|software|basic render|microsoft basic/.test(g)) score -= 4;   // sin aceleracion grafica
  else if (/nvidia|geforce|rtx|gtx|quadro|radeon rx|radeon pro|apple m\d|apple gpu/.test(g)) score += 2;
  else if (/iris xe|arc|radeon|adreno \(tm\) (7|6[4-9])|mali-g(7[1-9]|[6-9]1\d)|immortalis|xclipse/.test(g)) score += 1;
  if (cores >= 8) score += 1; else if (cores <= 4) score -= 1;
  if (mem <= 2) score -= 1;
  if (android) score -= 1;   // los Android de gama media se calientan y bajan de velocidad
  const tier = score >= 3 ? "high" : score >= 1 ? "mid" : "low";
  const kind = ios ? "iPhone/iPad" : android ? "Android" : "PC";
  let short = gpu;
  const mm = /^ANGLE \((.*)\)$/.exec(gpu);
  if (mm) { const parts = mm[1].split(", "); short = parts[1] || parts[0]; }
  short = short.replace(/\s*\(0x[0-9a-f]+\)/i, "").replace(/\s*(Direct3D|vs_|ps_|OpenGL|Vulkan).*$/i, "").trim().slice(0, 40);
  if (score <= -3) short = "sin aceleración gráfica (actívala en el navegador)";
  return { mobile, ios, android, cores, mem, gpu, tier, kind, label: kind + (short ? " · " + short : "") };
}
const DEV = detectDevice();
const TIER_ES = { low: "básico", mid: "medio", high: "alto" };
// Lo que cada perfil decide ANTES de encender la camara (despues nunca se reconfigura sola).
const PROFILES = {
  low:  { hires: false, f60: false, pose: "lite", mesh: false, stab: true },
  mid:  { hires: false, f60: false, pose: "full", mesh: true,  stab: true },
  high: { hires: !DEV.mobile, f60: false, pose: "full", mesh: true, stab: true },
};
let prefs = {};
try { prefs = JSON.parse(localStorage.getItem("fta_prefs") || "{}") || {}; } catch (e) { prefs = {}; }
function savePref(k, val) { prefs[k] = val; try { localStorage.setItem("fta_prefs", JSON.stringify(prefs)); } catch (e) {} }
function setSw(id, on) { const e = $(id); if (e) e.setAttribute("aria-checked", on ? "true" : "false"); }
function applyProfile() {
  const pr = PROFILES[DEV.tier];
  hiRes = prefs.hires ?? pr.hires; fps60 = prefs.f60 ?? pr.f60; meshOn = prefs.mesh ?? pr.mesh;
  smooth = prefs.stab ?? pr.stab; precise = prefs.prec ?? false; poseBase = pr.pose;
  voiceOn = !!prefs.voice; setSw("voice", voiceOn);
  setSw("hires", hiRes); setSw("f60", fps60); setSw("mesh", meshOn); setSw("stab", smooth); setSw("prec", precise);
  const custom = Object.keys(prefs).length ? " (con tus ajustes)" : "";
  $("dev").textContent = "Equipo: " + DEV.label + " · perfil " + TIER_ES[DEV.tier] + custom + ".";
}
$("redetect").onclick = () => {
  prefs = {}; try { localStorage.removeItem("fta_prefs"); } catch (e) {}
  applyProfile(); toast("Ajustes según tu equipo" + (started ? ": apaga y enciende la cámara para aplicarlos" : ""));
};
// Prueba real a los ~5 s de seguimiento: si el equipo va justo se aligera (nunca toca la camara).
let benchSecs = 0, benchDone = false;
function benchStep() {
  if (benchDone || loadingModels || !started) return;
  if (++benchSecs < 5) return;
  benchDone = true;
  const tips = [];
  if ((perf.total || 0) > 45 || usedCpu) {
    if (mode !== "FACE" && !precise && poseBase !== "lite" && prefs.prec === undefined) {
      poseBase = "lite"; try { if (pose) pose.close(); } catch (e) {} pose = null; fPose.reset(); ensureModels();
      tips.push("cuerpo en modo rápido");
    }
    if (meshOn && prefs.mesh === undefined) { meshOn = false; setSw("mesh", false); clearCanvas(); tips.push("sin dibujar la malla"); }
  } else if ((perf.dibujo || 0) > 6 && meshOn && prefs.mesh === undefined) {
    meshOn = false; setSw("mesh", false); clearCanvas(); tips.push("sin dibujar la malla");
  }
  if (tips.length) toast("Tu equipo va justo: " + tips.join(" y "));
}
// En el celular: que la pantalla no se apague mientras capturas.
let wake = null;
async function keepAwake(on) {
  try {
    if (on && "wakeLock" in navigator && !document.hidden) { if (!wake) { wake = await navigator.wakeLock.request("screen"); wake.addEventListener("release", () => { wake = null; }); } }
    else if (!on && wake) { await wake.release(); wake = null; }
  } catch (e) {}
}
document.addEventListener("visibilitychange", () => { if (started && !document.hidden) keepAwake(true); });
function sayHello() {
  const msg = { t: "hello", dev: DEV.label, tier: DEV.tier };
  if (wsOk && ws && ws.readyState === 1) ws.send(JSON.stringify(msg));
  else fetch("/hello", { method: "POST", body: JSON.stringify(msg) }).catch(() => {});
}
function toast(t) {
  const e = $("toast");
  e.textContent = t;
  e.classList.add("show");
  clearTimeout(toastT);
  toastT = setTimeout(() => e.classList.remove("show"), 2200);
}
function setOri(m) {
  const k = ["yaw", "pitch", "roll"];
  if (!m) { k.forEach((n) => { $("o-" + n).textContent = "–"; $("ob-" + n).style.setProperty("--v", 0); }); return; }
  const D = 180 / Math.PI;
  const d = [-Math.atan2(m[8], m[10]) * D, Math.atan2(m[9], Math.hypot(m[8], m[10])) * D, -Math.atan2(m[4], m[5]) * D];
  d.forEach((x, i) => {
    $("o-" + k[i]).textContent = Math.round(x) + "°";
    $("ob-" + k[i]).style.setProperty("--v", Math.max(-1, Math.min(1, x / 60)));
  });
}
function stopCam() {
  if (!started) return;
  if (rec.dataset.on === "1") { cmd("record"); setRec(false, 0); }
  if (tp.dataset.on === "1") { cmd("tpose"); setHold(false); }
  active = false; runId++;
  cancelAnimationFrame(raf); clearInterval(timer);
  schedId++;
  if (stream) stream.getTracks().forEach((t) => t.stop());
  stream = null; v.srcObject = null; started = false;
  keepAwake(false);
  frame.classList.remove("on"); mirror.classList.remove("on", "busy");
  cal.disabled = true; rec.disabled = true; tp.disabled = true; $("exp").disabled = true;
  if (wiz) { wiz = null; $("wiz").hidden = true; }
  clearCanvas(); setOri(null);
  seenFace = false; seenPose = false; fails = 0; sent = 0; det = 0; camFrames = 0;
  resetFilters();
  $("diag").dataset.level = "idle";
  $("diag-title").textContent = "Enciende la cámara y aquí verás cuántos fps tienes y por qué.";
  setState("idle", "Cámara apagada");
  toast("Seguimiento detenido");
}
$("stop").onclick = stopCam;
$("nok").onclick = () => { $("notice").hidden = true; go.click(); };
function cmd(c) {
  if (wsOk && ws && ws.readyState === 1) { ws.send(JSON.stringify({ t: "cmd", c: c })); return; }
  fetch("/cmd?c=" + c, { method: "POST" }).catch(() => {});
}

function applyMode(m, push) {
  mode = m;
  frame.dataset.mode = m;
  metersBox.hidden = (m === "BODY");
  $("ori").hidden = (m === "BODY");
  $("seg").style.setProperty("--i", ["FACE", "BODY", "BOTH"].indexOf(m));
  hint.textContent = HINTS[m];
  document.querySelectorAll("#seg button").forEach((b) => {
    b.setAttribute("aria-checked", b.dataset.m === m ? "true" : "false");
  });
  if (m === "FACE") clearCanvas();
  if (push) cmd("mode_" + m);
  if (started) ensureModels();
}
document.querySelectorAll("#seg button").forEach((b) => { b.onclick = () => applyMode(b.dataset.m, true); });
applyMode("FACE", false);
function applyHands(on, push) {
  handsOn = on;
  $("hands").setAttribute("aria-checked", on ? "true" : "false");
  if (push) cmd("hands_" + (on ? 1 : 0));
  if (!on) clearCanvas();
  if (started) ensureModels();
}
$("hands").onclick = () => applyHands(!handsOn, true);
$("mesh").onclick = () => {
  meshOn = !meshOn;
  $("mesh").setAttribute("aria-checked", meshOn ? "true" : "false");
  savePref("mesh", meshOn);
  if (!meshOn) clearCanvas();
};
fetch("/mode").then((r) => r.json()).then((j) => {
  if (j.mode) applyMode(j.mode, false);
  if (typeof j.hands === "boolean") applyHands(j.hands, false);
  setStab(j.stab);
}).catch(() => {});

cal.onclick = () => {
  cmd("calibrate");
  cal.textContent = "Calibrado"; toast("Pose neutra guardada");
  setTimeout(() => { cal.textContent = "Calibrar"; }, 1400);
};
rec.onclick = () => cmd("record");
tp.onclick = () => cmd("tpose");

// ---------------- cuenta regresiva + insignia REC (el estado lo manda Blender)
let cdEnd = 0, recStart = 0;
setInterval(() => {
  const left = cdEnd - performance.now();
  $("cdown").hidden = !(left > 0);
  if (left > 0) $("cdn").textContent = Math.ceil(left / 1000);
  if (!$("recbadge").hidden) $("rect").textContent = ((performance.now() - recStart) / 1000).toFixed(1) + " s";
}, 100);
let reviewPrev = false;
function onRecStatus(j) {
  if (!!j.review !== reviewPrev) {
    reviewPrev = !!j.review;
    if (reviewPrev && !j.rec) setTimeout(() => toast("Blender está mostrando la toma: el directo sigue en pausa hasta que pulses Volver al directo o Grabar"), 1800);
  }
  cdEnd = j.cd > 0 ? performance.now() + j.cd * 1000 : 0;
  if (j.cd > 0) rec.textContent = "Cancelar";
  const was = !$("recbadge").hidden;
  if (j.rec && !was) { recStart = performance.now(); $("recbadge").hidden = false; startVoice(); }
  if (!j.rec && was) { $("recbadge").hidden = true; stopVoice(); if (j.take) toast(j.take + " guardada en Blender"); }
}

// ---------------- voz con la toma (para lip-sync y referencia)
let voiceOn = false, micStream = null, recorder = null, voiceChunks = [], voiceTs = 0;
$("voice").onclick = () => {
  voiceOn = !voiceOn; setSw("voice", voiceOn); savePref("voice", voiceOn);
  if (voiceOn && !micStream) getMic().then((ok) => { if (!ok) { voiceOn = false; setSw("voice", false); } });
  toast(voiceOn ? "Tu voz se grabará con cada toma" : "Sin audio en las tomas");
};
async function getMic() {
  try {
    micStream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: false, noiseSuppression: true, autoGainControl: true } });
    return true;
  } catch (e) { toast("No pude usar el micrófono: revisa el permiso del navegador"); return false; }
}
async function startVoice() {
  if (!voiceOn || recorder) return;
  if (!micStream && !(await getMic())) return;
  const types = ["audio/webm;codecs=opus", "audio/ogg;codecs=opus", "audio/mp4", "audio/webm"];
  const mime = types.find((t) => window.MediaRecorder && MediaRecorder.isTypeSupported && MediaRecorder.isTypeSupported(t)) || "";
  try { recorder = new MediaRecorder(micStream, mime ? { mimeType: mime } : {}); } catch (e) { recorder = null; return; }
  voiceChunks = [];
  recorder.ondataavailable = (e) => { if (e.data && e.data.size) voiceChunks.push(e.data); };
  recorder.onstart = () => { voiceTs = performance.now() / 1000; };   // mismo reloj que los cuadros
  recorder.onstop = () => {
    const type = recorder.mimeType || mime || "audio/webm";
    const ext = type.includes("ogg") ? "ogg" : type.includes("mp4") ? "mp4" : "webm";
    const blob = new Blob(voiceChunks, { type }); recorder = null;
    if (!blob.size) return;
    fetch("/audio?ts=" + voiceTs.toFixed(4) + "&ext=" + ext, { method: "POST", body: blob })
      .then((r) => { toast(r.ok ? "Audio enviado a Blender" : "Blender no aceptó el audio"); })
      .catch(() => toast("No se pudo enviar el audio"));
  };
  recorder.start(1000);
}
function stopVoice() { try { if (recorder && recorder.state !== "inactive") recorder.stop(); } catch (e) {} }

// ---------------- asistente de rango de expresiones
const WIZ = [
  ["neutral", "Cara neutra y relajada, mirando a la cámara"],
  ["jaw", "Abre la boca al máximo"],
  ["smile", "Sonríe grande, mostrando los dientes"],
  ["browup", "Levanta las cejas todo lo que puedas"],
  ["frown", "Frunce el ceño (baja las cejas)"],
  ["eyes", "Cierra los ojos con fuerza"],
  ["kiss", "Haz un beso, luego infla las mejillas"],
];
let wiz = null, rawFace = null;
$("exp").onclick = () => {
  if (wiz) return;
  if (mode === "BODY") { toast("Cambia a Rostro o Los dos para calibrar expresiones"); return; }
  wiz = { i: 0, t0: performance.now(), max: {}, fired: false };
  $("wiz").hidden = false;
};
$("wizx").onclick = () => { wiz = null; $("wiz").hidden = true; };
setInterval(() => {
  if (!wiz) return;
  const PREP = 1200, CAP = 2200, now = performance.now(), el = now - wiz.t0, step = WIZ[wiz.i];
  $("wizs").textContent = "Paso " + (wiz.i + 1) + " de " + WIZ.length;
  $("wizt").textContent = step[1];
  if (!seenFace) { wiz.t0 = now - Math.min(el, PREP); $("wizs").textContent = "No veo tu cara: ponte frente a la cámara"; return; }
  $("wizb").style.transform = "scaleX(" + Math.max(0, Math.min(1, (el - PREP) / CAP)) + ")";
  if (el >= PREP) {
    if (step[0] === "neutral" && !wiz.fired) { cmd("calibrate"); wiz.fired = true; }
    if (step[0] !== "neutral" && rawFace) for (const k in rawFace) wiz.max[k] = Math.max(wiz.max[k] || 0, rawFace[k]);
  }
  if (el >= PREP + CAP) {
    wiz.i++; wiz.t0 = now; wiz.fired = false;
    if (wiz.i >= WIZ.length) {
      const msg = { t: "range", max: wiz.max };
      if (wsOk && ws && ws.readyState === 1) ws.send(JSON.stringify(msg));
      else fetch("/range", { method: "POST", body: JSON.stringify(msg) }).catch(() => {});
      wiz = null; $("wiz").hidden = true;
      toast("Rango de expresiones guardado en Blender");
    }
  }
}, 50);

// ---------------- atajos de teclado
document.addEventListener("keydown", (e) => {
  if (e.target && /INPUT|TEXTAREA|SELECT/.test(e.target.tagName)) return;
  if (e.ctrlKey || e.metaKey || e.altKey) return;
  const k = e.key.toLowerCase();
  const click = (b) => { if (b && !b.disabled) { b.click(); e.preventDefault(); } };
  if (k === " ") click(rec);
  else if (k === "c") click(cal);
  else if (k === "p") click(tp);
  else if (k === "h") click($("hands"));
  else if (k === "escape" && wiz) $("wizx").click();
  else if (k === "1" || k === "2" || k === "3") {
    const m = { 1: "FACE", 2: "BODY", 3: "BOTH" }[k];
    const b = document.querySelector('[data-m="' + m + '"]'); if (b) { b.click(); e.preventDefault(); }
  }
});
function setHold(on) { tp.dataset.on = on ? "1" : "0"; tp.textContent = on ? "Reanudar" : "Pose T"; }

async function loadTasks() {
  if (tasks) return;
  tasks = await import(BASE + "/+esm");
  fileset = await tasks.FilesetResolver.forVisionTasks(BASE + "/wasm");
}
async function make(cls, model, extra) {
  const o = (d) => Object.assign({ baseOptions: { modelAssetPath: model, delegate: d }, runningMode: "VIDEO" }, extra);
  try { return await cls.createFromOptions(fileset, o("GPU")); }
  catch (e) { usedCpu = true; return await cls.createFromOptions(fileset, o("CPU")); }
}
async function ensureModels() {
  // Una carga a la vez: si ya se esta cargando algo, se vuelve a mirar al terminar (evita modelos duplicados).
  if (loadingModels) { setTimeout(() => { if (started) ensureModels(); }, 400); return; }
  const needFace = mode !== "BODY" && !face;
  const needPose = mode !== "FACE" && !pose;
  const needHand = handsOn && !hand;
  if (!needFace && !needPose && !needHand) return;
  loadingModels = true;
  setState("loading", "Cargando el modelo de IA. Tarda unos segundos…");
  try {
    await loadTasks();
    if (needFace) face = await make(tasks.FaceLandmarker, FACE_MODEL,
      { outputFaceBlendshapes: true, outputFacialTransformationMatrixes: true, numFaces: 1,
        minFaceDetectionConfidence: .6, minFacePresenceConfidence: .6, minTrackingConfidence: .6 });
    if (needPose) pose = await make(tasks.PoseLandmarker, POSE_MODEL.split("full").join(precise ? "heavy" : poseBase),
      { numPoses: 1, minPoseDetectionConfidence: .6, minPosePresenceConfidence: .6, minTrackingConfidence: .5 });
    if (needHand) hand = await make(tasks.HandLandmarker, HAND_MODEL, { numHands: 2, minHandDetectionConfidence: .6, minHandPresenceConfidence: .6, minTrackingConfidence: .5 });
  } catch (e) {
    setState("error", "No se pudo cargar el modelo de IA. Revisa tu conexión a internet.");
  }
  loadingModels = false;
}

// ---------------- transporte: WebSocket binario (rapido) con HTTP como respaldo
let ws = null, wsOk = false, wsTried = -1e9, namesSent = false, blendNames = null, bstat = null, dropped = 0, inflight = 0;
function applyStatus(j) {
  fails = 0; setRec(j.rec, j.n); setHold(!!j.hold); setStab(j.stab); onRecStatus(j);
  if (j.mode && j.mode !== mode) applyMode(j.mode, false);
  if (typeof j.hands === "boolean" && j.hands !== handsOn) applyHands(j.hands, false);
  if (typeof j.bfps === "number") bstat = j;
}
function wsConnect() {
  if (ws || !("WebSocket" in window)) return;
  wsTried = performance.now();
  let opened = false, sock;
  try { sock = new WebSocket((location.protocol === "https:" ? "wss://" : "ws://") + location.host + "/ws"); }
  catch (e) { return; }
  ws = sock; sock.binaryType = "arraybuffer";
  const to = setTimeout(() => { if (!opened) try { sock.close(); } catch (e) {} }, 3000);
  sock.onopen = () => { opened = true; clearTimeout(to); wsOk = true; namesSent = false; fails = 0; sayHello(); };
  sock.onmessage = (e) => { try { applyStatus(JSON.parse(e.data)); } catch (er) {} };
  sock.onclose = () => { clearTimeout(to); if (ws === sock) { ws = null; wsOk = false; } };
  sock.onerror = () => {};
}
function pack(o) {
  const face = !!(blendNames && o.jawOpen !== undefined), nb = face ? blendNames.length : 0, hs = o._h || [];
  const n = 3 + nb + (o._m ? 16 : 0) + (o._p ? 132 : 0) + (o._n ? 3 : 0) + (hs.length ? 1 + 64 * hs.length : 0) + (o._i ? 68 : 0);
  const buf = new ArrayBuffer(8 + 4 * n);
  new DataView(buf).setFloat64(0, o._ts, true);
  const f = new Float32Array(buf, 8, n);
  let i = 3, flags = 0;
  if (face) { flags |= 1; for (const k of blendNames) f[i++] = o[k] || 0; }
  if (o._m) { flags |= 2; f.set(o._m, i); i += 16; }
  if (o._p) { flags |= 4; f.set(o._p, i); i += 99; f.set(o._v || new Array(33).fill(1), i); i += 33; }
  if (o._n) { flags |= 8; f.set(o._n, i); i += 3; }
  if (hs.length) { flags |= 16; f[i++] = hs.length; for (const h of hs) { f[i++] = h.s === "L" ? 0 : 1; f.set(h.w, i); i += 63; } }
  if (o._i) { flags |= 32; f.set(o._i, i); i += 68; }
  f[0] = 2; f[1] = flags; f[2] = nb;
  return buf;
}
function send(o) {
  if (wsOk && ws && ws.readyState === 1) {
    // Si la red no da abasto se descarta el cuadro en vez de acumular retraso.
    if (ws.bufferedAmount > 24000) { dropped++; return; }
    if (!namesSent && blendNames) { ws.send(JSON.stringify({ t: "names", names: blendNames })); namesSent = true; }
    ws.send(pack(o)); sent++;
    return;
  }
  // Respaldo HTTP: hasta 2 peticiones en vuelo para no esperar cada ida y vuelta.
  if (inflight >= 2 || performance.now() < retryAt) { dropped++; return; }
  inflight++;
  fetch("/data", { method: "POST", body: JSON.stringify(o) })
    .then((r) => r.json())
    .then((j) => { sent++; applyStatus(j); })
    .catch(() => { fails++; retryAt = performance.now() + 1000; })
    .finally(() => { inflight--; });
}

function clearCanvas() { ctx.clearRect(0, 0, cv.width, cv.height); }
function addLines(conns, lms, W, H, vis) {
  for (const c of conns) {
    const a = lms[c.start], b = lms[c.end];
    if (vis && ((a.visibility ?? 1) < 0.5 || (b.visibility ?? 1) < 0.5)) continue;
    ctx.moveTo(a.x * W, a.y * H);
    ctx.lineTo(b.x * W, b.y * H);
  }
}
function stroke2(w, col) {
  ctx.lineCap = "round";
  ctx.strokeStyle = "rgba(0,0,0,.35)";
  ctx.lineWidth = w + 3;
  ctx.stroke();
  ctx.strokeStyle = col || ACC;
  ctx.lineWidth = w;
  ctx.stroke();
}
const POSE_BONES = [[11, 13], [13, 15], [12, 14], [14, 16], [11, 12], [11, 23], [12, 24], [23, 24],
                    [23, 25], [25, 27], [24, 26], [26, 28], [27, 31], [28, 32], [15, 19], [16, 20]];
const POSE_JOINTS = [11, 12, 13, 14, 15, 16, 23, 24, 25, 26, 27, 28];
function drawPose(lms) {
  if (!lms) return;
  const W = cv.width, H = cv.height, s = Math.max(2, W / 220);
  const vis = (i) => lms[i].visibility ?? 1, ok = (i) => vis(i) >= 0.5;
  const X = (i) => lms[i].x * W, Y = (i) => lms[i].y * H;
  if (ok(11) && ok(12) && ok(23) && ok(24)) {
    ctx.beginPath();
    ctx.moveTo(X(11), Y(11)); ctx.lineTo(X(12), Y(12)); ctx.lineTo(X(24), Y(24)); ctx.lineTo(X(23), Y(23));
    ctx.closePath(); ctx.fillStyle = "rgba(53,224,187,.12)"; ctx.fill();
  }
  ctx.beginPath();
  for (const [p, q] of POSE_BONES) if (ok(p) && ok(q)) { ctx.moveTo(X(p), Y(p)); ctx.lineTo(X(q), Y(q)); }
  stroke2(s * .7);
  // Cada articulacion se atenua si la camara duda de ella: asi ves que parte detecta peor.
  for (const i of POSE_JOINTS) {
    if (vis(i) < 0.3) continue;
    ctx.globalAlpha = Math.min(1, vis(i) + .2);
    ctx.beginPath(); ctx.arc(X(i), Y(i), s * 2.4, 0, 6.2832); ctx.lineWidth = 1.5; ctx.strokeStyle = ACC; ctx.stroke();
    ctx.beginPath(); ctx.arc(X(i), Y(i), s * .8, 0, 6.2832); ctx.fillStyle = "#fff"; ctx.fill();
  }
  ctx.globalAlpha = 1;
  if (!(seenFace && mode !== "BODY") && ok(7) && ok(8)) {
    const r = Math.hypot(X(7) - X(8), Y(7) - Y(8)) * .8;
    ctx.beginPath(); ctx.arc((X(7) + X(8)) / 2, (Y(7) + Y(8)) / 2, r, 0, 6.2832);
    ctx.lineWidth = 1.5; ctx.strokeStyle = ACC; ctx.setLineDash([3, 5]); ctx.stroke(); ctx.setLineDash([]);
  }
}
// Suelo analizado por Blender, dibujado sobre el video: cuadricula de 50 cm alrededor de tu punto de
// partida y los pies en verde cuando apoyan (anclados).
function drawFloor(lms) {
  const R = bstat && bstat.room;
  if (!R || !R.ok || R.h === null) return;
  const W = cv.width, H = cv.height, f = (W / 2) / Math.tan(R.fov / 2), cx = W / 2, cy = H / 2;
  const P = (a, b) => {
    const p = [R.o[0] + R.x[0] * a + R.d[0] * b, R.o[1] + R.x[1] * a + R.d[1] * b, R.o[2] + R.x[2] * a + R.d[2] * b];
    return p[2] > 0.25 ? [cx + f * p[0] / p[2], cy + f * p[1] / p[2]] : null;
  };
  ctx.save();
  ctx.lineWidth = 1;
  for (let k = -4; k <= 4; k++) {
    const g = 0.5 * k;
    for (const [a0, b0, a1, b1] of [[g, -2, g, 2], [-2, g, 2, g]]) {
      ctx.beginPath();
      let started = false;
      for (let t = 0; t <= 16; t++) {
        const q = P(a0 + (a1 - a0) * t / 16, b0 + (b1 - b0) * t / 16);
        if (!q) { started = false; continue; }
        if (!started) { ctx.moveTo(q[0], q[1]); started = true; } else ctx.lineTo(q[0], q[1]);
      }
      ctx.strokeStyle = k === 0 ? "rgba(53,224,187,.55)" : "rgba(53,224,187,.22)";
      ctx.stroke();
    }
  }
  if (lms) for (const o of [0, 1]) {
    const a = lms[29 + o], b = lms[31 + o];
    if (!a || !b) continue;
    ctx.beginPath();
    ctx.ellipse((a.x + b.x) / 2 * W, (a.y + b.y) / 2 * H, Math.max(8, W / 60), Math.max(4, W / 160), 0, 0, 6.2832);
    ctx.fillStyle = R.c[o] ? "rgba(53,224,187,.75)" : "rgba(255,255,255,.18)";
    ctx.fill();
  }
  ctx.restore();
}
function drawFace(lms, light) {
  if (!lms || !tasks) return;
  const FL = tasks.FaceLandmarker, W = cv.width, H = cv.height;
  if (!light && FL.FACE_LANDMARKS_TESSELATION) {
    ctx.beginPath();
    addLines(FL.FACE_LANDMARKS_TESSELATION, lms, W, H, false);
    ctx.lineWidth = 1;
    ctx.strokeStyle = "rgba(255,255,255,.18)";
    ctx.stroke();
  }
  ctx.beginPath();
  for (const set of [FL.FACE_LANDMARKS_FACE_OVAL, FL.FACE_LANDMARKS_LEFT_EYE, FL.FACE_LANDMARKS_RIGHT_EYE,
                     FL.FACE_LANDMARKS_LEFT_EYEBROW, FL.FACE_LANDMARKS_RIGHT_EYEBROW, FL.FACE_LANDMARKS_LIPS])
    if (set) addLines(set, lms, W, H, false);
  stroke2(Math.max(2, W / 260));
  let x0 = 1, y0 = 1, x1 = 0, y1 = 0;
  for (const p of lms) { if (p.x < x0) x0 = p.x; if (p.x > x1) x1 = p.x; if (p.y < y0) y0 = p.y; if (p.y > y1) y1 = p.y; }
  const bx = (x0 - .03) * W, by = (y0 - .04) * H, bw = (x1 - x0 + .06) * W, bh = (y1 - y0 + .08) * H, k = Math.min(bw, bh) * .16;
  ctx.beginPath();
  for (const [cx, cy, sx, sy] of [[bx, by, 1, 1], [bx + bw, by, -1, 1], [bx, by + bh, 1, -1], [bx + bw, by + bh, -1, -1]]) {
    ctx.moveTo(cx + sx * k, cy); ctx.lineTo(cx, cy); ctx.lineTo(cx, cy + sy * k);
  }
  ctx.lineWidth = 2; ctx.strokeStyle = ACC; ctx.stroke();
}
const HAND_CHAINS = [[1, 2, 3, 4], [5, 6, 7, 8], [9, 10, 11, 12], [13, 14, 15, 16], [17, 18, 19, 20]];
function drawHands(all) {
  if (!all) return;
  const W = cv.width, H = cv.height, s = Math.max(1.5, W / 330);
  for (const lms of all) {
    const X = (i) => lms[i].x * W, Y = (i) => lms[i].y * H;
    ctx.beginPath();
    [0, 5, 9, 13, 17].forEach((i, k) => (k ? ctx.lineTo(X(i), Y(i)) : ctx.moveTo(X(i), Y(i))));
    ctx.closePath(); ctx.fillStyle = "rgba(255,255,255,.12)"; ctx.fill();
    ctx.beginPath();
    ctx.moveTo(X(0), Y(0)); ctx.lineTo(X(1), Y(1));
    for (const ch of HAND_CHAINS) { ctx.moveTo(X(ch[0]), Y(ch[0])); for (let k = 1; k < 4; k++) ctx.lineTo(X(ch[k]), Y(ch[k])); }
    ctx.moveTo(X(0), Y(0)); [5, 9, 13, 17].forEach((i) => ctx.lineTo(X(i), Y(i)));
    stroke2(s, "rgba(255,255,255,.95)");
    for (let i = 0; i < 21; i++) {
      const tip = i > 0 && i % 4 === 0;
      ctx.beginPath(); ctx.arc(X(i), Y(i), s * (tip ? 1.9 : 1.1), 0, 6.2832);
      ctx.fillStyle = tip ? ACC : "#fff"; ctx.fill();
    }
  }
}

go.onclick = async () => {
  try {
    if (!navigator.mediaDevices) {
      setState("error", location.protocol === "http:"
        ? "Esta dirección no es segura (http). Escanea el QR de nuevo: el enlace debe empezar por https."
        : "Tu navegador no permite usar la cámara en esta página.");
      return;
    }
    mirror.classList.add("busy");
    const run = ++runId;
    setState("loading", "Abriendo la cámara…");
    stream = await navigator.mediaDevices.getUserMedia({
      // 720p: mas pixeles por landmark = menos temblor, sobre todo si la cara o el cuerpo quedan lejos.
      video: camConstraints(), audio: false });
    v.srcObject = stream;
    await v.play();
    if (v.requestVideoFrameCallback) {
      const cbf = () => { if (run !== runId) return; camFrames++; v.requestVideoFrameCallback(cbf); };
      v.requestVideoFrameCallback(cbf);
    }
    cv.width = v.videoWidth || 640;
    cv.height = v.videoHeight || 480;
    frame.classList.add("on");
    mirror.classList.add("on");
    started = true;
    active = true;
    benchSecs = 0; benchDone = false;
    keepAwake(true);

    await ensureModels();
    if (!active || run !== runId) return;
    cal.disabled = false;
    rec.disabled = false;
    tp.disabled = false;
    $("exp").disabled = false;

    timer = setInterval(() => {
      if (loadingModels) { sent = 0; $("diag-title").textContent = "Cargando el modelo de IA…"; return; }
      const seen = (mode !== "BODY" && seenFace) || (mode !== "FACE" && seenPose);
      if (fails > 2) setState("error", "Blender no responde. Revisa que el servidor esté activo.");
      else if (!seen) setState("search", mode === "FACE" ? "No veo tu cara. Acércate a la luz." : "No te veo. Aléjate para entrar en cuadro.");
      else setState("live", "Conectado a Blender · " + sent + " fps");
      lite = det < 20;
      if (!wsOk && performance.now() - wsTried > 5000) wsConnect();
      const camF = v.requestVideoFrameCallback && !document.hidden ? camFrames : det;
      renderDiag(camF, det, sent);
      benchStep();
      sent = 0; det = 0; camFrames = 0; dropped = 0;
    }, 1000);

    let last = -1, tick = 0;
    const cache = { P: null, V: null, pl: null, hs: null, hl: null };
    const loop = () => {
      if (!active) return;
      try {
      if (!loadingModels && v.currentTime !== last) {
        last = v.currentTime;
        det++; tick++;
        const ts = performance.now();
        const o = {};
        let any = false;
        // Con varios modelos activos, cuerpo y manos se turnan (uno cada dos cuadros).
        const heavy = mode === "BOTH" || handsOn;
        const vis = !document.hidden;  // con la pestana oculta no se dibuja nada: todo el tiempo va a detectar
        if (vis) clearCanvas();
        if (cv.width !== v.videoWidth && v.videoWidth) { cv.width = v.videoWidth; cv.height = v.videoHeight; }
        const tStart = performance.now();
        let dms = 0;
        let t = performance.now();
        if (face && mode !== "BODY") {
          const r = face.detectForVideo(v, ts);
          seenFace = !!(r.faceBlendshapes && r.faceBlendshapes.length);
          if (!seenFace) { setOri(null); if (fBlend) fBlend.reset(); fQuat.reset(); fPos.reset(); lastQ = null; }
          if (seenFace) {
            const cats = r.faceBlendshapes[0].categories, raw = cats.map((c) => c.score);
            if (!blendNames) { blendNames = cats.map((c) => c.categoryName).filter((n) => n[0] !== "_"); namesSent = false; }
            const sv = smooth ? blendFilter(cats).f(raw, ts / 1000) : raw;
            cats.forEach((c, i) => { if (c.categoryName[0] !== "_") o[c.categoryName] = r4(Math.max(0, Math.min(1, sv[i]))); });
            rawFace = {}; cats.forEach((c, i) => { if (c.categoryName[0] !== "_") rawFace[c.categoryName] = raw[i]; });
            setMeter("jaw", o.jawOpen);
            setMeter("smile", (o.mouthSmileLeft + o.mouthSmileRight) / 2 * 1.4);
            setMeter("brow", Math.max(o.browInnerUp, o.browOuterUpLeft, o.browOuterUpRight));
            setMeter("blink", (o.eyeBlinkLeft + o.eyeBlinkRight) / 2);
            if (r.facialTransformationMatrixes && r.facialTransformationMatrixes.length) {
              const md = Array.from(r.facialTransformationMatrixes[0].data);
              o._m = filterHead(md, ts / 1000).map(r4);
              setOri(o._m);
            }
            if (vis && meshOn && r.faceLandmarks && r.faceLandmarks.length) dms += T(() => drawFace(r.faceLandmarks[0], lite));
            any = true;
          }
          ema("cara", performance.now() - t);
        }
        t = performance.now();
        if (pose && mode !== "FACE") {
          if (!heavy || tick % 2 === 0 || cache.P === null) {
            const r = pose.detectForVideo(v, ts);
            const wl = r.worldLandmarks && r.worldLandmarks[0];
            seenPose = !!wl;
            if (wl) {
              const P0 = [], V = [];
              for (const l of wl) { P0.push(l.x, l.y, l.z); V.push(r4(l.visibility ?? 1)); }
              // Saltos imposibles (un brazo que "se teletransporta" con poca confianza): se ignoran.
              if (prevP0) for (let i = 0; i < 33; i++) {
                const d = Math.hypot(P0[3 * i] - prevP0[3 * i], P0[3 * i + 1] - prevP0[3 * i + 1], P0[3 * i + 2] - prevP0[3 * i + 2]);
                if (d > 0.35 && V[i] < 0.8) for (let c = 0; c < 3; c++) P0[3 * i + c] = prevP0[3 * i + c];
              }
              prevP0 = P0.slice();
              const P = (smooth ? fPose.f(P0, ts / 1000) : P0).map(r4);
              cache.P = P; cache.V = V; cache.pl = r.landmarks[0];
              // Puntos en la imagen (para calcular tu posicion real en la habitacion en Blender)
              const im0 = []; for (const l of r.landmarks[0]) im0.push(l.x, l.y);
              const imf = smooth ? fImg.f(im0, ts / 1000) : im0;
              cache.img = [v.videoWidth || cv.width, v.videoHeight || cv.height].concat(imf.map((x) => Math.round(x * 1e5) / 1e5));
              const sa = r.landmarks[0][11], sb = r.landmarks[0][12];
              cache.pn = [(sa.x + sb.x) / 2 * cv.width, (sa.y + sb.y) / 2 * cv.height,
                          Math.hypot((sa.x - sb.x) * cv.width, (sa.y - sb.y) * cv.height)];
              if (smooth) cache.pn = fPn.f(cache.pn, ts / 1000);
              cache.pn = cache.pn.map(r4);
            } else { cache.P = null; cache.V = null; cache.pl = null; cache.pn = null; cache.img = null; fPose.reset(); fPn.reset(); fImg.reset(); prevP0 = null; }
            ema("cuerpo", performance.now() - t);
          }
          if (cache.P) {
            o._p = cache.P; o._v = cache.V; if (cache.pn) o._n = cache.pn; if (cache.img) o._i = cache.img;
            if (vis) dms += T(() => { drawFloor(cache.pl); drawPose(cache.pl); });
            any = true;
          }
        }
        t = performance.now();
        if (hand && handsOn) {
          if (tick % 2 === 1 || cache.hs === null) {
            const r = hand.detectForVideo(v, ts);
            const best = {};
            (r.worldLandmarks || []).forEach((wl, i) => {
              const hd = r.handedness[i][0], side = hd.categoryName === "Left" ? "R" : "L";
              if (!best[side] || hd.score > best[side].score) best[side] = { score: hd.score, wl: wl };
            });
            const hs = [];
            for (const side of ["L", "R"]) {
              if (!best[side]) continue;
              const w = [];
              for (const l of best[side].wl) w.push(l.x, l.y, l.z);
              hs.push({ s: side, w: (smooth ? fHand[side].f(w, ts / 1000) : w).map(r4) });
            }
            cache.hs = hs; cache.hl = r.landmarks;
            for (const s of ["L", "R"]) if (!hs.some((h) => h.s === s)) fHand[s].reset();
            ema("manos", performance.now() - t);
          }
          if (cache.hs && cache.hs.length) { o._h = cache.hs; any = true; }
          if (vis) dms += T(() => drawHands(cache.hl));
        }
        // Hora exacta de captura: Blender la usa para suavizar y grabar al ritmo real de la camara,
        // sin el temblor que mete la red.
        if (any) { o._ts = Math.round(ts * 10) / 10000; send(o); }
        ema("dibujo", dms);
        ema("total", performance.now() - tStart);
      }
      } catch (e) { console.error("Face Tracker:", e); }
      schedule();
    };
    stepFn = loop;
    loop();
  } catch (e) {
    mirror.classList.remove("busy");
    const msgs = {
      NotAllowedError: "El navegador bloqueó la cámara. Toca el candado de la barra de direcciones, permite la cámara y recarga.",
      NotFoundError: "No encuentro ninguna cámara en este dispositivo.",
      NotReadableError: "Otra app está usando la cámara. Ciérrala e intenta de nuevo.",
      OverconstrainedError: "La cámara no admite la resolución pedida."
    };
    setState("error", msgs[e.name] || ("No se pudo iniciar (" + e.name + "): " + e.message));
  }
};
applyProfile();
wsConnect();  // conexion rapida lista antes de encender la camara
setTimeout(() => { if (!wsOk) sayHello(); }, 3500);
</script>
</body></html>"""

QR_PAGE = r"""<!doctype html><html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Face Tracker by Alex</title>
<link href="https://fonts.googleapis.com/css2?family=Geist:wght@400;500;600&display=swap" rel="stylesheet">
<style>
:root{--bg:#E7E8E6;--surface:#F2F3F1;--ink:#16181A;--muted:#6C7074;--line:rgba(22,24,26,.12);color-scheme:light dark}
@media (prefers-color-scheme:dark){:root{--bg:#121414;--surface:#1A1D1D;--ink:#ECEFEE;--muted:#8C9294;--line:rgba(255,255,255,.11)}}
body{margin:0;min-height:100vh;display:grid;place-items:center;background:var(--bg);color:var(--ink);
font-family:"Geist","Inter",system-ui,sans-serif;text-align:center;padding:24px;-webkit-font-smoothing:antialiased}
.card{background:var(--surface);border:1px solid var(--line);border-radius:24px;padding:36px 32px;max-width:400px}
h1{margin:0 0 4px;font-size:1.3rem;font-weight:500;letter-spacing:-.02em}
#q{display:inline-block;margin:22px 0;padding:14px;border-radius:16px;background:#fff;border:1px solid var(--line)}
p{margin:6px 0;color:var(--muted);line-height:1.5;font-size:.9rem} b{color:var(--ink);font-weight:500;word-break:break-all}
</style>
<script src="https://cdnjs.cloudflare.com/ajax/libs/qrcodejs/1.0.0/qrcode.min.js"></script>
</head><body><div class="card">
<h1>Escanea con tu celular</h1>
<div id="q"></div>
<p><b>__URL__</b></p>
<p>__NOTE__</p>
</div>
<script>new QRCode(document.getElementById("q"), {text: "__URL__", width: 240, height: 240});</script>
</body></html>"""


def status():
    cdu = _rec.get("cd_until") or 0.0
    return {"rec": _rec["on"], "n": _rec["n"], "mode": _state["mode"], "hands": _state["use_hands"],
            "cd": round(max(0.0, cdu - time.time()), 2) if cdu else 0, "review": bool(_state.get("review")),
            "take": _rec.get("last_take", ""),
            "hold": _hold["on"], "stab": _state.get("stab", 0.55),
            "bfps": round(_stats["afps"], 1), "ms": round(_stats["ms"], 1), "rfps": round(_stats["fps"], 1),
            "room": _room.get("status"), "busy": round(_stats["busy"] * 1000.0 + _stats["ms"], 1)}


def publish_checked(vals, m, pose, vis, pn, hands, ts, img=None):
    # Valores no finitos (NaN/Inf) nunca llegan a los huesos: se descarta solo la parte danada.
    if not (isinstance(ts, float) and math.isfinite(ts)):
        ts = time.perf_counter()
    if vals:
        vals = {k: v for k, v in vals.items() if math.isfinite(v)}
    if m is not None and not _finite(m):
        m = None
        _bad_frame("matriz")
    if pose is not None and not (_finite(pose) and _finite(vis or [])):
        pose = vis = img = None
        _bad_frame("pose")
    if pn is not None and not _finite(pn):
        pn = None
    if img is not None and not _finite(img):
        img = None
    if hands:
        hands = {k: v for k, v in hands.items() if _finite(v)} or None
    if not (vals or m or pose or hands):
        return None
    publish(vals or None, m, pose, vis, pn, hands, ts, img)


def publish(vals, m, pose, vis, pn, hands, ts, img=None):
    # Todo el cuadro se publica de una sola vez: Blender nunca mezcla datos de dos cuadros distintos.
    with _state["lock"]:
        _state["count"] += 1
        fr = {"latest": vals, "matrix": m, "pose": pose, "vis": vis, "pn": pn, "hands": hands, "ts": ts,
              "seq": _state["count"], "img": img}
        _state["frame"] = fr
        _state["queue"].append(fr)
    _stats["last_rx"] = time.time()


def _finite(seq):
    return seq is not None and all(math.isfinite(x) for x in seq)


def _bad_frame(reason):
    _stats["bad"] = _stats.get("bad", 0) + 1
    _stats["bad_why"] = reason


def parse_binary(data, names):
    # [float64 ts][float32: version, flags, nb, gestos(nb), matriz16, pose99+vis33, pn3, nmanos, (lado, 63)*n,
    #  img68]. Un cuadro mal formado se descarta entero (nunca se aplica a medias ni corta la conexion).
    if len(data) < 20 or (len(data) - 8) % 4:
        return _bad_frame("tamano")
    ts = struct.unpack_from("<d", data, 0)[0]
    f = array("f")
    f.frombytes(data[8:])
    if sys.byteorder != "little":
        f.byteswap()
    if not (math.isfinite(f[0]) and math.isfinite(f[1]) and math.isfinite(f[2])) or int(f[0]) != 2:
        return _bad_frame("cabecera")
    flags, nb = int(f[1]), int(f[2])
    if flags < 0 or flags > 63 or nb < 0 or nb > 256:
        return _bad_frame("cabecera")
    n = len(f)
    need = 3 + (nb if flags & 1 else 0) + (16 if flags & 2 else 0) + (132 if flags & 4 else 0) + \
        (3 if flags & 8 else 0) + (68 if flags & 32 else 0)
    if n < need:
        return _bad_frame("corto")
    i = 3
    vals = None
    if flags & 1 and nb:
        if nb == len(names):
            vals = {k: v for k, v in zip(names, f[i:i + nb]) if math.isfinite(v)}
        i += nb
    m = pose = vis = pn = None
    if flags & 2:
        m = list(f[i:i + 16])
        i += 16
    if flags & 4:
        pose = list(f[i:i + 99])
        vis = list(f[i + 99:i + 132])
        i += 132
    if flags & 8:
        pn = list(f[i:i + 3])
        i += 3
    hands = None
    if flags & 16:
        nh = int(f[i]) if i < n and math.isfinite(f[i]) else -1
        i += 1
        if nh < 0 or nh > 2 or n < i + 64 * nh + (68 if flags & 32 else 0):
            return _bad_frame("manos")
        hands = {}
        for _ in range(nh):
            side = "L" if f[i] < 0.5 else "R"
            w = list(f[i + 1:i + 64])
            if _finite(w):
                hands[side] = w
            i += 64
    img = None
    if flags & 32:
        img = list(f[i:i + 68])   # ancho, alto del video + 33 puntos (x, y) normalizados
        i += 68
    publish_checked(vals, m, pose, vis, pn, hands or None, ts, img)


class QuietServer(ThreadingHTTPServer):
    daemon_threads = True
    # En Windows, SO_REUSEADDR deja que DOS programas abran el mismo puerto sin error (y los cuadros
    # llegan a cualquiera de los dos). Alli se pide el puerto en exclusiva.
    allow_reuse_address = os.name != "nt"

    def server_bind(self):
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            try:
                self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            except OSError:
                pass
        super().server_bind()

    def handle_error(self, request, client_address):
        _net_log("error de conexion: %s" % (sys.exc_info()[0].__name__ if sys.exc_info()[0] else "?"))


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 30

    def setup(self):
        with _conns_lock:
            _conns.add(self.request)
        # El saludo TLS se hace aqui, en el hilo de cada conexion, y no en el hilo principal del servidor.
        if hasattr(self.request, "do_handshake"):
            self.request.settimeout(10)
            self.request.do_handshake()
        super().setup()

    def finish(self):
        try:
            super().finish()
        finally:
            with _conns_lock:
                _conns.discard(self.request)

    def log_message(self, *a):
        pass

    def log_request(self, code="-", size="-"):
        try:
            ip = self.client_address[0]
            if self.path.split("?")[0] == "/" or ip not in _clients:
                ua = self.headers.get("User-Agent", "")
                kind = "iPhone/iPad" if ("iPhone" in ua or "iPad" in ua) else (
                    "Android" if "Android" in ua else "PC")
                _clients[ip] = {"kind": kind, "time": time.time(), "proto": "https" if self.server.__class__ and getattr(self.server.socket, "context", None) else "http"}
            else:
                _clients[ip]["time"] = time.time()
        except Exception:
            pass

    def _send(self, code, body=b"", ctype="text/html; charset=utf-8"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if body:
            self.wfile.write(body)

    def do_GET(self):
        p = self.path.split("?")[0]
        if p == "/ws" and self.headers.get("Upgrade", "").lower() == "websocket":
            self._ws()
        elif p == "/":
            self._send(200, PAGE.encode("utf-8"))
        elif p == "/mode":
            self._send(200, json.dumps({"mode": _state["mode"], "hands": _state["use_hands"],
                                        "stab": _state.get("stab", 0.55)}).encode(), "application/json")
        elif p == "/qr":
            html = QR_PAGE.replace("__URL__", _info["phone_url"]).replace("__NOTE__", _info["note"])
            self._send(200, html.encode("utf-8"))
        else:
            self._send(404)

    def do_POST(self):
        path, _, query = self.path.partition("?")
        try:
            n = int(self.headers.get("Content-Length", 0) or 0)
        except ValueError:
            n = -1
        limit = 80000000 if path == "/audio" else 1000000
        if n < 0 or n > limit:
            self.close_connection = True
            self._send(400)
            return
        if path == "/audio":
            # Audio de la toma (grabado en el navegador). Se guarda en un archivo temporal y Blender
            # lo coloca en la linea de tiempo en el siguiente ciclo.
            q = dict(kv.partition("=")[::2] for kv in query.split("&") if kv)
            ext = q.get("ext", "webm")
            ext = ext if ext in ("webm", "ogg", "mp4", "m4a", "wav", "mp3") else "webm"
            try:
                ts = float(q.get("ts", "0"))
            except ValueError:
                ts = 0.0
            if not math.isfinite(ts):
                ts = 0.0
            d = audio_tmp_dir()
            if _dir_size(d) + n > AUDIO_TMP_MAX:
                self.close_connection = True
                self._send(507)          # sin espacio reservado para audio temporal
                return
            fp = os.path.join(d, "voz_%d.%s" % (int(time.time() * 1000), ext))
            left = n
            with open(fp, "wb") as fh:
                while left > 0:
                    chunk = self.rfile.read(min(left, 1 << 20))
                    if not chunk:
                        break
                    fh.write(chunk)
                    left -= len(chunk)
            if left == 0 and n > 0:
                with _state["lock"]:
                    _state.setdefault("audio_q", []).append((fp, ts, time.time()))
                self._send(200, b'{"ok":true}', "application/json")
            else:
                _rm(fp)
                self._send(400)
            return
        raw = self.rfile.read(n) if n else b""
        if path == "/range":
            try:
                j = json.loads(raw)
                mx = j.get("max") if isinstance(j, dict) else None
                if isinstance(mx, dict):
                    _state["range_in"] = {str(k)[:40]: float(v) for k, v in mx.items()
                                          if isinstance(v, (int, float)) and math.isfinite(v)}
                    _state["cmds"].append("range")
            except (ValueError, TypeError):
                _bad_frame("json")
            self._send(200, b"{}", "application/json")
            return
        if path == "/hello":
            try:
                j = json.loads(raw)
                _info["device"] = "%s (perfil %s)" % (str(j.get("dev", ""))[:60], str(j.get("tier", ""))[:8])
            except Exception:
                pass
            self._send(200, b"{}", "application/json")
            return
        if path == "/cmd":
            c = query.split("c=")[-1]
            if c in CMDS_OK:
                _state["cmds"].append(c)
            self._send(200, b"{}", "application/json")
            return
        try:
            d = json.loads(raw)
            if not isinstance(d, dict):
                raise ValueError
            vals = {k: float(v) for k, v in d.items()
                    if isinstance(v, (int, float)) and not k.startswith("_")}
        except Exception:
            self._send(400)
            return
        try:
            m = d.get("_m")
            pp, vv = d.get("_p"), d.get("_v")
            pose = vis = None
            if isinstance(pp, list) and len(pp) == 99:
                pose = [float(x) for x in pp]
                vis = [float(x) for x in vv] if isinstance(vv, list) and len(vv) == 33 else None
            nn = d.get("_n")
            hh = d.get("_h")
            hands = {}
            if isinstance(hh, list):
                for item in hh:
                    try:
                        if item["s"] in ("L", "R") and len(item["w"]) == 63:
                            hands[item["s"]] = [float(x) for x in item["w"]]
                    except Exception:
                        pass
            ts = d.get("_ts")
            ii = d.get("_i")
            img = [float(x) for x in ii] if isinstance(ii, list) and len(ii) == 68 else None
            publish_checked(vals or None,
                    [float(x) for x in m] if isinstance(m, list) and len(m) == 16 else None,
                    pose, vis,
                    [float(x) for x in nn] if isinstance(nn, list) and len(nn) >= 3 else None,
                    hands or None,
                    float(ts) if isinstance(ts, (int, float)) else time.perf_counter(), img)
        except (TypeError, ValueError, KeyError):
            _bad_frame("json")
            self._send(400)
            return
        _stats["http"] = time.time()
        self._send(200, json.dumps(status()).encode(), "application/json")

    # ------------------------------------------------------------ WebSocket
    # Conexion persistente: cada cuadro viaja como un mensaje binario de ~1 KB (en vez de una peticion
    # HTTP con ~4 KB de JSON). Menos latencia y muchos mas cuadros por segundo, sobre todo por wifi.
    def _ws(self):
        key = self.headers.get("Sec-WebSocket-Key", "")
        acc = base64.b64encode(hashlib.sha1((key + WS_GUID).encode()).digest()).decode()
        self.send_response(101)
        self.send_header("Upgrade", "websocket")
        self.send_header("Connection", "Upgrade")
        self.send_header("Sec-WebSocket-Accept", acc)
        self.end_headers()
        self.wfile.flush()
        self.close_connection = True
        try:
            self.request.settimeout(60)
            self.request.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except Exception:
            pass
        names, last_st, last_push = [], None, 0.0
        rf = self.rfile
        buf = bytearray()
        cur = 1
        while _running:
            try:
                h = rf.read(2)
                if len(h) < 2:
                    break
                fin, op = h[0] & 0x80, h[0] & 0x0F
                ln = h[1] & 0x7F
                if ln == 126:
                    ln = struct.unpack(">H", rf.read(2))[0]
                elif ln == 127:
                    ln = struct.unpack(">Q", rf.read(8))[0]
                if ln > 1 << 20:
                    break
                mask = rf.read(4) if h[1] & 0x80 else b""
                data = rf.read(ln) if ln else b""
                if mask and data:
                    n = len(data)
                    km = (mask * (n // 4 + 1))[:n]
                    data = (int.from_bytes(data, "little") ^ int.from_bytes(km, "little")).to_bytes(n, "little")
                if op == 8:
                    self._ws_send(b"", 8)
                    break
                if op == 9:
                    self._ws_send(data, 10)
                    continue
                if op in (1, 2):
                    buf = bytearray(data)
                    cur = op
                elif op == 0:
                    buf += data
                    if len(buf) > WS_MAX_MSG:
                        break            # mensaje fragmentado sin fin: se corta (protege la memoria)
                else:
                    continue
                if not fin:
                    continue
                try:
                    self._ws_message(cur, buf, names)
                except Exception:
                    # Un mensaje malo se descarta; la conexion (y la captura) siguen.
                    _bad_frame("mensaje")
                    _net_log("ws: " + traceback.format_exc().strip().splitlines()[-1])
                # Estado de vuelta solo si cambio o cada 0.25 s (no hace falta uno por cuadro).
                st = status()
                now = time.time()
                key_ = (st["rec"], st["n"] // 10, st["mode"], st["hands"], st["hold"], st["stab"])
                if key_ != last_st or now - last_push > 0.25:
                    self._ws_send(json.dumps(st).encode(), 1)
                    last_st, last_push = key_, now
            except Exception as e:
                _net_log("ws cerrado: %s" % type(e).__name__)
                break

    def _ws_message(self, cur, buf, names):
        if cur == 2:
            parse_binary(bytes(buf), names)
            _stats["ws"] = time.time()
            return
        try:
            j = json.loads(buf.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return _bad_frame("json")
        if not isinstance(j, dict):
            return _bad_frame("json")
        t = j.get("t")
        if t == "names" and isinstance(j.get("names"), list):
            names[:] = [str(x)[:64] for x in j["names"][:256]]
        elif t == "range" and isinstance(j.get("max"), dict):
            _state["range_in"] = {str(k)[:40]: float(v) for k, v in j["max"].items()
                                  if isinstance(v, (int, float)) and math.isfinite(v)}
            _state["cmds"].append("range")
        elif t == "hello":
            _info["device"] = "%s (perfil %s)" % (str(j.get("dev", ""))[:60], str(j.get("tier", ""))[:8])
        elif t == "cmd" and j.get("c") in CMDS_OK:
            _state["cmds"].append(j["c"])

    def _ws_send(self, payload, op):
        n = len(payload)
        if n < 126:
            hdr = bytes((0x80 | op, n))
        elif n < 65536:
            hdr = bytes((0x80 | op, 126)) + struct.pack(">H", n)
        else:
            hdr = bytes((0x80 | op, 127)) + struct.pack(">Q", n)
        self.wfile.write(hdr + payload)
        self.wfile.flush()


# ------------------------------------------------------------------- red
def local_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def find_openssl():
    exe = shutil.which("openssl")
    if exe:
        return exe
    for c in (r"C:\Program Files\Git\usr\bin\openssl.exe",
              r"C:\Program Files\Git\mingw64\bin\openssl.exe",
              r"C:\Program Files\OpenSSL-Win64\bin\openssl.exe",
              "/usr/bin/openssl", "/opt/homebrew/bin/openssl", "/usr/local/bin/openssl"):
        if os.path.exists(c):
            return c
    return None


def make_cert_py(ip, cert, key):
    # Certificado autofirmado con la libreria cryptography (no necesita OpenSSL).
    import datetime
    import ipaddress
    from cryptography import x509
    from cryptography.x509.oid import NameOID
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    k = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "face-tracker")])
    now = datetime.datetime.now(datetime.timezone.utc)
    c = (x509.CertificateBuilder()
         .subject_name(name).issuer_name(name)
         .public_key(k.public_key())
         .serial_number(x509.random_serial_number())
         .not_valid_before(now - datetime.timedelta(days=1))
         .not_valid_after(now + datetime.timedelta(days=825))
         .add_extension(x509.SubjectAlternativeName(
             [x509.IPAddress(ipaddress.ip_address(ip)), x509.DNSName("localhost")]), critical=False)
         .sign(k, hashes.SHA256()))
    with open(cert, "wb") as f:
        f.write(c.public_bytes(serialization.Encoding.PEM))
    with open(key, "wb") as f:
        f.write(k.private_bytes(serialization.Encoding.PEM,
                                serialization.PrivateFormat.TraditionalOpenSSL,
                                serialization.NoEncryption()))


def make_cert(ip):
    d = os.path.join(bpy.utils.user_resource("CONFIG", create=True), "face_tracker_cert")
    os.makedirs(d, exist_ok=True)
    cert, key, ipf = (os.path.join(d, "cert.pem"), os.path.join(d, "key.pem"),
                      os.path.join(d, "ip.txt"))
    if os.path.exists(cert) and os.path.exists(key) and os.path.exists(ipf):
        with open(ipf) as fh:
            if fh.read() == ip:
                return cert, key
    try:
        make_cert_py(ip, cert, key)
        with open(ipf, "w") as fh:
            fh.write(ip)
        return cert, key
    except Exception as e:      # sin la libreria cryptography: se intenta con OpenSSL
        _net_log("certificado (python): %s" % type(e).__name__)
    exe = find_openssl()
    if not exe:
        return None
    flags = 0x08000000 if os.name == "nt" else 0
    subprocess.run([exe, "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                    "-keyout", key, "-out", cert, "-days", "825",
                    "-subj", "/CN=face-tracker",
                    "-addext", "subjectAltName=IP:%s,DNS:localhost" % ip],
                   check=True, capture_output=True, timeout=60, creationflags=flags)
    with open(ipf, "w") as fh:
        fh.write(ip)
    return cert, key


AUDIO_TMP_MAX = 500 * 1024 * 1024     # tope de audio temporal en disco
AUDIO_TMP_AGE = 24 * 3600             # el audio temporal de sesiones anteriores se borra tras un dia


def audio_tmp_dir():
    d = os.path.join(tempfile.gettempdir(), "face_tracker_audio")
    os.makedirs(d, exist_ok=True)
    return d


def _rm(fp):
    try:
        os.remove(fp)
    except OSError:
        pass


def _dir_size(d):
    total = 0
    try:
        for e in os.scandir(d):
            if e.is_file():
                total += e.stat().st_size
    except OSError:
        pass
    return total


def purge_audio_tmp():
    # Audio temporal viejo (de sesiones que se cerraron sin guardar): se borra al iniciar el servidor.
    now = time.time()
    try:
        for e in os.scandir(audio_tmp_dir()):
            if e.is_file() and now - e.stat().st_mtime > AUDIO_TMP_AGE:
                _rm(e.path)
    except OSError:
        pass


def start_servers():
    purge_audio_tmp()
    ip = local_ip()
    _info["ip"] = ip
    s1 = QuietServer(("0.0.0.0", HTTP_PORT), Handler)
    _servers.append(s1)
    threading.Thread(target=s1.serve_forever, daemon=True).start()
    _info["https"] = False
    _info["phone_url"] = "http://%s:%d/" % (ip, HTTP_PORT)
    _info["note"] = "No se pudo crear el certificado HTTPS, y sin el la camara del celular no funciona."
    try:
        pair = make_cert(ip)
        if pair:
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.load_cert_chain(pair[0], pair[1])
            s2 = QuietServer(("0.0.0.0", HTTPS_PORT), Handler)
            try:
                s2.socket = ctx.wrap_socket(s2.socket, server_side=True, do_handshake_on_connect=False)
            except Exception:
                s2.server_close()
                raise
            _servers.append(s2)
            threading.Thread(target=s2.serve_forever, daemon=True).start()
            _info["https"] = True
            _info["phone_url"] = "https://%s:%d/" % (ip, HTTPS_PORT)
            _info["note"] = ("El navegador dira que la conexion no es privada: "
                             "pulsa Avanzado y Continuar. Es tu propia PC.")
    except Exception as e:
        _info["note"] += " (Error HTTPS: %s)" % e


def stop_servers():
    while _servers:
        s = _servers.pop()
        try:
            s.shutdown()
            s.server_close()
        except OSError as e:
            _net_log("cerrar servidor: %s" % e)
    # Tambien se cierran las conexiones abiertas: asi la pagina se entera de que el servidor se detuvo
    # (y se reconecta sola cuando vuelva), en vez de seguir enviando a un servidor apagado.
    with _conns_lock:
        conns = list(_conns)
        _conns.clear()
    for c in conns:
        try:
            c.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            c.close()
        except OSError:
            pass


# ------------------------------------------------------- mapeo automatico por modelo
ARKIT_CORE = ("eyeBlinkLeft", "eyeBlinkRight", "eyeWideLeft", "eyeWideRight", "browOuterUpLeft", "browOuterUpRight",
              "browDownLeft", "browDownRight", "browInnerUp", "jawOpen", "mouthFunnel", "mouthPucker",
              "mouthSmileLeft", "mouthSmileRight", "mouthFrownLeft", "mouthFrownRight", "mouthLeft", "mouthRight",
              "mouthStretchLeft", "mouthStretchRight", "mouthUpperUpLeft", "mouthUpperUpRight")
ARKIT_REST = ("eyeLookDownLeft", "eyeLookDownRight", "eyeLookInLeft", "eyeLookInRight", "eyeLookOutLeft",
              "eyeLookOutRight", "eyeLookUpLeft", "eyeLookUpRight", "eyeSquintLeft", "eyeSquintRight",
              "jawForward", "jawLeft", "jawRight", "mouthClose", "mouthDimpleLeft", "mouthDimpleRight",
              "mouthLowerDownLeft", "mouthLowerDownRight", "mouthPressLeft", "mouthPressRight",
              "mouthRollLower", "mouthRollUpper", "mouthShrugLower", "mouthShrugUpper", "noseSneerLeft",
              "noseSneerRight", "cheekPuff", "cheekSquintLeft", "cheekSquintRight", "tongueOut")
ARKIT = ARKIT_CORE + ARKIT_REST

# Alias ya normalizados (minusculas, sin separadores). Se prueba en este orden.
_BLINK = "まばたき blink fcleyeclose faceyeclose eyeclose eyeclosed"
EXTRA = {
    "eyeBlinkLeft": "faceyelwink fcleyeclosel blinkl blinkleft winkl ウィンク eyecloseleft eyeclosedleft " + _BLINK,
    "eyeBlinkRight": "faceyerwink fcleyecloser blinkr blinkright winkr ウィンク右 eyecloseright eyeclosedright " + _BLINK,
    "eyeWideLeft": "faceyelopen eyewidel fcleyesurprised びっくり surprised eyeopenl",
    "eyeWideRight": "faceyeropen eyewider fcleyesurprised びっくり surprised eyeopenr",
    "browOuterUpLeft": "facebrlup browupl fclbrwsurprised 上 browup",
    "browOuterUpRight": "facebrrup browupr fclbrwsurprised 上 browup",
    "browDownLeft": "facebrdown browdownl fclbrwangry 怒り 下 browdown",
    "browDownRight": "facebrdown browdownr fclbrwangry 怒り 下 browdown",
    "browInnerUp": "facebrsad fclbrwsorrow 困る browsorrow",
    "jawOpen": "facmthaa1 facmthaa fclmtha mthaa1 a aa あ vrma mouthopen mthopen",
    "mouthFunnel": "facmthoo fclmtho mthoo o oh お vrmo",
    "mouthPucker": "facmthuu fclmthu mthuu u ou う vrmu",
    "mouthSmileLeft": "facmthlup fclmthjoy joy fun fclmthfun vrmjoy 笑い にやり smile happy mouthjoy mthsmile",
    "mouthSmileRight": "facmthrup fclmthjoy joy fun fclmthfun vrmjoy 笑い にやり smile happy mouthjoy mthsmile",
    "mouthFrownLeft": "facmthldown fclmthsorrow sorrow vrmsorrow ▲ frown mouthsad",
    "mouthFrownRight": "facmthrdown fclmthsorrow sorrow vrmsorrow ▲ frown mouthsad",
    "mouthLeft": "facmthleft",
    "mouthRight": "facmthright",
    "mouthStretchLeft": "facmthee fclmthe mthee e え vrme ee",
    "mouthStretchRight": "facmthee fclmthe mthee e え vrme ee",
    "mouthUpperUpLeft": "facmthup fclmthup mthup",
    "mouthUpperUpRight": "facmthup fclmthup mthup",
}


def nk(s):
    s = unicodedata.normalize("NFKC", s).lower()
    return re.sub(r"[\s_\-.:|/]+", "", s)


def _variants(g):
    out = [nk(g)]
    for suf, short in (("Left", "l"), ("Right", "r")):
        if g.endswith(suf):
            base = nk(g[:-len(suf)])
            out += [base + short, short + base]
    return out


def auto_keys_from_names(names):
    # names: lista de nombres de shape keys (sin Basis). Devuelve gesto -> nombre real.
    table = {}
    for n in names:
        table.setdefault(nk(n), n)
    res = {}
    for g in ARKIT:
        cands = _variants(g) + [nk(x) for x in EXTRA.get(g, "").split()]
        found = None
        for c in cands:
            if c in table:
                found = table[c]
                break
            if len(c) >= 6:
                for k, real in table.items():
                    if k.endswith(c) and len(k) - len(c) <= 14:
                        found = real
                        break
                if found:
                    break
        if found:
            res[g] = found
    return res


def auto_keys(obj):
    sk = obj.data.shape_keys
    if not sk:
        return {}
    return auto_keys_from_names([kb.name for kb in list(sk.key_blocks)[1:]])


# ------------------------------------------------------------------ huesos
NOISE = {"mixamorig", "bip001", "bip01", "bip", "j", "c", "def", "armature", "skel", "jnt", "joint", "bone",
         "cc", "valvebiped"}
EXCL = {"ik", "pole", "twist", "roll", "ctrl", "ctl", "control", "helper", "dummy", "nub", "end", "tip",
        "target", "org", "mch", "tweak", "fk"}
CENTER = ("Hips", "Spine", "Spine1", "Spine2", "Neck", "Head")
SIDED = ("Clavicle", "UpperArm", "Forearm", "Hand", "Thigh", "Calf", "Foot", "Toe", "Eye")
FINGERS = ("Thumb", "Index", "Middle", "Ring", "Little")
BASES = {
    "hips": "Hips", "pelvis": "Hips", "hip": "Hips", "下半身": "Hips", "lowerbody": "Hips",
    "spine": "Spine", "spine0": "Spine", "abdomen": "Spine", "上半身": "Spine", "upperbody": "Spine",
    "spine1": "Spine1", "chest": "Spine1", "chest1": "Spine1", "上半身2": "Spine1", "upperbody2": "Spine1",
    "spine2": "Spine2", "upperchest": "Spine2", "chest2": "Spine2", "上半身3": "Spine2", "upperbody3": "Spine2",
    "neck": "Neck", "neck1": "Neck", "neck0": "Neck", "首": "Neck",
    "head": "Head", "頭": "Head",
    "clavicle": "Clavicle", "shoulder": "Clavicle", "collar": "Clavicle", "肩": "Clavicle",
    "upperarm": "UpperArm", "arm": "UpperArm", "uparm": "UpperArm", "腕": "UpperArm",
    "forearm": "Forearm", "lowerarm": "Forearm", "lowarm": "Forearm", "elbow": "Forearm", "ひじ": "Forearm",
    "hand": "Hand", "wrist": "Hand", "手首": "Hand",
    "thigh": "Thigh", "upleg": "Thigh", "upperleg": "Thigh", "足": "Thigh",
    "calf": "Calf", "shin": "Calf", "lowerleg": "Calf", "knee": "Calf", "ひざ": "Calf",
    "leg": "Leg?",
    "foot": "Foot", "ankle": "Foot", "足首": "Foot",
    "toe": "Toe", "toes": "Toe", "toebase": "Toe", "toe0": "Toe", "つま先": "Toe", "ball": "Toe",
    "eye": "Eye", "eyeball": "Eye", "adjfaceeye": "Eye", "faceeye": "Eye", "目": "Eye",
}
RIGIFY = {"spine": "Hips", "spine001": "Spine", "spine002": "Spine1", "spine003": "Spine2",
          "spine004": "Neck", "spine005": "Neck", "spine006": "Head"}
_FING_RE = re.compile(r"^(?:hand|f|finger)?(thumb|index|middle|ring|pinky|pinkie|little)"
                      r"(?:proximal|intermediate|distal|metacarpal|tip|\d+)*$")
_FING_JP = {"親指": "Thumb", "人指": "Index", "中指": "Middle", "薬指": "Ring", "小指": "Little"}


def _split(name):
    s = unicodedata.normalize("NFKC", name)
    side = None
    if "左" in s:
        side, s = "L", s.replace("左", "")
    elif "右" in s:
        side, s = "R", s.replace("右", "")
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", s)
    toks = [t.lower() for t in re.split(r"[^0-9A-Za-z\u3040-\u30ff\u3400-\u9fff]+", s) if t]
    out = []
    for t in toks:
        if t in ("l", "left"):
            side = side or "L"
        elif t in ("r", "right"):
            side = side or "R"
        else:
            out.append(t)
    return side, out


def finger_of(base):
    m = re.fullmatch(r"finger(\d)\d?", base)
    if m and int(m.group(1)) <= 4:
        return FINGERS[int(m.group(1))]
    m = _FING_RE.match(base)
    if m:
        return {"pinky": "Little", "pinkie": "Little"}.get(m.group(1), m.group(1).capitalize())
    for jp, fn in _FING_JP.items():
        if base.startswith(jp):
            return fn
    return None


def classify(infos):
    # infos: lista de dict(name, depth, deform). Devuelve rol -> nombre de hueso.
    parsed, rigify = [], False
    for it in infos:
        side, toks = _split(it["name"])
        if any(t in EXCL for t in toks) or any(re.search(r"[^a-z]ik$", t) for t in toks):
            continue
        toks = [t for t in toks if t not in NOISE]
        base = "".join(toks)
        if not base:
            continue
        if base == "spine001":
            rigify = True
        parsed.append((it, side, base))
    best, legs, knees, fing = {}, {}, set(), {}

    def offer(role, it):
        key = (not it["deform"], it["depth"], len(it["name"]))
        cur = best.get(role)
        if cur is None or key < cur[0]:
            best[role] = (key, it["name"])

    for it, side, base in parsed:
        fg = finger_of(base)
        if fg:
            if side:
                fing.setdefault((side, fg), []).append(it)
            continue
        role = (RIGIFY.get(base) if rigify else None) or BASES.get(base)
        if not role:
            continue
        if role == "Leg?":
            if side:
                legs.setdefault(side, []).append(it)
            continue
        if base in ("knee", "ひざ") and side:
            knees.add(side)
        if role in CENTER:
            offer(role, it)
        elif side:
            offer("%s.%s" % (side, role), it)
    for side, items in legs.items():
        role = "Thigh" if side in knees else "Calf"
        for it in items:
            offer("%s.%s" % (side, role), it)
    for (side, fg), items in fing.items():
        items.sort(key=lambda i: (i["depth"], i["name"]))
        for i, it in enumerate(items[:3]):
            best["%s.%s%d" % (side, fg, i + 1)] = ((0,), it["name"])
    return {role: v[1] for role, v in best.items()}


def all_roles():
    roles = list(CENTER)
    for s in ("L", "R"):
        roles += ["%s.%s" % (s, r) for r in SIDED]
    for s in ("L", "R"):
        roles += ["%s.%s%d" % (s, f, i) for f in FINGERS for i in (1, 2, 3)]
    return roles


ROLE_ES = {"Hips": "Cadera", "Spine": "Columna 1", "Spine1": "Columna 2", "Spine2": "Columna 3",
           "Neck": "Cuello", "Head": "Cabeza", "Clavicle": "Clavicula", "UpperArm": "Brazo",
           "Forearm": "Antebrazo", "Hand": "Mano", "Thigh": "Muslo", "Calf": "Pantorrilla", "Foot": "Pie",
           "Toe": "Dedo del pie", "Thumb": "Pulgar", "Index": "Indice", "Middle": "Medio", "Ring": "Anular",
           "Little": "Menique", "Eye": "Ojo"}


def role_label(role):
    if "." not in role:
        return ROLE_ES.get(role, role)
    side, r = role.split(".")
    name, num = (r[:-1], r[-1]) if r[-1].isdigit() else (r, "")
    return "%s %s%s" % (ROLE_ES.get(name, name), "izq" if side == "L" else "der", (" " + num) if num else "")


def auto_bones(arm):
    infos = []
    for b in arm.data.bones:
        d, p_ = 0, b.parent
        while p_:
            d += 1
            p_ = p_.parent
        infos.append({"name": b.name, "depth": d, "deform": b.use_deform})
    return classify(infos)


# -------------------------------------------------- mapeo guardado en cada objeto
_caches = {"k": {}, "b": {}, "target": None, "retry": 0.0, "arm": None, "arm_retry": 0.0, "body": {}}


def _invalidate(self=None, context=None):
    _caches["k"].clear()
    _caches["b"].clear()
    _caches["body"].clear()
    _caches["arm"] = None
    _caches["arm_retry"] = 0.0


class FTA_MapItem(bpy.types.PropertyGroup):
    target: StringProperty(name="Destino", update=_invalidate)


PAIR_BASES = sorted({g[:-4] for g in ARKIT if g.endswith("Left")})
VISEMES = ("vAA", "vIH", "vOU", "vEE", "vOH", "vPP", "vFF", "vTH", "vDD", "vCH", "vSS", "vRR")
COMPOSITES = (tuple(b + "Any" for b in PAIR_BASES) + ("smileOpen", "funnelPucker", "lookLeft", "lookRight") + VISEMES
              + tuple(b + "Both" for b in PAIR_BASES) + tuple(b + "LeftOnly" for b in PAIR_BASES)
              + tuple(b + "RightOnly" for b in PAIR_BASES))
SOURCES = ARKIT + COMPOSITES
SRC_ITEMS = [("NONE", "(ninguno)", "Esta shape key no se mueve")] + [(s, s, "") for s in SOURCES]


def src_value(src, v):
    # Valor de un gesto, o de una combinacion (XAny = el mayor de Left/Right).
    if src in v:
        return v[src]
    if src.endswith("Any"):
        b = src[:-3]
        return max(v.get(b + "Left", 0.0), v.get(b + "Right", 0.0))
    if src.endswith("Both"):
        # parte comun de los dos lados (para la key "de los dos ojos" cuando tambien hay keys por lado)
        b = src[:-4]
        return min(v.get(b + "Left", 0.0), v.get(b + "Right", 0.0))
    if src.endswith("LeftOnly") or src.endswith("RightOnly"):
        # lo que un lado tiene DE MAS sobre el otro: sumado a "Both" da exactamente ese lado, sin duplicar
        left = src.endswith("LeftOnly")
        b = src[:-8] if left else src[:-9]
        lv, rv = v.get(b + "Left", 0.0), v.get(b + "Right", 0.0)
        return max(0.0, (lv - rv) if left else (rv - lv))
    if src == "smileOpen":
        return min(max(v.get("mouthSmileLeft", 0.0), v.get("mouthSmileRight", 0.0)), v.get("jawOpen", 0.0))
    if src == "funnelPucker":
        return max(v.get("mouthFunnel", 0.0), v.get("mouthPucker", 0.0))
    if src == "lookLeft":
        return (v.get("eyeLookOutLeft", 0.0) + v.get("eyeLookInRight", 0.0)) * 0.5
    if src == "lookRight":
        return (v.get("eyeLookInLeft", 0.0) + v.get("eyeLookOutRight", 0.0)) * 0.5
    if src in VISEMES:
        return viseme(src, v)
    return 0.0


def _c01(x):
    return 0.0 if x < 0.0 else (1.0 if x > 1.0 else x)


def viseme(src, v):
    # Visemas (lip-sync) reconstruidos a partir de los 52 gestos que ve la camara.
    g = v.get
    jaw, fun, puc = g("jawOpen", 0.0), g("mouthFunnel", 0.0), g("mouthPucker", 0.0)
    st = max(g("mouthStretchLeft", 0.0), g("mouthStretchRight", 0.0))
    sm = max(g("mouthSmileLeft", 0.0), g("mouthSmileRight", 0.0))
    press = max(g("mouthPressLeft", 0.0), g("mouthPressRight", 0.0))
    if src == "vAA":
        return _c01(jaw * 1.4) * (1.0 - 0.8 * max(fun, puc))
    if src == "vOH":
        return _c01(fun * 1.5) * _c01(0.3 + jaw * 2.0)
    if src == "vOU":
        return _c01(puc * 1.4) * (1.0 - 0.5 * _c01(jaw * 2.0))
    if src == "vEE":
        return _c01(max(st * 1.6, sm * 0.8)) * (1.0 - 0.6 * _c01(jaw * 1.5))
    if src == "vIH":
        return _c01(max(st, sm * 0.6) * 1.4) * _c01(jaw * 3.0) * (1.0 - fun)
    if src == "vPP":
        return _c01(max(g("mouthClose", 0.0) * 1.5, press * 1.5,
                        (g("mouthRollUpper", 0.0) + g("mouthRollLower", 0.0)) * 0.8))
    if src == "vFF":
        up = max(g("mouthUpperUpLeft", 0.0), g("mouthUpperUpRight", 0.0))
        return _c01(g("mouthRollLower", 0.0) * 1.6 + up * 0.3) * (1.0 - _c01(jaw * 1.5))
    if src == "vTH":
        return g("tongueOut", 0.0)
    if src == "vDD":
        x = _c01(jaw * 2.5)  # pico con la boca entreabierta (jaw ~0.2)
        return _c01(4.0 * x * (1.0 - x)) * (1.0 - max(fun, puc))
    if src == "vCH":
        return _c01(fun * 0.8 + st * 0.6) * (1.0 - _c01(jaw * 1.5))
    if src == "vSS":
        return _c01(st * 1.5) * (1.0 - _c01(jaw * 2.0))
    if src == "vRR":
        return _c01(puc * 0.8) * _c01(jaw * 2.5)
    return 0.0


# Shape keys que no son ARKit: (gesto, desde, hasta, fuerza). Estilo Unity-chan (Fac_*).
NAMED = {
    "faceyeclose": ("eyeBlinkBoth", 0.0, 1.0, 1.0),
    "faceyehalfclose": ("eyeSquintAny", 0.0, 1.0, 1.0),
    "faceyeangry": ("browDownAny", 0.4, 1.0, 1.0),
    "faceyesad": ("browInnerUp", 0.4, 1.0, 1.0),
    "faceyelowlidup": ("cheekSquintAny", 0.0, 1.0, 1.0),
    "faceyemiddown": ("eyeLookDownAny", 0.0, 1.0, 1.0),
    "faceyemidup": ("eyeLookUpAny", 0.0, 1.0, 1.0),
    "facebrangry": ("browDownAny", 0.5, 1.0, 1.0),
    "facmthaa2": ("jawOpen", 0.35, 1.0, 0.6),
    "facmthaashout": ("jawOpen", 0.7, 1.0, 0.8),
    "facmthaatalk": ("jawOpen", 0.0, 1.0, 0.4),
    "facmthdown": ("mouthFrownAny", 0.0, 1.0, 1.0),
    "facmthii": ("mouthSmileAny", 0.5, 1.0, 1.0),
    "facmthlin": ("mouthPressLeft", 0.0, 1.0, 1.0),
    "facmthrin": ("mouthPressRight", 0.0, 1.0, 1.0),
    "facmthlout": ("mouthStretchLeft", 0.0, 1.0, 1.0),
    "facmthrout": ("mouthStretchRight", 0.0, 1.0, 1.0),
    "facmthlaugh1": ("smileOpen", 0.2, 1.0, 1.0),
    "facmthlaugh2": ("smileOpen", 0.6, 1.0, 1.0),
    "facmthtriangle": ("mouthFrownAny", 0.5, 1.0, 1.0),
    "facmthuuoo": ("funnelPucker", 0.0, 1.0, 1.0),
}


# ---------------------------------------------------------- reconocimiento por palabras
# Entiende nombres de cualquier convencion (CC3/CC4, VRoid/VRM, Ready Player Me, Daz, Fuse/Mixamo,
# MMD, Unity-chan...) partiendolos en palabras: lado (L/R), parte de la cara y accion.
_TK_NOISE = {"blendshape", "blendshapes", "bs", "facs", "jnt", "ctrl", "ectrl", "shape", "shapes", "key", "keys",
             "fcl", "all", "face", "head", "body", "morph", "exp", "expression", "sk", "div", "mesh", "geo",
             "f00", "cc", "base", "fix", "corrective"}
_TK_SKIP = {"hide", "iris", "highlight", "ha", "fung", "neutral", "natural", "ear", "nostril", "dilate", "teeth",
            "suck", "backward", "back", "hair", "breast", "chest", "tears", "blush", "eyelash", "eyelashes",
            "fun", "sharp"}
_TK_SYN = {
    "eyes": "eye", "eyelid": "eye", "lid": "eye", "lids": "eye",
    "blinks": "blink", "closed": "close", "shut": "close", "closes": "close",
    "widen": "wide", "squeeze": "squint", "squinting": "squint",
    "brows": "brow", "eyebrow": "brow", "eyebrows": "brow", "brw": "brow",
    "mth": "mouth", "lips": "lip",
    "raise": "up", "raised": "up", "raiser": "up", "drop": "down", "lowered": "down",
    "smiling": "smile", "joy": "smile", "happy": "smile", "grin": "smile",
    "sorrow": "sad", "kiss": "pucker", "whistle": "pucker", "narrow": "pucker",
    "tight": "press", "tighten": "press", "compress": "press",
    "scrunch": "sneer", "wrinkle": "sneer", "blow": "puff",
    "foreward": "forward", "fwd": "forward", "anger": "angry", "mad": "angry",
    "surprise": "surprised", "shock": "surprised", "relaxed": "fun", "relax": "fun",
    "inner": "in", "outer": "out", "midmouth": "mouthside",
}
_VIS = {"aa": "vAA", "a": "vAA", "ah": "vAA", "ih": "vIH", "i": "vIH", "u": "vOU", "ou": "vOU", "ow": "vOU",
        "oo": "vOU", "e": "vEE", "ee": "vEE", "eh": "vEE", "o": "vOH", "oh": "vOH", "pp": "vPP", "p": "vPP",
        "m": "vPP", "b": "vPP", "explosive": "vPP", "ff": "vFF", "f": "vFF", "th": "vTH", "dd": "vDD",
        "d": "vDD", "ch": "vCH", "sh": "vCH", "affricate": "vCH", "ss": "vSS", "s": "vSS", "rr": "vRR", "r": "vRR"}
# MMD y otros nombres japoneses (nombre completo normalizado).
_TK_JP = {
    # Ojos (una sola key "principal" por gesto para que no se sumen formas parecidas)
    "まばたき": ("eyeBlinkBoth", 0.0, 1.0, 1.0), "ウィンク": ("eyeBlinkLeft", 0.0, 1.0, 1.0),
    "ウィンク右": ("eyeBlinkRight", 0.0, 1.0, 1.0), "笑い": ("cheekSquintAny", 0.0, 1.0, 1.0),
    "ウィンク2": ("cheekSquintLeft", 0.0, 1.0, 1.0), "ウィンク2右": ("cheekSquintRight", 0.0, 1.0, 1.0),
    "びっくり": ("eyeWideAny", 0.0, 1.0, 1.0), "じと目": ("eyeSquintAny", 0.0, 1.0, 1.0),
    # Cejas: 上/下 son movimiento puro; 怒り/困る aportan la emocion.
    "上": ("browOuterUpAny", 0.0, 1.0, 1.0), "下": ("browDownAny", 0.0, 1.0, 1.0),
    "困る": ("browInnerUp", 0.0, 1.0, 1.0), "怒り": ("browDownAny", 0.5, 1.0, 0.6),
    "怪訝": ("browOuterUpAny", 0.0, 1.0, 1.0),
    # Boca
    "あ": ("vAA", 0.0, 1.0, 1.0), "い": ("vIH", 0.0, 1.0, 1.0), "う": ("vOU", 0.0, 1.0, 1.0),
    "え": ("vEE", 0.0, 1.0, 1.0), "お": ("vOH", 0.0, 1.0, 1.0), "あ2": ("jawOpen", 0.5, 1.0, 1.0),
    "ん": ("vPP", 0.0, 1.0, 1.0), "▲": None, "∧": None, "□": None, "ω": ("mouthPucker", 0.0, 1.0, 1.0), "ω□": None,
    "ワ": ("smileOpen", 0.0, 1.0, 1.0), "にやり": None,
    "ぺろっ": ("tongueOut", 0.0, 1.0, 1.0), "口角上げ": ("mouthSmileAny", 0.0, 1.0, 1.0),
    "口角下げ": ("mouthFrownAny", 0.0, 1.0, 1.0), "口横広げ": ("mouthStretchAny", 0.0, 1.0, 1.0),
    "口横狭め": ("mouthPucker", 0.0, 1.0, 0.6), "口右": ("mouthRight", 0.0, 1.0, 1.0),
    "口左": ("mouthLeft", 0.0, 1.0, 1.0), "鼻上": ("noseSneerAny", 0.0, 1.0, 1.0),
    # Formas especiales: no se mueven con la camara (se suman mal con el parpadeo o las cejas).
    "はぅ": None, "はう": None, "なごみ": None, "にこり": None, "真面目": None, "瞳小": None,
    "照れ": None, "眼睛": None, "はちゅ目": None, "星目": None, "はぁと": None, "笑い目": None,
}


# VRoid trae varias keys de emocion que mueven lo mismo: se deja una por gesto para que no se sumen.
_TK_VROID = {
    "fclbrwjoy": None, "fcleyesorrow": None, "fcleyespread": None, "fclmthjoy": ("smileOpen", 0.0, 1.0, 1.0),
    "fclmthangry": None, "fclmthsorrow": None, "fclmthsurprised": None, "fclmthlarge": None,
    "fclmthsmall": None, "fclmthneutral": None, "fcleyenatural": None,
    "fclmthup": ("mouthSmileAny", 0.0, 1.0, 0.6), "fclmthdown": ("mouthFrownAny", 0.0, 1.0, 1.0),
}


def _tokens(name):
    s = unicodedata.normalize("NFKC", name)
    if "." in s:
        a_, b_ = s.rsplit(".", 1)
        if len(a_) >= 4 and len(b_) >= 3:
            s = b_                                   # "blendShape1.eyeBlinkLeft", "Face.M_F00..."
    s = re.sub(r"^M_F\d\d_\d+_\d+_", "", s)            # prefijo de VRoid
    s = re.sub(r"^e?CTRL", "ctrl_", s)
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", s)
    s = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1 \2", s)
    s = re.sub(r"([A-Za-z])(\d)", r"\1 \2", s)
    raw = [t.lower() for t in re.split(r"[^0-9A-Za-z]+", s) if t]
    sides, words = [], []
    for t in raw:
        if t in ("l", "left", "lf", "lft"):
            sides.append("L")
            words.append("@side")
        elif t in ("r", "right", "rt", "rgt"):
            sides.append("R")
            words.append("@side")
        elif t.isdigit() or t in _TK_NOISE:
            continue
        else:
            words.append(_TK_SYN.get(t, t))
    return raw, words, sides


def _side_src(src, sd):
    # "browDownAny" + L -> "browDownLeft"; gestos sin lado (browInnerUp...) -> None
    suf = "Left" if sd == "L" else "Right"
    if src.endswith("Any"):
        return src[:-3] + suf
    if src.endswith("Both"):
        return src[:-4] + suf
    if src in ("mouthLeft", "mouthRight", "jawLeft", "jawRight"):
        return None
    return None


def _sided(base, side, any_ok=True, unsided=None):
    if side:
        return base + ("Left" if side == "L" else "Right")
    if unsided:
        return unsided
    return base + "Any" if any_ok else None


def token_rule(name):
    # nombre -> (gesto, desde, hasta, fuerza) o None
    n0 = nk(name)
    for suf, val in _TK_VROID.items():
        if n0.endswith(suf):
            return val
    j = _TK_JP.get(n0, False)
    if j is not False:
        return j
    # Variantes de un lado en japones: "真面目L", "右口角上げ", "怪訝右"...
    for pat, sd in ((r"^(.+?)[l左]$", "L"), (r"^(.+?)[r右]$", "R"), (r"^左(.+)$", "L"), (r"^右(.+)$", "R")):
        mm = re.match(pat, n0)
        if mm and _TK_JP.get(mm.group(1)):
            g = _TK_JP[mm.group(1)]
            sg = _side_src(g[0], sd)
            return (sg,) + tuple(g[1:]) if sg else None
    raw, words, sides = _tokens(name)
    if "fcl" in raw and "all" in raw:
        return None   # VRoid Fcl_ALL_*: expresion completa que ya combinan las keys EYE/MTH/BRW
    W = set(w for w in words if w != "@side")
    if not W and not sides:
        return None
    if W & _TK_SKIP:
        return None
    side = sides[-1] if sides else None
    F = lambda g, lo=0.0, hi=1.0, gain=1.0: (g, lo, hi, gain) if g else None
    if len(raw) == 1:
        # nombres sueltos "up", "down", "left", "right": en MMD/VRChat suelen mover las pupilas
        bare = {"up": "eyeLookUpAny", "down": "eyeLookDownAny", "left": "lookLeft", "right": "lookRight"}
        if raw[0] in bare:
            return F(bare[raw[0]])

    # --- visemas (lip-sync)
    vis_ctx = bool({"viseme", "v", "mouth"} & W) or len(W) == 1
    rest = W - {"viseme", "v", "mouth"}
    if vis_ctx and len(rest) == 1 and not sides:
        t = next(iter(rest))
        if t in _VIS and (t not in ("e", "a", "i", "o", "u", "m", "b", "p", "f", "d", "k", "n", "s", "r")
                          or {"viseme", "v", "mouth"} & W or len(W) == 1):
            return F(_VIS[t])
    if "v" in W or "viseme" in W:
        if "lip" in W and "open" in W:
            return F("vDD")
        if "open" in W:
            return F("vAA")
        if "wide" in W:
            return F("vEE")
        if "dental" in W:
            return F("vFF")
        if "press" in W and "o" in W:
            return F("vOU")
        if "sil" in W or "press" in W:
            return None

    eye = "eye" in W
    look = "look" in W
    # --- mirada
    if look or (eye and W & {"up", "down"} and not (W & {"close", "blink", "wide", "squint", "smile"})):
        dirs = [w for w in words if w in ("up", "down", "in", "out")]
        if dirs:
            d = {"up": "Up", "down": "Down", "in": "In", "out": "Out"}[dirs[-1]]
            if len(sides) >= 1 and d in ("Up", "Down"):
                return F("eyeLook%s%s" % (d, "Left" if sides[0] == "L" else "Right"))
            if d in ("Up", "Down"):
                return F("eyeLook%sAny" % d)
            return F(_sided("eyeLook" + d, side))
        if look and sides:
            # "Eye_L_Look_R": primer lado = que ojo, ultimo = hacia donde mira
            if len(sides) >= 2:
                e_, d_ = sides[0], sides[-1]
                g = ("eyeLookOut" if e_ == d_ else "eyeLookIn") + ("Left" if e_ == "L" else "Right")
                return F(g)
            return F("lookLeft" if side == "L" else "lookRight")
        return None
    # --- parpados
    if "blink" in W or "wink" in W or (eye and "close" in W):
        return F(_sided("eyeBlink", side, unsided="eyeBlinkBoth"))
    if eye and W & {"wide", "surprised", "spread"}:
        return F(_sided("eyeWide", side))
    if (eye and W & {"squint", "angry", "half"}) or ("squint" in W and not W & {"cheek"}):
        return F(_sided("eyeSquint", side))
    if eye and W & {"smile", "fun"}:
        return F(_sided("cheekSquint", side))
    if eye and "sad" in W:
        return F("browInnerUp", 0.3)
    # --- cejas
    if "brow" in W:
        if "in" in W and "up" in W:
            return F("browInnerUp")
        if W & {"press", "in"} and not W & {"down", "up"}:
            return None   # juntar cejas: parte del ceno, se suma mal con "bajar cejas"
        if W & {"down", "angry", "frown"} or ("out" in W and "lower" in W):
            return F(_sided("browDown", side))
        if "up" in W or "surprised" in W:
            if "in" in W:
                return F("browInnerUp")
            return F(_sided("browOuterUp", side))
        if "sad" in W:
            return F("browInnerUp")
        if W & {"smile", "fun"}:
            return F("browOuterUpAny", 0.0, 1.0, 0.5)
        return None
    # --- mandibula
    if "jaw" in W:
        if W & {"open", "down"}:
            return F("jawOpen")
        if "forward" in W:
            return F("jawForward")
        if side and not (W - {"jaw", "rotate", "y", "z", "move", "shift", "sideways", "side"}):
            return F("jaw" + ("Left" if side == "L" else "Right"))
        return None
    if "tongue" in W:
        if W - {"tongue", "out"}:
            return None
        return F("tongueOut")
    if "cheek" in W:
        if "puff" in W:
            return F("cheekPuff")
        if W & {"squint", "up"}:
            return F(_sided("cheekSquint", side))
        return None
    if W & {"sneer"} or ("nose" in W and W & {"up"}):
        return F(_sided("noseSneer", side))
    if "puff" in W:
        return F("cheekPuff")
    # --- boca
    lip = "lip" in W
    if "smile" in W:
        return F("smileOpen") if "open" in W else F(_sided("mouthSmile", side))
    if "frown" in W or ("mouth" in W and W & {"sad", "angry"}):
        return F(_sided("mouthFrown", side))
    if "pucker" in W:
        return F("mouthPucker")
    if "funnel" in W:
        return F("mouthFunnel")
    if "dimple" in W:
        return F(_sided("mouthDimple", side))
    if "stretch" in W or ("mouth" in W and "wide" in W):
        return F(_sided("mouthStretch", side))
    if "roll" in W or (lip and "in" in W and W & {"upper", "lower"}):
        if "out" in W:
            return None
        return F("mouthRollUpper" if "upper" in W else "mouthRollLower")
    if "shrug" in W:
        return F("mouthShrugUpper" if "upper" in W else "mouthShrugLower")
    if "press" in W:
        return F(_sided("mouthPress", side))
    if "upper" in W and "up" in W:
        return F(_sided("mouthUpperUp", side))
    if "lower" in W and "down" in W:
        return F(_sided("mouthLowerDown", side))
    if ("mouth" in W or lip) and "close" in W:
        return F("mouthClose")
    if "mouthside" in W or ("mouth" in W and side and not (W - {"mouth"})):
        return F("mouth" + ("Left" if side == "L" else "Right")) if side else None
    if "mouth" in W or lip:
        if "open" in W or "large" in W:
            return F("jawOpen", 0.0, 1.0, 1.0 if "open" in W else 0.7)
        if "surprised" in W:
            return F("vOH")
        if "small" in W:
            return F("mouthPucker", 0.0, 1.0, 0.5)
        return None   # "Mouth_Up/Down" mueve toda la boca: no equivale a ningun gesto de la camara
    # --- expresiones de toda la cara (VRM / VRoid ALL_*)
    if W == {"angry"}:
        return F("browDownAny", 0.3)
    if W & {"fun"} and len(W) == 1:
        return F("mouthSmileAny", 0.0, 1.0, 0.7)
    if W == {"sad"}:
        return F("browInnerUp", 0.3)
    if W == {"surprised"}:
        return F("eyeWideAny")
    if W == {"open"}:
        return F("jawOpen")
    return None


def auto_rows(names):
    # names -> {shape key: (gesto, desde, hasta, fuerza)}
    # Orden de confianza: nombre ARKit exacto > tabla Unity-chan > reconocimiento por palabras > alias viejos.
    km = auto_keys_from_names(names)
    exact = {}
    for g in ARKIT:
        vs = set(_variants(g))
        for n in names:
            if nk(n) in vs:
                exact.setdefault(n, g)
    # ARKit "con envoltorio" (facs_bs_EyeBlinkLeft_div2, blendShape1.jawOpen...) tambien cuenta como exacto
    ark_sig = {_sig(g): g for g in ARKIT}
    for n in names:
        if n not in exact:
            g = ark_sig.get(_sig(n))
            if g:
                exact[n] = g
    alias = {}
    for g, k in km.items():
        alias.setdefault(k, g)
    rows = {}
    for k in names:
        if k in exact:
            rows[k] = (exact[k], 0.0, 1.0, 1.0)
            continue
        n = nk(k)
        if n in NAMED:
            rows[k] = NAMED[n]
            continue
        t = token_rule(k)
        if t:
            rows[k] = t
            continue
        if k in alias:
            rows[k] = (alias[k], 0.0, 1.0, 1.0)
    # Si un gesto ya tiene su key ARKit exacta, las demas keys de ese MISMO gesto que vienen de otra
    # familia de nombres (p. ej. eCTRL de Daz junto a FACS) se apagan para no sumar la deformacion.
    exact_src = {v for v in exact.values()}
    for k, v in list(rows.items()):
        if v and k not in exact and v[0] in exact_src:
            del rows[k]
    return split_sides(rows)


def _sig(name):
    s_ = unicodedata.normalize("NFKC", name)
    if "." in s_:
        a_, b_ = s_.rsplit(".", 1)
        if len(a_) >= 4 and len(b_) >= 3:
            s_ = b_
    s_ = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", s_)
    toks = [t.lower() for t in re.split(r"[^0-9A-Za-z]+", s_) if t]
    toks = [{"l": "left", "r": "right"}.get(t, t) for t in toks if not t.isdigit() and t not in _TK_NOISE]
    return " ".join(toks)


def split_sides(rows):
    # Si el modelo tiene a la vez una key "de los dos lados" (まばたき, Fcl_EYE_Close...) y keys por lado
    # (ウィンク / ウィンク右, Fcl_EYE_Close_L/_R...), activarlas todas suma la deformacion (el parpado se
    # cierra dos o tres veces). Se reparte: la de ambos lados recibe la parte comun y las de cada lado
    # solo el exceso de ese lado. El resultado en cada ojo es exactamente el gesto real.
    srcs = {v[0] for v in rows.values() if v}
    for b in PAIR_BASES:
        if b + "Left" not in srcs or b + "Right" not in srcs:
            continue
        both = [k for k, v in rows.items() if v and v[0] in (b + "Any", b + "Both")]
        if not both:
            continue
        for k, v in list(rows.items()):
            if not v:
                continue
            if v[0] in (b + "Any", b + "Both"):
                rows[k] = (b + "Both",) + tuple(v[1:])
            elif v[0] == b + "Left":
                rows[k] = (b + "LeftOnly",) + tuple(v[1:])
            elif v[0] == b + "Right":
                rows[k] = (b + "RightOnly",) + tuple(v[1:])
    return rows


class FTA_KeyRow(bpy.types.PropertyGroup):
    # Una fila por shape key del modelo: que gesto la mueve, cuanto y desde donde.
    src: EnumProperty(name="Gesto", items=SRC_ITEMS, default="NONE", update=_invalidate)
    gain: FloatProperty(name="Fuerza", default=1.0, min=0.0, max=3.0, update=_invalidate)
    lo: FloatProperty(name="Desde", default=0.0, min=0.0, max=1.0, update=_invalidate)
    hi: FloatProperty(name="Hasta", default=1.0, min=0.0, max=1.0, update=_invalidate)


def _add_row(coll, name, spec):
    it = coll.add()
    it.name = name
    if spec:
        it.src, it.lo, it.hi, it.gain = spec[0], spec[1], spec[2], spec[3]
    else:
        it.src = "NONE"


def fill_rows(obj):
    coll = obj.fta_rows
    coll.clear()
    names = [kb.name for kb in list(obj.data.shape_keys.key_blocks)[1:]]
    auto = auto_rows(names)
    for k in names:
        _add_row(coll, k, auto.get(k))
    _invalidate()
    return sum(1 for k in names if k in auto), len(names)


def fill_bones(arm):
    coll = arm.fta_bones
    coll.clear()
    found = auto_bones(arm)
    for r in all_roles():
        it = coll.add()
        it.name = r
        it.target = found.get(r, "")
    _invalidate()
    return len(found)


def rowmap(obj, create=True):
    # Lista de (shape key, gesto, fuerza, desde, hasta) de ESTE modelo.
    if not obj or not obj.data.shape_keys:
        return []
    kb = obj.data.shape_keys.key_blocks
    c = _caches["k"].get(obj.name)
    if c is not None and c[0] == len(kb):
        return c[1]
    if len(obj.fta_rows) == 0:
        if not create:
            return []
        fill_rows(obj)
    elif create and len(obj.fta_rows) != len(kb) - 1:
        # se agregaron shape keys nuevas al modelo: se suman sin tocar lo ya ajustado
        have = {it.name for it in obj.fta_rows}
        missing = [k.name for k in list(kb)[1:] if k.name not in have]
        auto = auto_rows(missing)
        for k in missing:
            _add_row(obj.fta_rows, k, auto.get(k))
    res = [(it.name, it.src, it.gain, it.lo, it.hi) for it in obj.fta_rows if it.src != "NONE" and it.name in kb]
    if create:
        _caches["k"][obj.name] = (len(kb), res)
    return res


def driven_keys(obj, create=True):
    return [r[0] for r in rowmap(obj, create)]


def bmap(arm, create=True):
    # rol -> hueso de ESTE esqueleto
    if not arm:
        return {}
    c = _caches["b"].get(arm.name)
    if c is not None:
        return c
    if len(arm.fta_bones) == 0:
        if not create:
            return {}
        fill_bones(arm)
    elif create:
        # Roles nuevos de esta version (p. ej. los ojos): se agregan sin tocar lo que ya ajustaste.
        have = {it.name for it in arm.fta_bones}
        missing = [r for r in all_roles() if r not in have]
        if missing:
            found = auto_bones(arm)
            for r in missing:
                it = arm.fta_bones.add()
                it.name = r
                it.target = found.get(r, "")
    bones = arm.data.bones
    res = {it.name: it.target for it in arm.fta_bones if it.target and it.target in bones}
    _caches["b"][arm.name] = res
    return res


# --------------------------------------------------------------- propiedades
class FTA_Take(bpy.types.PropertyGroup):
    name: StringProperty(name="Nombre", update=lambda s, c: _take_rename(s, c))
    arm_name: StringProperty()
    arm_action: StringProperty()
    key_actions: StringProperty()
    f0: IntProperty()
    f1: IntProperty()
    t0: FloatProperty()
    audio: StringProperty()
    info: StringProperty()


class FTA_Props(bpy.types.PropertyGroup):
    target: PointerProperty(name="Cara", type=bpy.types.Object,
                            poll=lambda s, o: o.type == "MESH", update=_invalidate)
    gain: FloatProperty(name="Ganancia", default=1.0, min=0.0, max=3.0)
    smoothing: FloatProperty(name="Suavizado extra", default=0.15, min=0.0, max=0.95,
                             description="Suavizado adicional en Blender (el navegador ya filtra el temblor). "
                                         "Es independiente de los fps: se comporta igual a 15 o a 60 fps")
    range_json: StringProperty(name="Rango de expresiones", default="", options={"HIDDEN"})
    use_range: BoolProperty(name="Usar rango de expresiones", default=True,
                            description="Escala cada gesto para que TU maximo (medido con el asistente) llegue "
                                        "al 100 por ciento en el personaje")
    blink_full: FloatProperty(name="Ojo cerrado al", default=0.65, min=0.2, max=1.0, subtype="FACTOR",
                              description="La camara rara vez marca el parpado del todo cerrado. A partir de este valor "
                                          "el ojo del personaje se cierra por completo")
    sync_blink: BoolProperty(name="Sincronizar parpadeo", default=True,
                             description="Si los dos ojos parpadean casi igual se unifican (quita guinos falsos). "
                                         "Un guino real se sigue respetando")
    eye_bones: BoolProperty(name="Mover huesos de los ojos", default=True,
                            description="Gira los huesos de los ojos segun hacia donde miras")
    eye_angle: FloatProperty(name="Giro maximo de ojos", default=0.45, min=0.0, max=1.2, subtype="ANGLE")
    elbow_plane: BoolProperty(name="Orientar codos y rodillas", default=True,
                              description="Gira brazo y muslo para que el codo y la rodilla se doblen en la "
                                          "misma direccion que los tuyos (evita codos torcidos)")
    wrist_pose: BoolProperty(name="Girar munecas sin dedos", default=True,
                             description="Sin Detectar dedos, orienta la mano con los puntos de mano del cuerpo")
    rec_countdown: IntProperty(name="Cuenta regresiva", default=3, min=0, max=10, subtype="TIME_ABSOLUTE",
                               description="Segundos de espera antes de empezar a grabar (0 = al instante)")
    clean_strength: FloatProperty(name="Suavizado", default=1.5, min=0.0, max=8.0,
                                  description="Suavizado de la toma completa, sin retraso (en frames). 0 = no suavizar")
    clean_reduce: FloatProperty(name="Reducir keyframes", default=0.002, min=0.0, max=0.05, precision=4,
                                description="Error permitido al quitar keyframes redundantes (0 = conservar todos)")
    max_fps: IntProperty(name="Limite de fps en Blender", default=30, min=5, max=60,
                         description="Cuantas veces por segundo se actualiza el personaje como maximo")
    auto_throttle: BoolProperty(name="Ajuste automatico", default=True,
                                description="Si tu modelo es pesado, baja solo el ritmo para que Blender no se trabe "
                                            "(deja siempre margen para la interfaz)")
    stability: EnumProperty(name="Estabilidad", default="HIGH", items=[
        ("LOW", "Rapida", "Minimo retraso; deja pasar algo de temblor"),
        ("MED", "Equilibrada", "Buen punto medio para directo"),
        ("HIGH", "Estable", "Quita casi todo el temblor; apenas se nota retraso al moverte rapido"),
        ("CINE", "Cine", "Maxima estabilidad para grabar animacion limpia")])
    all_meshes: BoolProperty(name="Mover todas las mallas", default=True, update=_invalidate,
                             description="Mueve tambien pestanas, cejas, dientes, lengua... (otras mallas del mismo "
                                         "personaje con shape keys), no solo la malla principal")
    key_filter: StringProperty(name="Buscar", default="")
    key_only_mapped: BoolProperty(name="Solo asignadas", default=False)
    contact: BoolProperty(name="Contactos con el cuerpo", default=True,
                          description="Si te tocas la cabeza, la cara, el pecho, los hombros, las rodillas o la otra "
                                      "mano, el personaje toca el mismo sitio de SU cuerpo aunque tenga otras proporciones")
    contact_reach: FloatProperty(name="Alcance del contacto", default=1.0, min=0.3, max=3.0,
                                 description="Desde que distancia una mano empieza a 'pegarse' a la parte del cuerpo "
                                             "mas cercana. Mas alto = contactos mas faciles")
    collision: BoolProperty(name="Colisiones", default=True,
                            description="Las manos y los codos no atraviesan la cabeza, el torso ni las piernas")
    collision_margin: FloatProperty(name="Grosor de colision", default=1.0, min=0.5, max=2.0,
                                    description="Escala el cuerpo de colision medido de la malla (mas alto = mas separacion)")
    floor: BoolProperty(name="Pies sobre el suelo", default=True,
                        description="Si un pie quedaria bajo el suelo al agacharte o inclinarte, sube el cuerpo")
    show_collision: BoolProperty(name="Ver colisiones", default=False,
                                 description="Dibuja en el viewport el cuerpo de colision y el objetivo de cada mano")
    vis_on: FloatProperty(name="Confianza para entrar", default=0.6, min=0.1, max=0.95, subtype="FACTOR",
                          description="Visibilidad necesaria para empezar a seguir una articulacion")
    vis_off: FloatProperty(name="Confianza para salir", default=0.35, min=0.05, max=0.9, subtype="FACTOR",
                           description="Una articulacion que ya se sigue solo se suelta por debajo de este valor "
                                       "(evita el parpadeo de miembros en el borde de la imagen)")
    mirror: BoolProperty(name="Espejo izq/der", default=True)
    use_hands: BoolProperty(name="Detectar dedos", default=False)
    flip_hands: BoolProperty(name="Invertir manos izq/der", default=False,
                             description="Activa esto si tu mano izquierda mueve la mano equivocada")
    mode: EnumProperty(name="Seguir", default="FACE", items=[
        ("FACE", "Rostro", "Solo cara y cuello"),
        ("BODY", "Cuerpo", "Brazos, torso y piernas"),
        ("BOTH", "Los dos", "Rostro y cuerpo a la vez")])
    flip_depth: BoolProperty(name="Invertir profundidad", default=False,
                             description="Activa esto si al estirar el brazo hacia la camara el personaje lo lleva hacia atras")
    armature: PointerProperty(name="Armature", type=bpy.types.Object,
                              poll=lambda s, o: o.type == "ARMATURE", update=_invalidate)
    head_rot: BoolProperty(name="Rotar cabeza", default=True)
    head_pos: BoolProperty(name="Mover posicion", default=True)
    rot_gain: FloatProperty(name="Fuerza rotacion", default=1.0, min=0.0, max=3.0)
    pos_gain: FloatProperty(name="Fuerza posicion", default=0.7, min=0.0, max=5.0)
    neck_share: FloatProperty(name="Parte del cuello", default=0.4, min=0.0, max=1.0)
    hip_rot: BoolProperty(name="Girar cadera", default=True,
                          description="La cadera gira con la tuya (solo si la camara la ve)")
    hip_move: BoolProperty(name="Mover cuerpo (cadera)", default=True,
                           description="El cuerpo se desplaza cuando te agachas o te mueves de lado")
    hip_gain: FloatProperty(name="Fuerza desplazamiento", default=1.0, min=0.0, max=3.0)
    root_mode: EnumProperty(name="Desplazamiento", default="WALK", items=[
        ("WALK", "Caminar por la habitacion", "Posicion real en 3D (tambien acercarte y alejarte de la camara), "
                                               "con el suelo analizado y los pies anclados"),
        ("SHIFT", "Solo desplazamiento corto", "Sigue los hombros en la imagen: moverte de lado y agacharte")])
    walk_scale: FloatProperty(name="Escala de pasos", default=1.0, min=0.1, max=5.0,
                              description="1 = tus pasos se convierten a la zancada del personaje. Sube o baja "
                                          "para que recorra mas o menos espacio")
    walk_vertical: BoolProperty(name="Altura (agacharse/saltar)", default=True,
                                description="El cuerpo sube y baja cuando te agachas o saltas")
    foot_lock: BoolProperty(name="Anclar pies al suelo", default=True,
                            description="Mientras un pie apoya, queda fijo en el suelo (evita que patine)")
    cam_fov: FloatProperty(name="Campo de vision de la camara", default=math.radians(65), min=math.radians(30),
                           max=math.radians(120), subtype="ANGLE",
                           description="Angulo horizontal de tu camara. Webcam tipica 60-70, celular 70-80. "
                                       "Afecta a la distancia que se calcula al acercarte/alejarte")


# --------------------------------------------------------------- objetivo
def find_target(p):
    if p.target:
        return p.target
    n = _caches["target"]
    o = bpy.data.objects.get(n) if n else None
    if o and o.type == "MESH" and o.data.shape_keys:
        return o
    if time.time() < _caches["retry"]:
        return None
    best, best_n = None, 0
    for o in bpy.data.objects:
        if o.type == "MESH" and o.data.shape_keys:
            cnt = _auto_count(o)
            if cnt > best_n:
                best, best_n = o, cnt
    _caches["target"] = best.name if best else None
    _caches["retry"] = time.time() + 2.0
    return best


_auto_cache = {}


def _auto_count(o):
    # Cuantas shape keys de este objeto se reconocen (cacheado: con cientos de keys es caro).
    kb = o.data.shape_keys.key_blocks
    k = (o.name, len(kb))
    if k not in _auto_cache:
        _auto_cache[k] = len(auto_rows([b.name for b in list(kb)[1:]]))
    return _auto_cache[k]


def face_meshes(p):
    # Malla principal + el resto de mallas del mismo personaje que tengan shape keys
    # (pestanas, cejas, dientes, lengua...): todas se mueven a la vez por nombre de gesto.
    main = find_target(p)
    if not main:
        return []
    if not p.all_meshes:
        return [main]
    arm = get_armature(p)
    ck = (main.name, arm.name if arm else "")
    c = _caches.get("meshes")
    if c and c[0] == ck and time.time() < c[1]:
        out = [bpy.data.objects.get(n) for n in c[2]]
        if all(out):
            return out
    out = [main]
    for o in bpy.data.objects:
        if o is main or o.type != "MESH" or not o.data.shape_keys or len(o.data.shape_keys.key_blocks) < 2:
            continue
        rel = (o.parent is not None and (o.parent == arm or o.parent == main or o.parent == main.parent)) or \
              (arm is not None and any(md.type == "ARMATURE" and md.object == arm for md in o.modifiers))
        if rel and _auto_count(o) > 0:
            out.append(o)
    _caches["meshes"] = (ck, time.time() + 2.0, [o.name for o in out])
    return out


def driver_conflicts(objs):
    # Drivers que pisan las shape keys que mueve el tracking (comunes en CC4, VRM, Daz).
    out = []
    for o in objs:
        sk = o.data.shape_keys
        ad = sk.animation_data if sk else None
        if not ad:
            continue
        keys = set(driven_keys(o, False))
        for fc in ad.drivers:
            if fc.mute or not fc.data_path.startswith("key_blocks["):
                continue
            m_ = re.match(r'key_blocks\["(.+)"\]\.value', fc.data_path)
            if m_ and m_.group(1).replace('\\"', '"') in keys:
                out.append((o, fc))
    return out


def get_armature(p):
    if p.armature:
        return p.armature
    obj = find_target(p)
    if obj:
        if obj.parent and obj.parent.type == "ARMATURE":
            return obj.parent
        for md in obj.modifiers:
            if md.type == "ARMATURE" and md.object:
                return md.object
    n = _caches["arm"]
    cached = bpy.data.objects.get(n) if n else None
    if cached and cached.type == "ARMATURE":
        return cached
    if time.time() < _caches["arm_retry"]:
        return None
    best = None
    for o in bpy.data.objects:
        if o.type == "ARMATURE" and (best is None or len(o.data.bones) > len(best.data.bones)):
            best = o
    _caches["arm"] = best.name if best else None
    _caches["arm_retry"] = time.time() + 2.0
    return best


# --------------------------------------------------------------- aplicar cara
def _alpha(s, dt):
    # Suavizado exponencial independiente de los fps: "s" es cuanto se conserva por cuadro a 30 fps.
    if s <= 0.0:
        return 1.0
    return 1.0 - s ** (max(1e-3, dt) * 30.0)


_range = {"key": None, "max": None}


def get_range(sc):
    # El rango vive dentro del .blend (sc.fta.range_json): se lee una vez y se cachea.
    key = (sc.name, sc.fta.range_json[:32], len(sc.fta.range_json))
    if _range["key"] != key:
        try:
            _range["max"] = json.loads(sc.fta.range_json) if sc.fta.range_json else None
        except ValueError:
            _range["max"] = None
        _range["key"] = key
    return _range["max"]


def set_range(sc, mx):
    sc.fta.range_json = json.dumps({k: round(v, 4) for k, v in mx.items()}) if mx else ""
    _range["key"] = None


def face_values(values):
    # Gestos crudos de la camara -> gestos listos para el personaje (neutro restado, espejo, parpados).
    p = bpy.context.scene.fta
    base = _calib.get("B")
    dz = STAB.get(p.stability, STAB["HIGH"])[1]
    rng = get_range(bpy.context.scene) if p.use_range else None
    vals = {}
    for ark, val in values.items():
        if base:
            b = base.get(ark, 0.0)
            val = max(0.0, (val - b) / max(0.25, 1.0 - b))
        if dz > 0.0 and not ark.startswith("eyeBlink"):
            # zona muerta: el ruido minimo de la camara con la cara quieta no mueve nada
            val = max(0.0, (val - dz) / (1.0 - dz))
        if rng and ark in rng and not ark.startswith(("eyeBlink", "eyeLook")):
            # tu maximo medido = 100% en el personaje
            mx = rng[ark]
            if base:
                b = base.get(ark, 0.0)
                mx = (mx - b) / max(0.25, 1.0 - b)
            if mx > 0.12:
                val = min(1.0, val / mx)
        if p.mirror:
            if ark.endswith("Left"):
                ark = ark[:-4] + "Right"
            elif ark.endswith("Right"):
                ark = ark[:-5] + "Left"
        vals[ark] = val
    bl, br = vals.get("eyeBlinkLeft"), vals.get("eyeBlinkRight")
    if bl is not None and br is not None:
        full = max(0.2, p.blink_full)

        def curve(x):
            x = max(0.0, min(1.0, x / full))
            return x * x * (3.0 - 2.0 * x)  # smoothstep: abre y cierra con decision, sin quedarse a medias

        bl, br = curve(bl), curve(br)
        if p.sync_blink:
            d = abs(bl - br)
            if d < 0.35:
                k = 1.0 - d / 0.35
                m = (bl + br) * 0.5
                bl, br = bl + (m - bl) * k, br + (m - br) * k
        vals["eyeBlinkLeft"], vals["eyeBlinkRight"] = bl, br
    return vals


def apply_face(values, dt=1.0 / 30.0, raw=True, write=True):
    p = bpy.context.scene.fta
    vals = face_values(values) if raw else values
    a = _alpha(p.smoothing, dt)
    cache = {}
    if write:
        _written.clear()
    for obj in face_meshes(p):
        if not obj.data.shape_keys:
            continue
        blocks = obj.data.shape_keys.key_blocks
        for key, srcg, gain, lo, hi in rowmap(obj):
            sv = cache.get(srcg)
            if sv is None:
                sv = cache[srcg] = src_value(srcg, vals)
            v = (sv - lo) / max(1e-4, hi - lo)
            t = max(0.0, min(1.0, v * gain * p.gain))
            ck = (obj.name, key)
            cur = _current.get(ck, 0.0)
            cur += (t - cur) * a
            _current[ck] = cur
            if write:
                kb = blocks.get(key)
                if kb:
                    kb.value = cur
        if write:
            obj.data.shape_keys.update_tag()
    return vals


def apply_eyes(vals, dt, touched):
    # Mirada: gira los huesos de los ojos con eyeLook*. Ambos ojos miran al mismo punto (mas estable).
    p = bpy.context.scene.fta
    arm = get_armature(p)
    if not arm or not p.eye_bones:
        return
    m = bmap(arm)
    names = [m.get("L.Eye"), m.get("R.Eye")]
    if not any(names):
        return
    g = vals.get
    yaw = ((g("eyeLookOutLeft", 0.0) - g("eyeLookInLeft", 0.0)) +
           (g("eyeLookInRight", 0.0) - g("eyeLookOutRight", 0.0))) * 0.5
    pitch = ((g("eyeLookUpLeft", 0.0) - g("eyeLookDownLeft", 0.0)) +
             (g("eyeLookUpRight", 0.0) - g("eyeLookDownRight", 0.0))) * 0.5
    yaw = max(-1.0, min(1.0, yaw * 1.6)) * p.eye_angle
    pitch = max(-1.0, min(1.0, pitch * 1.6)) * p.eye_angle
    L, F = char_axes(arm)
    Roi = arm.matrix_world.to_3x3().normalized().inverted()
    up_a = (Roi @ Vector((0, 0, 1))).normalized()
    left_a = (Roi @ L).normalized()
    D = (Quaternion(up_a, yaw) @ Quaternion(left_a, -pitch)).to_matrix()
    a = _alpha(p.smoothing, dt)
    for name in names:
        pb = arm.pose.bones.get(name) if name else None
        if not pb:
            continue
        Rr = pb.bone.matrix_local.to_3x3().normalized()
        q = (Rr.inverted() @ D @ Rr).to_quaternion()
        if pb.rotation_mode != "QUATERNION":
            pb.rotation_mode = "QUATERNION"
        _pend[(arm.name, pb.name, "rotation_quaternion")] = (pb, pb.rotation_quaternion.copy().slerp(q, a))
        touched.append((pb, "rotation_quaternion"))
        _touched_names.add(name)


# -------------------------------------------------------------------- cabeza
def scaled(q, k):
    q = q.copy()
    if q.w < 0:
        q.negate()
    axis, ang = q.to_axis_angle()
    return Quaternion(axis, ang * k)


def head_bones(arm):
    m = bmap(arm)
    neck = m.get("Neck") or m.get("Head")
    head = m.get("Head") if m.get("Neck") else None
    pos = m.get("Spine1") or m.get("Spine") or m.get("Hips")
    return neck, head, pos


def apply_head(m, chain=None, dt=1.0 / 30.0, touched=None):
    sc = bpy.context.scene
    p = sc.fta
    arm = get_armature(p)
    touched = [] if touched is None else touched
    if not arm:
        return touched
    neck, head, posb = head_bones(arm)
    if p.mode == "FACE":
        # En modo Rostro solo se mueve el cuello: la cabeza y la posicion quedan en reposo.
        # (solo se escribe si hace falta: escribir el mismo valor tambien obliga a Blender a recalcular)
        pb0 = arm.pose.bones.get(head) if head else None
        if pb0 and tuple(pb0.rotation_quaternion) != (1.0, 0.0, 0.0, 0.0):
            pb0.rotation_quaternion = (1, 0, 0, 0)
        for nm in (posb, bmap(arm).get("Hips")):
            pb0 = arm.pose.bones.get(nm) if nm else None
            if pb0 and pb0.location.length_squared > 0.0:
                pb0.location = (0, 0, 0)
    M = Matrix(((m[0], m[4], m[8], m[12]), (m[1], m[5], m[9], m[13]),
                (m[2], m[6], m[10], m[14]), (m[3], m[7], m[11], m[15])))
    R = _B @ M.to_3x3().normalized() @ _B.transposed()
    t = _B @ Vector((m[12], m[13], m[14])) / 100.0
    if p.mirror:
        R = _MX @ R @ _MX
        t.x = -t.x
    if _cal_acc["n"] > 0 and _cal_acc["face"]:
        # Se acumula la pose de varios cuadros para la calibracion promediada.
        q = R.to_quaternion()
        if _cal_acc["q"] is None:
            _cal_acc["q"], _cal_acc["t"] = Vector(q), t.copy()
        else:
            if Vector(q).dot(_cal_acc["q"]) < 0:
                q.negate()
            _cal_acc["q"] += Vector(q)
            _cal_acc["t"] += t
    if _calib["R0"] is None:
        _calib["R0"] = R.copy()
        _calib["t0"] = t.copy()
    a = _alpha(p.smoothing, dt)
    Ro = arm.matrix_world.to_3x3().normalized()
    if p.head_rot and neck:
        D = R @ _calib["R0"].inverted()
        qw = scaled(D.to_quaternion(), p.rot_gain)
        D_arm = Ro.inverted() @ qw.to_matrix() @ Ro
        neck_only = p.mode == "FACE" or head is None
        Dn = D_arm if neck_only else scaled(D_arm.to_quaternion(), p.neck_share).to_matrix()
        Dh = Dn.inverted() @ D_arm
        if chain is not None:
            nb = arm.data.bones.get(neck)
            hb = arm.data.bones.get(head) if head else None
            if nb:
                chain.absolute(neck, Dn @ chain.rr(nb))
            if hb and not neck_only:
                chain.absolute(head, D_arm @ chain.rr(hb))
        else:
            pairs = ((neck, Dn),) if neck_only else ((neck, Dn), (head, Dh))
            for name, Dm in pairs:
                pb = arm.pose.bones.get(name)
                if pb:
                    Rr = pb.bone.matrix_local.to_3x3().normalized()
                    if pb.rotation_mode != "QUATERNION":
                        pb.rotation_mode = "QUATERNION"
                    q = (Rr.inverted() @ Dm @ Rr).to_quaternion()
                    _pend[(arm.name, pb.name, "rotation_quaternion")] = (pb, pb.rotation_quaternion.copy().slerp(q, a))
                    touched.append((pb, "rotation_quaternion"))
    if chain is not None:
        touched.extend(x for x in chain.touched if x not in touched)
    if p.head_pos and p.mode != "FACE" and posb and not _flags["root"]:
        dloc = Ro.inverted() @ ((t - _calib["t0"]) * p.pos_gain)
        pb = arm.pose.bones.get(posb)
        if pb:
            Rr = pb.bone.matrix_local.to_3x3().normalized()
            pb.location = pb.location.copy().lerp(Rr.inverted() @ dloc, a)
            touched.append((pb, "location"))
    return touched


def reset_head():
    p = bpy.context.scene.fta
    arm = get_armature(p)
    _calib.reset_pose()
    _twist.clear()
    _vis_on.clear()
    _oe.clear()
    _gate.clear()
    _written.clear()
    if not arm:
        return
    neck, head, posb = head_bones(arm)
    for name in (neck, head):
        pb = arm.pose.bones.get(name) if name else None
        if pb:
            pb.rotation_quaternion = (1, 0, 0, 0)
    pb = arm.pose.bones.get(posb) if posb else None
    if pb:
        pb.location = (0, 0, 0)
    hp = bmap(arm).get("Hips")
    pbh = arm.pose.bones.get(hp) if hp else None
    if pbh:
        pbh.location = (0, 0, 0)
    for name in list(_touched_names):
        pb = arm.pose.bones.get(name)
        if pb:
            pb.rotation_quaternion = (1, 0, 0, 0)


# ----------------------------------------------------------------- grabacion
# Mientras grabas solo se guardan muestras en memoria (rapidisimo, no frena el seguimiento).
# Al parar, todo se "hornea" de una vez en F-curves: remuestreado al fps exacto de la escena
# con la hora real de captura de la camara, asi la animacion no tiene saltos ni cuadros repetidos.
def toggle_record():
    # Pulsar Grabar: cuenta regresiva (si esta activada) y luego graba. Pulsar otra vez: para (o cancela
    # la cuenta regresiva).
    if _rec["on"]:
        stop_record()
        return
    if _rec.get("cd_until"):
        _rec["cd_until"] = 0.0
        _rec["last"] = "Cuenta regresiva cancelada"
        return
    cd = bpy.context.scene.fta.rec_countdown
    if cd > 0:
        _rec["cd_until"] = time.time() + cd
        _rec["last"] = ""
    else:
        begin_record()


def begin_record():
    sc = bpy.context.scene
    _rec["cd_until"] = 0.0
    release_takes(sc)          # sin animacion de tomas asignada: el seguimiento en vivo manda
    _state["review"] = False
    _rec.update(on=True, t0=None, f0=sc.frame_current, n=0, samples=[], last="")


def record_frame(touched, ts):
    sc = bpy.context.scene
    if _rec["t0"] is None:
        _rec["t0"] = ts
    t = ts - _rec["t0"]
    if _rec["samples"] and t <= _rec["samples"][-1][0]:
        return
    sample = {}
    for obj in (face_meshes(sc.fta) if sc.fta.mode != "BODY" else []):
        if not obj.data.shape_keys:
            continue
        blocks = obj.data.shape_keys.key_blocks
        for key in driven_keys(obj):
            kb = blocks.get(key)
            if kb:
                sample[("K", obj.name, 'key_blocks["%s"].value' % bpy.utils.escape_identifier(key))] = (kb.value,)
    for pb, path in touched:
        arm = pb.id_data
        v = getattr(pb, path)
        sample[("P", arm.name, 'pose.bones["%s"].%s' % (bpy.utils.escape_identifier(pb.name), path))] = tuple(v)
    _rec["samples"].append((t, sample))
    _rec["n"] += 1


def _fcurve(idb, path, index, take=None, made=None):
    if idb.animation_data is None:
        idb.animation_data_create()
    ad = idb.animation_data
    if take is not None and made is not None and idb.name not in made:
        # Cada toma va a su propia accion (con usuario falso, para que no se pierda al guardar).
        old = ad.action
        if old is not None and not old.get("fta_take") and old.users <= 1:
            old.use_fake_user = True   # una animacion tuya que estaba asignada: se conserva
        act = bpy.data.actions.new("%s · %s" % (take, idb.name))
        act.use_fake_user = True
        act["fta_take"] = take
        ad.action = act
        made[idb.name] = act.name
    if ad.action is None:
        ad.action = bpy.data.actions.new(idb.name + "_FaceTracker")
    act = ad.action
    if hasattr(act, "fcurve_ensure_for_datablock"):      # Blender 4.4+ (acciones con slots)
        return act.fcurve_ensure_for_datablock(idb, path, index=index)
    fc = act.fcurves.find(path, index=index)
    return fc or act.fcurves.new(path, index=index)


def bake_samples(samples, f0, fps, take=None, made=None):
    # samples: [(t, {(tipo, objeto, ruta): valores})] -> keyframes en cada cuadro entero.
    if len(samples) < 2:
        return 0
    T = samples[-1][0]
    nfr = int(math.floor(T * fps + 1e-6)) + 1
    chans = {}
    for t, smp in samples:
        for k, v in smp.items():
            chans.setdefault(k, []).append((t, v))
    written = 0
    for (kind, oname, path), seq in chans.items():
        ob = bpy.data.objects.get(oname)
        if ob is None:
            continue
        idb = ob.data.shape_keys if kind == "K" else ob
        if idb is None:
            continue
        quat = path.endswith("rotation_quaternion")
        if quat:
            # Continuidad: q y -q son la misma rotacion, pero interpolar entre ellas da vueltas raras.
            fixed, prev = [], None
            for t, v in seq:
                if prev is not None and sum(a * b for a, b in zip(v, prev)) < 0:
                    v = tuple(-a for a in v)
                fixed.append((t, v))
                prev = v
            seq = fixed
        times = [x[0] for x in seq]
        ncomp = len(seq[0][1])
        frames, vals = [], []
        j = 0
        for k in range(nfr):
            tf = k / fps
            if tf < times[0] - 1e-6 or tf > times[-1] + 1e-6:
                continue
            while j < len(times) - 2 and times[j + 1] < tf:
                j += 1
            ta, va = seq[j]
            tb, vb = seq[min(j + 1, len(seq) - 1)]
            u = 0.0 if tb <= ta else max(0.0, min(1.0, (tf - ta) / (tb - ta)))
            v = [a + (b - a) * u for a, b in zip(va, vb)]
            if quat:
                n = math.sqrt(sum(a * a for a in v)) or 1.0
                v = [a / n for a in v]
            frames.append(f0 + k)
            vals.append(v)
        if not frames:
            continue
        fa, fb = frames[0], frames[-1]
        for c in range(ncomp):
            fc = _fcurve(idb, path, c if ncomp > 1 else 0, take, made)
            # Si ya habia una toma en ese rango, se reemplaza.
            kps = fc.keyframe_points
            n0 = len(kps)
            old = [0.0] * (2 * n0)
            if n0:
                kps.foreach_get("co", old)
            outside = any(not (fa - 0.5 <= old[2 * i] <= fb + 0.5) for i in range(n0))
            co = []
            for f, v in zip(frames, vals):
                co += [f, v[c]]
            if not outside:
                # Caso normal: se escribe todo en bloque (miles de keys en milisegundos).
                kps.clear()
                kps.add(len(frames))
                kps.foreach_set("co", co)
                kps.foreach_set("interpolation", [1] * len(frames))  # 1 = LINEAR
            else:
                # Hay keys tuyas fuera de la toma: se respetan y solo se reemplaza el rango grabado.
                for kp in reversed([kp for kp in kps if fa - 0.5 <= kp.co[0] <= fb + 0.5]):
                    kps.remove(kp, fast=True)
                for f, v in zip(frames, vals):
                    kps.insert(f, v[c], options={"FAST"}).interpolation = "LINEAR"
            fc.update()
            written += 1
    return nfr


def stop_record():
    _rec["on"] = False
    samples, _rec["samples"] = _rec["samples"], []
    sc = bpy.context.scene
    fps = sc.render.fps / sc.render.fps_base
    name = next_take_name(sc)
    made = {}
    try:
        nfr = bake_samples(samples, _rec["f0"], fps, name, made)
    except Exception:
        _log_error()
        _rec["last"] = "Error al guardar la toma (ver consola)"
        return
    if nfr and made:
        end = _rec["f0"] + nfr - 1
        if end > sc.frame_end:
            sc.frame_end = end
        tk = sc.fta_takes.add()
        tk.name = name
        tk.f0, tk.f1 = _rec["f0"], end
        tk.t0 = float(_rec["t0"] or 0.0)
        tk.arm_name = ""
        keys = []
        for idname, actname in made.items():
            ob = bpy.data.objects.get(idname)
            if ob is not None and ob.type == "ARMATURE":
                tk.arm_name, tk.arm_action = ob.name, actname
            else:
                # datablock de shape keys: se guarda el objeto que lo usa
                owner = next((o for o in bpy.data.objects if o.type == "MESH" and o.data.shape_keys
                              and o.data.shape_keys.name == idname), None)
                if owner is not None:
                    keys.append("%s|%s" % (owner.name, actname))
        tk.key_actions = ";".join(keys)
        tk.info = "%.1f s · %d frames" % ((nfr - 1) / fps, nfr)
        sc.fta_take_idx = len(sc.fta_takes) - 1
        _state["review"] = True     # la toma recien grabada queda puesta para revisarla
        _rec["last"] = "%s guardada: frames %d-%d (%.1f s)" % (name, _rec["f0"], end, (nfr - 1) / fps)
        _rec["last_take"] = name
        try:
            bpy.ops.ed.undo_push(message="Face Tracker: " + name)
        except Exception:
            pass
    else:
        _rec["last"] = "Toma demasiado corta, no se guardo nada"


# -------------------------------------------------------------------- tomas
def next_take_name(sc):
    used = {t.name for t in sc.fta_takes}
    n = len(sc.fta_takes) + 1
    while "Toma_%03d" % n in used:
        n += 1
    return "Toma_%03d" % n


def _take_parts(tk):
    # -> [(objeto, idb (armature o shape keys), nombre de accion)]
    out = []
    if tk.arm_name and tk.arm_action:
        ob = bpy.data.objects.get(tk.arm_name)
        if ob is not None:
            out.append((ob, ob, tk.arm_action))
    for part in (tk.key_actions.split(";") if tk.key_actions else []):
        on, _, an = part.partition("|")
        ob = bpy.data.objects.get(on)
        if ob is not None and ob.type == "MESH" and ob.data.shape_keys:
            out.append((ob, ob.data.shape_keys, an))
    return out


def _assign(idb, act):
    if idb.animation_data is None:
        idb.animation_data_create()
    ad = idb.animation_data
    ad.action = act
    if act is not None and hasattr(ad, "action_slot") and getattr(act, "slots", None):
        try:
            if ad.action_slot is None and len(act.slots):
                ad.action_slot = act.slots[0]
        except Exception:
            pass


def release_takes(sc):
    # Quita de los objetos SOLO las acciones de tomas (las tuyas no se tocan) para volver al directo.
    for tk in sc.fta_takes:
        for _ob, idb, an in _take_parts(tk):
            ad = idb.animation_data
            if ad is not None and ad.action is not None and ad.action.name == an:
                ad.action = None


def apply_take(sc, tk):
    release_takes(sc)
    for _ob, idb, an in _take_parts(tk):
        act = bpy.data.actions.get(an)
        if act is not None:
            _assign(idb, act)
    if tk.f1 > tk.f0:
        sc.frame_start, sc.frame_end = tk.f0, tk.f1
        sc.frame_current = tk.f0
    _state["review"] = True


def _take_rename(self, context):
    old = self.get("prev_name", "")
    new = self.name
    if not old or old == new:
        self["prev_name"] = new
        return
    for _ob, idb, an in _take_parts(self):
        act = bpy.data.actions.get(an)
        if act is not None:
            act.name = an.replace(old, new, 1)
            act["fta_take"] = new
    if self.arm_action:
        self.arm_action = self.arm_action.replace(old, new, 1)
    if self.key_actions:
        self.key_actions = ";".join(p_.split("|")[0] + "|" + p_.split("|", 1)[1].replace(old, new, 1)
                                    for p_ in self.key_actions.split(";") if "|" in p_)
    strip = _audio_strip(context.scene, self)
    if strip is not None:
        strip.name = new
        self.audio = strip.name
    self["prev_name"] = new


def _strips(sc, create=False):
    se = sc.sequence_editor
    if se is None:
        if not create:
            return None
        se = sc.sequence_editor_create()
    return se.strips if hasattr(se, "strips") else se.sequences


def _audio_strip(sc, tk):
    if not tk.audio:
        return None
    col = _strips(sc)
    return col.get(tk.audio) if col is not None else None


def attach_audio(sc, fp, ts):
    # Coloca el audio en el frame exacto: misma hora de reloj del navegador que los cuadros de la toma.
    cands = [t for t in sc.fta_takes if t.t0 and abs(ts - t.t0) < 15.0 and not t.audio]
    if not cands:
        return False
    tk = min(cands, key=lambda t: abs(ts - t.t0))
    if bpy.data.filepath:
        d = bpy.path.abspath("//face_tracker_audio")
        try:
            os.makedirs(d, exist_ok=True)
            dst = os.path.join(d, bpy.path.clean_name(tk.name) + os.path.splitext(fp)[1])
            shutil.move(fp, dst)
            fp = dst
        except OSError:
            pass
    fps = sc.render.fps / sc.render.fps_base
    frame = int(round(tk.f0 + (ts - tk.t0) * fps))
    col = _strips(sc, create=True)
    ch = 1 + max([st.channel for st in col] or [0])
    try:
        strip = col.new_sound(name=tk.name, filepath=fp, channel=min(ch, 128), frame_start=frame)
    except Exception as e:
        _rec["last"] = "No se pudo cargar el audio: %s" % e
        return True
    tk.audio = strip.name
    try:
        sc.sync_mode = "AUDIO_SYNC"   # al reproducir, la imagen sigue al audio (lip-sync exacto)
    except Exception:
        pass
    _rec["last"] = "Audio de %s colocado en el frame %d" % (tk.name, frame)
    return True


# -------------------------------------------------------------------- cuerpo
_touched_names = set()
_flags = {"root": False}


class Chain:
    # Mantiene la rotacion en espacio armature de cada hueso para poder
    # apuntar los huesos de padre a hijo sin tener que actualizar la escena.
    def __init__(self, arm, smoothing, dt=1.0 / 30.0):
        self.arm = arm
        self.s = smoothing
        self.a = _alpha(smoothing, dt)
        self.c = {}
        self.prev = {}    # rotacion del cuadro anterior (el suavizado parte siempre de aqui)
        self.defer = False  # True en el seguimiento: el valor final lo escribe stabilize() una sola vez
        self.ctx = None   # datos del cuerpo del usuario para contactos y colisiones
        self.touched = []

    @staticmethod
    def rr(b):
        return b.matrix_local.to_3x3().normalized()

    def rest0(self, b):
        par = b.parent
        if par:
            return self.pose(par) @ self.rr(par).inverted() @ self.rr(b)
        return self.rr(b)

    def pose(self, b):
        if b.name in self.c:
            return self.c[b.name]
        pb = self.arm.pose.bones[b.name]
        R = self.rest0(b) @ pb.matrix_basis.to_3x3().normalized()
        self.c[b.name] = R
        return R

    def set_basis(self, b, pb, q):
        if pb.rotation_mode != "QUATERNION":
            pb.rotation_mode = "QUATERNION"
        if b.name not in self.prev:
            self.prev[b.name] = pb.rotation_quaternion.copy()
        if self.a < 1.0:
            q = self.prev[b.name].slerp(q, self.a)
        if self.defer:
            _pend[(self.arm.name, b.name, "rotation_quaternion")] = (pb, q)
        else:
            pb.rotation_quaternion = q
        self.c[b.name] = self.rest0(b) @ q.to_matrix()
        self.touched.append((pb, "rotation_quaternion"))
        _touched_names.add(b.name)

    def head_pos(self, b):
        # Posicion (espacio armature) de la cabeza del hueso con la pose actual, sin actualizar la escena.
        pb = self.arm.pose.bones[b.name]
        loc = self.rest0(b) @ pb.location if pb.location.length_squared > 0.0 else Vector()
        par = b.parent
        if par:
            return (self.head_pos(par) + self.pose(par) @ (self.rr(par).inverted() @ (b.head_local - par.head_local))
                    + loc)
        return b.head_local + loc

    def point(self, b, rest_point):
        # Un punto pegado al hueso b (dado en coordenadas de reposo), con la pose actual.
        return self.head_pos(b) + self.pose(b) @ (self.rr(b).inverted() @ (rest_point - b.head_local))

    def delta(self, b):
        return self.pose(b) @ self.rr(b).inverted()

    def aim(self, name, child_name, d_arm, frac=1.0, delta=None):
        b = self.arm.data.bones.get(name) if name else None
        c = self.arm.data.bones.get(child_name) if child_name else None
        pb = self.arm.pose.bones.get(name) if name else None
        if not (b and pb):
            return
        if c:
            vec = c.head_local - b.head_local
        elif b.parent:
            vec = b.head_local - b.parent.head_local
        else:
            vec = b.tail_local - b.head_local
        axis = self.rr(b).inverted() @ vec.normalized()
        R0 = self.rest0(b)
        d0 = R0 @ axis
        if delta is not None:
            dt = (scaled(delta, frac) @ d0).normalized()
        else:
            dt = d_arm if frac >= 1.0 else d0.lerp(d_arm, frac).normalized()
        Q = d0.rotation_difference(dt).to_matrix()
        self.set_basis(b, pb, (R0.inverted() @ Q @ R0).to_quaternion())

    def aim_pole(self, name, child_name, grand_name, d_arm, p_arm, fallback, key):
        # Como aim(), pero ademas gira el hueso sobre su eje para que la articulacion siguiente
        # (codo o rodilla) se doble en el mismo plano que la tuya. Con el brazo casi recto ese plano
        # no existe, asi que se mantiene el ultimo giro conocido en vez de saltar.
        b = self.arm.data.bones.get(name) if name else None
        c = self.arm.data.bones.get(child_name) if child_name else None
        g = self.arm.data.bones.get(grand_name) if grand_name else None
        pb = self.arm.pose.bones.get(name) if name else None
        if not (b and pb and c):
            return self.aim(name, child_name, d_arm)
        R0 = self.rest0(b)
        Mp = R0 @ self.rr(b).inverted()      # reposo (espacio armature) -> espacio actual del padre
        d0 = (Mp @ (c.head_local - b.head_local)).normalized()
        p0 = None
        if g:
            pv = Mp @ (g.head_local - c.head_local)
            perp = pv - d0 * pv.dot(d0)
            if pv.length > 1e-6 and perp.length > 0.12 * pv.length:
                p0 = perp.normalized()
        if p0 is None:
            fb = Mp @ fallback
            p0 = fb - d0 * fb.dot(d0)
            if p0.length < 1e-6:
                return self.aim(name, child_name, d_arm)
            p0.normalize()
        dt = d_arm.normalized()
        Qmin = d0.rotation_difference(dt)
        pr = Qmin @ p0
        tw = _twist.get(key, 0.0)
        if p_arm is not None and p_arm.length > 1e-6:
            pt_ = p_arm - dt * p_arm.dot(dt)
            sn = pt_.length / p_arm.length                 # seno del angulo del codo
            w = max(0.0, min(1.0, (sn - 0.10) / 0.25))
            if w > 0.0:
                pt_.normalize()
                ang = math.atan2(dt.dot(pr.cross(pt_)), pr.dot(pt_))
                d = (ang - tw + math.pi) % (2.0 * math.pi) - math.pi
                tw = tw + d * w
        _twist[key] = tw
        Q = (Quaternion(dt, tw) @ Qmin).to_matrix()
        self.set_basis(b, pb, (R0.inverted() @ Q @ R0).to_quaternion())

    def absolute(self, name, Rdes):
        b = self.arm.data.bones.get(name) if name else None
        pb = self.arm.pose.bones.get(name) if name else None
        if b and pb:
            self.set_basis(b, pb, (self.rest0(b).inverted() @ Rdes).to_quaternion())


def char_axes(arm):
    # Izquierda del personaje (horizontal) y su frente, leidos de la pose de reposo.
    m = bmap(arm)
    bones = arm.data.bones
    bl = bones.get(m.get("L.Hand") or m.get("L.UpperArm") or "")
    br = bones.get(m.get("R.Hand") or m.get("R.UpperArm") or "")
    L = Vector((1, 0, 0))
    if bl and br:
        Mw = arm.matrix_world
        L = (Mw @ bl.head_local) - (Mw @ br.head_local)
        L.z = 0
        if L.length < 1e-6:
            L = Vector((1, 0, 0))
    L.normalize()
    F = L.cross(Vector((0, 0, 1))).normalized()
    return L, F


def up_side_frame(up, side):
    f = up.normalized()
    sd = (side - f * side.dot(f)).normalized()
    return Matrix((f, sd, f.cross(sd))).transposed()


def palm_frame(wr, mid, idx, pnk):
    f = (mid - wr).normalized()
    sd = idx - pnk
    sd = (sd - f * sd.dot(f)).normalized()
    return Matrix((f, sd, f.cross(sd))).transposed()


def bone_side(side, mir):
    if mir:
        return "R" if side == "L" else "L"
    return side


# ------------------------------------------------------------ habitacion y suelo
# Con una sola camara: los puntos del cuerpo en la imagen (pixeles) + sus medidas reales en metros
# (worldLandmarks) permiten resolver DONDE esta la persona en 3D (incluida la distancia a la camara).
# El suelo se analiza con dos pistas: la vertical del cuerpo cuando estas de pie (la gravedad) y los
# puntos donde apoyas los pies (con ellos se refina la inclinacion de la camara y la altura del suelo).
_room = {"up": Vector(), "up_n": 0, "pts": deque(maxlen=600), "n": None, "h": None, "ref": None,
         "leg_u": None, "T": None, "prev_feet": {}, "contact": {}, "lock": {}, "lock_w": {}, "status": None,
         "last_fit": 0.0}
ROOM_LM = (0, 7, 8, 11, 12, 23, 24, 25, 26, 27, 28, 29, 30, 31, 32)


def reset_room(floor=False):
    _room["ref"] = None
    _room["prev_feet"].clear()
    _room["contact"].clear()
    _room["lock"].clear()
    _room["lock_w"].clear()
    _room.pop("last_lock", None)
    _room["T"] = None
    _oe.pop(("room", "xy"), None)
    _oe.pop(("room", "z"), None)
    if floor:
        _room.update(up=Vector(), up_n=0, n=None, h=None, last_fit=0.0, status=None, leg_u=None)
        _room.pop("n_pca", None)
        _room["pts"].clear()


def solve_translation(P, V, img, fov):
    # PnP de solo traslacion (la orientacion de worldLandmarks ya coincide con la camara):
    #   u = cx + f*(X0+Px)/(Z0+Pz)  ->  f*X0 - (u-cx)*Z0 = (u-cx)*Pz - f*Px   (igual para v / Y)
    W, H = img[0], img[1]
    if W < 10 or H < 10:
        return None
    f = (W * 0.5) / math.tan(max(0.3, min(2.6, fov)) * 0.5)
    cx, cy = W * 0.5, H * 0.5
    A = [[0.0] * 3 for _ in range(3)]
    bv = [0.0, 0.0, 0.0]
    used = 0
    for i in ROOM_LM:
        w = V[i] if V else 1.0
        if w < 0.5:
            continue
        a = img[2 + 2 * i] * W - cx
        b = img[3 + 2 * i] * H - cy
        Px, Py, Pz = P[3 * i], P[3 * i + 1], P[3 * i + 2]
        for row, rhs in (((f, 0.0, -a), a * Pz - f * Px), ((0.0, f, -b), b * Pz - f * Py)):
            for r_ in range(3):
                for c_ in range(3):
                    A[r_][c_] += w * row[r_] * row[c_]
                bv[r_] += w * row[r_] * rhs
        used += 1
    if used < 4:
        return None
    M = Matrix(A)
    if abs(M.determinant()) < 1e-9:
        return None
    T = M.inverted() @ Vector(bv)
    if T.z < 0.3 or T.z > 15.0:
        return None
    return T


def _fit_floor(now):
    # Normal del suelo: vertical media del cuerpo de pie; se refina con PCA de los apoyos de los pies
    # cuando hay puntos repartidos por el suelo (al caminar).
    if _room["up_n"] < 15:
        n = Vector((0.0, -1.0, 0.0))
    else:
        n = _room["up"].normalized()
    pts = list(_room["pts"])
    if len(pts) >= 60 and now - _room["last_fit"] > 0.5:
        _room["last_fit"] = now
        try:
            import numpy as np
            X = np.array([tuple(q) for q in pts])
            C = np.cov((X - X.mean(axis=0)).T)
            ev, evec = np.linalg.eigh(C)
            if ev[0] > 0 and ev[1] / ev[0] > 25.0:
                e = Vector(evec[:, 0].tolist())
                if e.dot(n) < 0:
                    e.negate()
                if e.angle(n) < math.radians(25):
                    n = (n + e).normalized()
                    _room["n_pca"] = n.copy()
        except Exception:
            pass
    elif _room.get("n_pca") is not None and _room["up_n"] >= 15:
        n = (n + _room["n_pca"]).normalized()
    _room["n"] = n
    if pts:
        hs = sorted(q.dot(n) for q in pts[-200:])
        _room["h"] = hs[int(len(hs) * 0.2)]


def room_update(P, V, img, dt, ts):
    # Devuelve (delta en metros en ejes del suelo: lateral, profundidad, altura) o None.
    p = bpy.context.scene.fta
    T = solve_translation(P, V, img, p.cam_fov)
    if T is None:
        return None
    k = STAB.get(p.stability, STAB["HIGH"])[0]
    xy = _oe_filter(("room", "xy"), [T.x, T.y], ts, 1.2 * k, 0.6)
    z = _oe_filter(("room", "z"), [T.z], ts, 0.5 * k, 0.4)  # la profundidad es la medida mas ruidosa
    T = Vector((xy[0], xy[1], z[0]))
    prevT = _room["T"]
    _room["T"] = T
    vis = (lambda *ii: all((V[i] if V else 1.0) >= 0.5 for i in ii))
    Pv = lambda i: Vector(P[3 * i:3 * i + 3])
    speed = (T - prevT).length / max(1e-3, dt) if prevT is not None else 0.0
    # 1) vertical del cuerpo de pie (hombros sobre tobillos), solo quieto y con piernas rectas
    if vis(11, 12, 27, 28, 23, 24, 25, 26):
        sh, an = (Pv(11) + Pv(12)) / 2, (Pv(27) + Pv(28)) / 2
        legL = (Pv(23) - Pv(25)).length + (Pv(25) - Pv(27)).length
        straight = (Pv(23) - Pv(27)).length > 0.92 * legL
        lu = ((Pv(23) - Pv(27)).length + (Pv(24) - Pv(28)).length) / 2
        _room["leg_u"] = lu if _room["leg_u"] is None else _room["leg_u"] * 0.97 + lu * 0.03
        if speed < 0.25 and straight and (sh - an).length > 0.5:
            u = (sh - an).normalized()
            if _room["up_n"] < 400:
                _room["up"] += u
                _room["up_n"] += 1
    # 2) apoyos de los pies
    n0 = _room["n"] or Vector((0.0, -1.0, 0.0))
    feet = {}
    for o in (0, 1):
        ids = [i for i in (27 + o, 29 + o, 31 + o) if vis(i)]
        if not ids:
            continue
        low = min((T + Pv(i) for i in ids), key=lambda q: q.dot(n0))
        feet[o] = low
        pv = _room["prev_feet"].get(o)
        fsp = (low - pv).length / max(1e-3, dt) if pv is not None else 9.0
        if fsp < 0.3:
            _room["pts"].append(low.copy())
    _fit_floor(ts)
    n, h = _room["n"], _room["h"]
    Dz = Vector((0.0, 0.0, 1.0))
    Df = (Dz - n * n.dot(Dz)).normalized()
    Xf = Df.cross(n).normalized()
    # 3) contacto de cada pie (altura sobre el suelo + velocidad), con histeresis
    for o, low in feet.items():
        pv = _room["prev_feet"].get(o)
        hor = 9.0
        if pv is not None:
            dv = low - pv
            hor = (dv - n * dv.dot(n)).length / max(1e-3, dt)
        hgt = (low.dot(n) - h) if h is not None else 1.0
        was = _room["contact"].get(o, False)
        on = (hgt < 0.10 and hor < 0.6) if was else (hgt < 0.06 and hor < 0.35)
        _room["contact"][o] = on and h is not None
        _room["prev_feet"][o] = low.copy()
    for o in (0, 1):
        if o not in feet:
            _room["contact"][o] = False
            _room["prev_feet"].pop(o, None)
    hh = (T.dot(n) - h) if h is not None else T.dot(n)
    if _room["ref"] is None:
        _room["ref"] = T.copy()
    # La referencia es un punto fijo de la habitacion; sus coordenadas se recalculan con el suelo vigente
    # (si el suelo se refina, la posicion no salta).
    Tref = _room["ref"]
    lat0, dep0 = Tref.dot(Xf), Tref.dot(Df)
    hh0 = (Tref.dot(n) - h) if h is not None else Tref.dot(n)
    # Estado para dibujar el suelo en la pagina
    origin = Tref - n * ((Tref.dot(n) - h) if h is not None else 1.0)
    _room["status"] = {"n": [round(c, 4) for c in n], "h": round(h, 4) if h is not None else None,
                       "o": [round(c, 3) for c in origin], "x": [round(c, 4) for c in Xf],
                       "d": [round(c, 4) for c in Df], "fov": round(p.cam_fov, 4),
                       "c": [bool(_room["contact"].get(0)), bool(_room["contact"].get(1))],
                       "ok": _room["up_n"] >= 15 and h is not None,
                       "dist": round(T.z, 2)}
    return (T.dot(Xf) - lat0, T.dot(Df) - dep0, hh - hh0)


def root_bone(arm, m):
    # Hueso que lleva todo el cuerpo: normalmente la cadera; en MMD la cadera (下半身) no es padre de la
    # columna, asi que se usa el ancestro comun (センター / グルーブ).
    bones = arm.data.bones
    hb = bones.get(m.get("Hips") or "")
    sp = bones.get(m.get("Spine") or m.get("Spine1") or m.get("Spine2") or "")
    if not hb:
        return None
    if not sp:
        return hb
    anc = set()
    b = hb
    while b:
        anc.add(b.name)
        b = b.parent
    b = sp
    while b:
        if b.name in anc:
            return b
        b = b.parent
    return hb


def solve_leg_ik(chain, s, T, fwd):
    # IK de pierna: lleva el tobillo del personaje a T conservando la rodilla y la orientacion del pie.
    arm = chain.arm
    m = bmap(arm)
    bones = arm.data.bones
    bt, bc, bf = (bones.get(m.get("%s.%s" % (s, r)) or "") for r in ("Thigh", "Calf", "Foot"))
    if not (bt and bc and bf):
        return
    S, Kc = chain.head_pos(bt), chain.head_pos(bc)
    l1 = (bc.head_local - bt.head_local).length
    l2 = (bf.head_local - bc.head_local).length
    dv = T - S
    if dv.length < 1e-6 or l1 < 1e-6 or l2 < 1e-6:
        return
    dirv = dv.normalized()
    d = max(abs(l1 - l2) + 1e-4, min((l1 + l2) * 0.9995, dv.length))
    pole = Kc - S
    pp = pole - dirv * pole.dot(dirv)
    if pp.length < 1e-6:
        pp = fwd - dirv * fwd.dot(dirv)
    a = (l1 * l1 - l2 * l2 + d * d) / (2.0 * d)
    hgt = math.sqrt(max(0.0, l1 * l1 - a * a))
    K = S + dirv * a + pp.normalized() * hgt
    W = S + dirv * d
    Rf = chain.pose(bf).copy()
    chain.aim_pole(bt.name, bc.name, bf.name, K - S, W - K, -fwd, s + "Thigh")
    if (W - K).length > 1e-6:
        chain.aim(bc.name, bf.name, (W - K).normalized())
    chain.absolute(bf.name, Rf)


def apply_body(P, V, with_face, skip_hands=(), pn=None, dt=1.0 / 30.0, img=None, ts=0.0):
    sc = bpy.context.scene
    p = sc.fta
    arm = get_armature(p)
    if not arm or len(P) < 99:
        return None
    m = bmap(arm)
    L, F = char_axes(arm)
    Roi = arm.matrix_world.to_3x3().normalized().inverted()
    mir = p.mirror
    up = Vector((0, 0, 1))

    def pt(i):
        x, y, z = P[3 * i], P[3 * i + 1], P[3 * i + 2]
        lat = -x if mir else x
        dep = z if p.flip_depth else -z
        return L * lat + up * (-y) + F * dep

    # Visibilidad con histeresis: entrar exige mas confianza que salir. Asi un brazo en el borde
    # de la imagen no se congela y descongela en cada cuadro.
    if V and len(V) >= 33:
        hi_, lo_ = p.vis_on, min(p.vis_on, p.vis_off)
        seen = []
        for i in range(33):
            on = V[i] >= (lo_ if _vis_on.get(i) else hi_)
            _vis_on[i] = on
            seen.append(on)
    else:
        seen = None

    def ok(*idx):
        if seen is None:
            return True
        return all(seen[i] for i in idx)

    def arm_dir(v):
        return Roi @ v.normalized() if v.length > 1e-4 else None

    ch = Chain(arm, p.smoothing, dt)
    ch.defer = True
    ch.ctx = {"pt": pt, "ok": ok, "Roi": Roi, "mir": mir, "F": F}
    _flags["root"] = False
    hb = root_bone(arm, m)
    hips = hb.name if hb else None
    if hb and p.hip_rot and ok(11, 12, 23, 24):
        # Giro de la cadera segun la linea de tus caderas (solo el giro, no la inclinacion).
        bl_h = 24 if mir else 23
        br_h = 23 if mir else 24
        side_h = pt(bl_h) - pt(br_h)
        side_h.z = 0
        up_h = (pt(11) + pt(12)) / 2 - (pt(23) + pt(24)) / 2
        if side_h.length > 1e-4 and up_h.length > 1e-4:
            Fh = up_side_frame(Roi @ up_h, Roi @ side_h)
            if _calib.get("H0") is None:
                _calib["H0"] = Fh.copy()
            qh = (Fh @ _calib["H0"].inverted()).to_quaternion()
            ch.absolute(hips, qh.to_matrix() @ ch.rr(hb))
    walk = None
    if hb and p.hip_move and p.root_mode == "WALK" and img and len(img) >= 68:
        walk = room_update(P, V, img, dt, ts)
    if walk is not None:
        # Caminar por la habitacion: tus metros se convierten a la zancada del personaje
        # (largo de su pierna / largo de la tuya), asi los pasos coinciden y los pies no patinan.
        lat, dep, dh = walk
        lc = 0.0
        for sd in ("L", "R"):
            bt_, bf_ = (arm.data.bones.get(m.get("%s.%s" % (sd, r)) or "") for r in ("Thigh", "Foot"))
            if bt_ and bf_:
                lc = max(lc, (bt_.head_local - bf_.head_local).length)
        lu = _room["leg_u"] or 0.85
        sc_ = max(0.2, min(5.0, (lc / lu) if lc > 1e-4 else 1.0)) * p.walk_scale
        dep_s = dep if p.flip_depth else -dep
        delta = (L * (-lat if mir else lat) + F * dep_s + up * dh) * sc_
        if not p.walk_vertical:
            delta = delta - up * delta.dot(up)
        dloc = ch.rr(hb).inverted() @ (Roi @ delta)
        pbh = arm.pose.bones.get(hips)
        if pbh:
            pbh.location = pbh.location.copy().lerp(dloc, ch.a)
            ch.touched.append((pbh, "location"))
            _flags["root"] = True
    elif hb and p.hip_move and pn and len(pn) >= 3 and ok(11, 12):
        # Desplazamiento: se sigue el centro de los hombros en la imagen (siempre se ve) y se
        # convierte a metros con el ancho de hombros. Asi funciona aunque las caderas no se vean.
        w_world = (Vector(P[33:36]) - Vector(P[36:39])).length
        if pn[2] > 1.0 and w_world > 1e-3:
            mpp = w_world / pn[2]
            if _calib.get("N0") is None:
                _calib["N0"] = (pn[0], pn[1])
            dx = (pn[0] - _calib["N0"][0]) * mpp
            dy = (pn[1] - _calib["N0"][1]) * mpp
            delta = L * (-dx if mir else dx) + up * (-dy)
            dloc = (ch.rr(hb).inverted() @ (Roi @ delta)) * p.hip_gain
            pbh = arm.pose.bones.get(hips)
            if pbh:
                dloc = pbh.location.copy().lerp(dloc, ch.a)
                pbh.location = dloc
                ch.touched.append((pbh, "location"))
                _flags["root"] = True
    spine = [m[r] for r in ("Spine", "Spine1", "Spine2") if m.get(r)]
    if spine and ok(11, 12):
        # Las caderas se usan aunque no se vean: el modelo las estima y asi la columna
        # sigue funcionando con la camara cerca (solo de la cintura para arriba).
        bl = 12 if mir else 11
        br = 11 if mir else 12
        up_v = (pt(11) + pt(12)) / 2 - (pt(23) + pt(24)) / 2
        side_v = pt(bl) - pt(br)
        side_v.z = 0  # solo el giro; la inclinacion de los hombros la hacen las claviculas
        if up_v.length > 1e-4 and side_v.length > 1e-4:
            Fd = up_side_frame(Roi @ up_v, Roi @ side_v)
            if _calib.get("T0") is None:
                _calib["T0"] = Fd.copy()
            q = (Fd @ _calib["T0"].inverted()).to_quaternion()
            n = len(spine)
            for i, name in enumerate(spine):
                b = arm.data.bones.get(name)
                if b:
                    ch.absolute(name, scaled(q, (i + 1) / n).to_matrix() @ ch.rr(b))
    neck = m.get("Neck") or m.get("Head")
    if not with_face and neck and ok(7, 8, 11, 12):
        N = arm_dir((pt(7) + pt(8)) / 2 - (pt(11) + pt(12)) / 2)
        if N is not None:
            ch.aim(neck, m.get("Head") if m.get("Neck") else None, N, 0.8)
    for o in (0, 1):
        # o=0 lado izquierdo del usuario. Con espejo maneja el lado contrario del personaje.
        s = ("R" if o == 0 else "L") if mir else ("L" if o == 0 else "R")

        def R_(r, s=s):
            return m.get("%s.%s" % (s, r))

        if ok(11, 12) and R_("Clavicle"):
            dv = Roi @ (pt(11 + o) - (pt(11) + pt(12)) / 2)
            if dv.length > 1e-4:
                dv.normalize()
                key = "C" + s
                if _calib.get(key) is None:
                    _calib[key] = dv.copy()
                ch.aim(R_("Clavicle"), R_("UpperArm"), None, 1.0, _calib[key].rotation_difference(dv))
        # Brazo y muslo: direccion + plano del codo/rodilla. Si el codo de tu personaje esta recto
        # en reposo, se asume que el codo se dobla hacia delante y la rodilla hacia atras.
        Fa = Roi @ F
        for bone, child, grand, a, b, c, fb in (("UpperArm", "Forearm", "Hand", 11 + o, 13 + o, 15 + o, Fa),
                                                ("Thigh", "Calf", "Foot", 23 + o, 25 + o, 27 + o, -Fa)):
            if R_(bone) and ok(a, b):
                d = arm_dir(pt(b) - pt(a))
                if d is None:
                    continue
                pole = arm_dir(pt(c) - pt(b)) if (p.elbow_plane and ok(c)) else None
                if p.elbow_plane:
                    ch.aim_pole(R_(bone), R_(child), R_(grand), d, pole, fb, s + bone)
                else:
                    ch.aim(R_(bone), R_(child), d)
        for bone, child, a, b in (("Forearm", "Hand", 13 + o, 15 + o),
                                  ("Calf", "Foot", 25 + o, 27 + o),
                                  ("Foot", "Toe", 27 + o, 31 + o)):
            if R_(bone) and ok(a, b):
                d = arm_dir(pt(b) - pt(a))
                if d is not None:
                    ch.aim(R_(bone), R_(child), d)
        if R_("Hand") and ok(15 + o, 17 + o, 19 + o) and s not in skip_hands:
            bones = arm.data.bones
            hb_ = bones.get(R_("Hand"))
            fm, fi, fp = (bones.get(R_(x) or "") for x in ("Middle1", "Index1", "Little1"))
            if p.wrist_pose and hb_ and fm and fi and fp:
                # Orientacion completa de la muneca (incluye el giro del antebrazo) con los puntos
                # de pulgar/indice/menique que da el modelo de cuerpo.
                wr, ix, pk = Roi @ pt(15 + o), Roi @ pt(19 + o), Roi @ pt(17 + o)
                if (ix - pk).length > 1e-3 and ((ix + pk) / 2 - wr).length > 1e-3:
                    Fr = palm_frame(hb_.head_local, fm.head_local, fi.head_local, fp.head_local)
                    Fd = palm_frame(wr, (ix + pk) / 2, ix, pk)
                    ch.absolute(hb_.name, (Fd @ Fr.inverted()) @ ch.rr(hb_))
                    continue
            d = arm_dir((pt(17 + o) + pt(19 + o)) / 2 - pt(15 + o))
            if d is not None:
                ch.aim(R_("Hand"), R_("Middle1"), d)
    # Pies anclados: mientras tu pie apoya en el suelo, el del personaje queda clavado donde aterrizo
    # (IK de pierna). Al levantarlo se suelta suavemente. Quita el "patinaje" tipico de la captura.
    if walk is not None and p.foot_lock:
        up_a = (Roi @ up).normalized()
        fwd_a = (Roi @ F).normalized()
        for o in (0, 1):
            sd = ("R" if o == 0 else "L") if mir else ("L" if o == 0 else "R")
            fb = arm.data.bones.get(m.get(sd + ".Foot") or "")
            if not fb:
                continue
            fk = ch.head_pos(fb)
            con = _room["contact"].get(o, False)
            if con and sd not in _room["lock"]:
                lk = fk.copy()
                lk += up_a * (fb.head_local.dot(up_a) - lk.dot(up_a))  # a la altura de reposo (suelo)
                _room["lock"][sd] = lk
            elif not con:
                _room["lock"].pop(sd, None)
            w = _room["lock_w"].get(sd, 0.0)
            w += ((1.0 if con else 0.0) - w) * _alpha(0.5, dt)
            _room["lock_w"][sd] = w
            tgt = _room["lock"].get(sd) or _room.get("last_lock", {}).get(sd)
            if tgt is not None and w > 0.01:
                _room.setdefault("last_lock", {})[sd] = tgt
                solve_leg_ik(ch, sd, fk.lerp(tgt, w), fwd_a)
    return ch


FINGER_LM = (("Thumb", (1, 2, 3, 4)), ("Index", (5, 6, 7, 8)), ("Middle", (9, 10, 11, 12)),
             ("Ring", (13, 14, 15, 16)), ("Little", (17, 18, 19, 20)))


def apply_hands(chain, hands):
    p = bpy.context.scene.fta
    arm = chain.arm
    m = bmap(arm)
    L, F = char_axes(arm)
    Roi = arm.matrix_world.to_3x3().normalized().inverted()
    mir = p.mirror
    up = Vector((0, 0, 1))
    bones = arm.data.bones
    for side, w in hands.items():
        s = bone_side(side, mir)

        def R_(r, s=s):
            return m.get("%s.%s" % (s, r))

        def pt(i, w=w):
            x, y, z = w[3 * i], w[3 * i + 1], w[3 * i + 2]
            lat = -x if mir else x
            dep = z if p.flip_depth else -z
            return Roi @ (L * lat + up * (-y) + F * dep)

        hb = bones.get(R_("Hand") or "")
        fm = bones.get(R_("Middle1") or "")
        fi = bones.get(R_("Index1") or "")
        fp = bones.get(R_("Little1") or "")
        if hb and fm and fi and fp:
            Fr = palm_frame(hb.head_local, fm.head_local, fi.head_local, fp.head_local)
            Fd = palm_frame(pt(0), pt(9), pt(5), pt(17))
            chain.absolute(hb.name, (Fd @ Fr.inverted()) @ chain.rr(hb))
        for fname, lm in FINGER_LM:
            names = [R_("%s%d" % (fname, k)) for k in (1, 2, 3)]
            kids = [names[1], names[2], None]
            for k in range(3):
                if not names[k]:
                    continue
                d = pt(lm[k + 1]) - pt(lm[k])
                if d.length > 1e-5:
                    chain.aim(names[k], kids[k], d.normalized())


# ------------------------------------------------- contactos con el cuerpo y colisiones
# Idea: tus manos se miden respecto a TU cuerpo (cabeza, pecho, hombros, rodillas, la otra mano...)
# y se recolocan en el MISMO sitio del cuerpo del personaje, escalado a sus proporciones. Asi, si te
# tocas la cabeza, el personaje se toca la suya aunque tenga brazos cortos o cabeza grande.
# Despues, el cuerpo del personaje (medido de su malla) hace de colision: las manos y los codos
# no lo atraviesan. El brazo se resuelve con IK analitica de dos huesos conservando el plano del codo.
_contact_w = {}
_draw = {"lines": [], "handle": None}


def _pct(vals, f):
    if not vals:
        return 0.0
    v = sorted(vals)
    return v[min(len(v) - 1, max(0, int(round(f * (len(v) - 1)))))]


def _seg_closest(p, a, b):
    ab = b - a
    L2 = ab.length_squared
    t = 0.0 if L2 < 1e-12 else max(0.0, min(1.0, (p - a).dot(ab) / L2))
    return a + ab * t, t


def _skinned_meshes(arm):
    out = []
    for o in bpy.data.objects:
        if o.type != "MESH":
            continue
        if o.parent == arm or any(md.type == "ARMATURE" and md.object == arm for md in o.modifiers):
            out.append(o)
    return out


def measure_body(arm):
    # Mide la malla del personaje en reposo y construye su cuerpo de colision:
    # una esfera para la cabeza, una capsula eliptica para el torso y una capsula por muslo.
    m = bmap(arm)
    bones = arm.data.bones

    def B(role):
        n = m.get(role)
        return bones.get(n) if n else None

    uaL, uaR = B("L.UpperArm"), B("R.UpperArm")
    hips, head = B("Hips"), B("Head")
    spine_top = B("Spine2") or B("Spine1") or B("Spine") or hips
    if not (uaL and uaR and spine_top):
        return None
    sw = (uaL.head_local - uaR.head_local).length
    if sw < 1e-4:
        return None
    sh_mid = (uaL.head_local + uaR.head_local) / 2
    thL, thR = B("L.Thigh"), B("R.Thigh")
    if thL and thR:
        hp_mid = (thL.head_local + thR.head_local) / 2
    elif hips:
        hp_mid = hips.head_local.copy()
    else:
        hp_mid = sh_mid - Vector((0, 0, sw * 1.4))
    want = {}
    if head:
        want[head.name] = "head"
    for r in ("Hips", "Spine", "Spine1", "Spine2"):
        b = B(r)
        if b:
            want[b.name] = "torso"
    for sd in ("L", "R"):
        b = B(sd + ".Thigh")
        if b:
            want[b.name] = sd + "thigh"
    pts = {}
    Mi = arm.matrix_world.inverted()
    for o in _skinned_meshes(arm):
        vg = {g.index: g.name for g in o.vertex_groups}
        if not any(n in want for n in vg.values()):
            continue
        Mo = Mi @ o.matrix_world
        verts = o.data.vertices
        step = max(1, len(verts) // 40000)
        for k in range(0, len(verts), step):
            v = verts[k]
            best, bw = None, 0.0
            for g in v.groups:
                if g.weight > bw:
                    best, bw = g.group, g.weight
            tag = want.get(vg.get(best, ""))
            if tag:
                pts.setdefault(tag, []).append(Mo @ v.co)
    body = {"sw": sw, "measured": bool(pts), "proxies": []}
    # torso: capsula eliptica (ancho != profundidad)
    A, Bp = hp_mid.copy(), hp_mid.lerp(sh_mid, 0.88)
    up = (Bp - A).normalized() if (Bp - A).length > 1e-6 else Vector((0, 0, 1))
    Lr = uaL.head_local - uaR.head_local
    Lr = (Lr - up * Lr.dot(up)).normalized()
    Fr = Lr.cross(up).normalized()
    Lr = up.cross(Fr).normalized()
    rx, ry, cdep = 0.42 * sw, 0.28 * sw, 0.0
    tp = pts.get("torso", [])
    if len(tp) >= 30:
        lat, dep = [], []
        for q in tp:
            c, t = _seg_closest(q, A, Bp)
            if 0.0 < t < 1.0:
                o_ = q - c
                lat.append(abs(o_.dot(Lr)))
                dep.append(o_.dot(Fr))
        if len(lat) >= 20:
            rx = _pct(lat, 0.85)
            d10, d90 = _pct(dep, 0.1), _pct(dep, 0.9)
            cdep, ry = (d10 + d90) / 2, (d90 - d10) / 2
    rx = max(0.2 * sw, min(0.9 * sw, rx))
    ry = max(0.12 * sw, min(0.7 * sw, ry))
    A, Bp = A + Fr * cdep, Bp + Fr * cdep
    base = hips or spine_top
    body["proxies"].append({"kind": "caps", "name": "torso", "ba": base.name, "a": A, "bb": spine_top.name,
                            "b": Bp, "rx": rx, "ry": ry, "L": Lr, "F": Fr})
    # cabeza
    if head:
        hp = pts.get("head", [])
        hd = (head.tail_local - head.head_local)
        hdir = hd.normalized() if hd.length > 1e-6 else up
        c, r = head.head_local + hdir * 0.3 * sw, 0.3 * sw
        if len(hp) >= 20:
            c = sum(hp, Vector()) / len(hp)
            r = _pct([(q - c).length for q in hp], 0.8)
        r = max(0.15 * sw, min(0.9 * sw, r))
        body["proxies"].append({"kind": "sphere", "name": "head", "bone": head.name, "c": c, "r": r})
    # muslos
    for sd in ("L", "R"):
        th, ca = B(sd + ".Thigh"), B(sd + ".Calf")
        if not (th and ca):
            continue
        a, b = th.head_local.copy(), ca.head_local.copy()
        r = 0.17 * sw
        tp = pts.get(sd + "thigh", [])
        if len(tp) >= 20:
            r = _pct([(q - _seg_closest(q, a, b)[0]).length for q in tp], 0.7)
        r = max(0.08 * sw, min(0.45 * sw, r))
        body["proxies"].append({"kind": "caps", "name": sd + "thigh", "ba": th.name, "a": a, "bb": th.name, "b": b,
                                "rx": r, "ry": r, "L": None, "F": None})
    return body


def get_body(arm):
    c = _caches["body"].get(arm.name)
    if c is None:
        c = measure_body(arm) or {}
        _caches["body"][arm.name] = c
    return c or None


def posed_proxies(chain, body, scale):
    bones = chain.arm.data.bones
    out = []
    for pr in body["proxies"]:
        if pr["kind"] == "sphere":
            b = bones.get(pr["bone"])
            if b:
                out.append({"kind": "sphere", "name": pr["name"], "c": chain.point(b, pr["c"]), "r": pr["r"] * scale})
        else:
            ba, bb = bones.get(pr["ba"]), bones.get(pr["bb"])
            if not (ba and bb):
                continue
            a, b = chain.point(ba, pr["a"]), chain.point(bb, pr["b"])
            L = F = None
            if pr["L"] is not None:
                D = chain.delta(bb)
                L, F = (D @ pr["L"]).normalized(), (D @ pr["F"]).normalized()
            out.append({"kind": "caps", "name": pr["name"], "a": a, "b": b, "rx": pr["rx"] * scale,
                        "ry": pr["ry"] * scale, "L": L, "F": F})
    return out


def push_out(p, proxies, rad, only=None):
    # Saca el punto p (una esfera de radio rad) fuera de las formas de colision.
    p = p.copy()
    for _ in range(2):
        moved = False
        for pr in proxies:
            if only and pr["name"] not in only:
                continue
            if pr["kind"] == "sphere":
                d = p - pr["c"]
                R = pr["r"] + rad
                if d.length < R:
                    p = pr["c"] + (d.normalized() if d.length > 1e-6 else Vector((0, -1, 0))) * R
                    moved = True
            else:
                c, t = _seg_closest(p, pr["a"], pr["b"])
                o = p - c
                rx, ry = pr["rx"] + rad, pr["ry"] + rad
                if pr["L"] is not None:
                    lat, dep = o.dot(pr["L"]), o.dot(pr["F"])
                    ax = o - pr["L"] * lat - pr["F"] * dep
                    e = math.sqrt((lat / rx) ** 2 + (dep / ry) ** 2 + (ax.length / min(rx, ry)) ** 2)
                else:
                    e = o.length / rx
                if e < 1.0:
                    if e > 1e-6:
                        p = c + o / e
                    else:
                        p = c + (pr["F"] if pr["F"] is not None else Vector((0, -1, 0))) * ry
                    moved = True
        if not moved:
            break
    return p


def solve_arm_ik(chain, s, T, palm_rest, prox, fwd, coll, rad_elbow):
    # IK de dos huesos: lleva la palma del personaje a T conservando el plano del codo y la
    # orientacion de la mano. Si el codo quedaria dentro del cuerpo, se abre hacia fuera.
    arm = chain.arm
    m = bmap(arm)
    bones = arm.data.bones
    bu, bf, bh = (bones.get(m.get("%s.%s" % (s, r)) or "") for r in ("UpperArm", "Forearm", "Hand"))
    if not (bu and bf and bh):
        return
    S, Ec, Wc = chain.head_pos(bu), chain.head_pos(bf), chain.head_pos(bh)
    Wt = T - (chain.point(bh, palm_rest) - Wc)
    l1 = (bf.head_local - bu.head_local).length
    l2 = (bh.head_local - bf.head_local).length
    dv = Wt - S
    if dv.length < 1e-6 or l1 < 1e-6 or l2 < 1e-6:
        return
    dirv = dv.normalized()
    d = max(abs(l1 - l2) + 1e-4, min((l1 + l2) * 0.9995, dv.length))

    def elbow(pole):
        pp = pole - dirv * pole.dot(dirv)
        if pp.length < 1e-6:
            pp = fwd - dirv * fwd.dot(dirv)
        a = (l1 * l1 - l2 * l2 + d * d) / (2.0 * d)
        h = math.sqrt(max(0.0, l1 * l1 - a * a))
        return S + dirv * a + pp.normalized() * h

    E = elbow(Ec - S)
    if coll:
        E2 = push_out(E, prox, rad_elbow, only=("torso", "head"))
        if (E2 - E).length > 1e-5:
            E = elbow(E2 - S)
    W = S + dirv * d
    Rh = chain.pose(bh).copy()
    chain.aim_pole(bu.name, bf.name, bh.name, E - S, W - E, fwd, s + "UpperArm")
    if (W - E).length > 1e-6:
        chain.aim(bf.name, bh.name, (W - E).normalized())
    chain.absolute(bh.name, Rh)


def floor_clamp(chain):
    # Pies sobre el suelo: si al agacharte o inclinarte un pie quedaria bajo el suelo, sube el cuerpo.
    arm = chain.arm
    m = bmap(arm)
    bones = arm.data.bones
    hb = root_bone(arm, m)
    pbh = arm.pose.bones.get(hb.name) if hb else None
    if not pbh:
        return
    up_a = (arm.matrix_world.to_3x3().normalized().inverted() @ Vector((0, 0, 1))).normalized()
    rest_h, cur_h = [], []
    for sd in ("L", "R"):
        for r in ("Foot", "Toe"):
            b = bones.get(m.get("%s.%s" % (sd, r)) or "")
            if b:
                rest_h += [b.head_local.dot(up_a), b.tail_local.dot(up_a)]
                cur_h += [chain.head_pos(b).dot(up_a), chain.point(b, b.tail_local).dot(up_a)]
    if not rest_h:
        return
    lift = min(rest_h) - min(cur_h)
    if lift > 1e-4:
        pbh.location = pbh.location + chain.rr(hb).inverted() @ (up_a * lift)
        if (pbh, "location") not in chain.touched:
            chain.touched.append((pbh, "location"))


def apply_contacts(chain, dt):
    p = bpy.context.scene.fta
    ctx = chain.ctx
    arm = chain.arm
    if ctx is None:
        return
    if p.floor:
        floor_clamp(chain)
    if not (p.contact or p.collision or p.show_collision):
        return
    body = get_body(arm)
    if not body:
        return
    m = bmap(arm)
    bones = arm.data.bones
    pt, ok, Roi, mir = ctx["pt"], ctx["ok"], ctx["Roi"], ctx["mir"]
    fwd = (Roi @ ctx["F"]).normalized()
    prox = posed_proxies(chain, body, p.collision_margin)
    sw_c = body["sw"]
    rad_hand, rad_elbow = 0.09 * sw_c, 0.07 * sw_c

    def U(i):
        return Roi @ pt(i)

    def side(o):
        return ("R" if o == 0 else "L") if mir else ("L" if o == 0 else "R")

    def C(role):
        b = bones.get(m.get(role) or "")
        return chain.head_pos(b) if b else None

    def palm_rest(sd):
        hb = bones.get(m.get(sd + ".Hand") or "")
        mid = bones.get(m.get(sd + ".Middle1") or "")
        if not hb:
            return None
        return mid.head_local.copy() if mid else hb.tail_local.copy()

    lines = []
    if ok(11, 12):
        sh_u, hp_u = (U(11) + U(12)) / 2, (U(23) + U(24)) / 2
        sw_u = (U(11) - U(12)).length
        shL, shR = C("L.UpperArm"), C("R.UpperArm")
        if sw_u > 1e-3 and shL and shR:
            k = sw_c / sw_u
            sh_c = (shL + shR) / 2
            thL, thR = C("L.Thigh"), C("R.Thigh")
            hp_c = (thL + thR) / 2 if (thL and thR) else (C("Hips") or sh_c - fwd.cross(shL - shR).normalized() * sw_c)
            # puntos del cuerpo: (tuyo, del personaje, escala, radio de influencia)
            anchors = []
            for f in (0.3, 0.65, 1.0):
                anchors.append((sh_u.lerp(hp_u, f), sh_c.lerp(hp_c, f), k, 0.45 * sw_u))
            head_pr = next((x for x in prox if x["name"] == "head"), None)
            if head_pr and ok(7, 8):
                hu = (U(7) + U(8)) / 2
                ru = max(1e-3, 0.65 * (U(7) - U(8)).length)
                anchors.append((hu, head_pr["c"], head_pr["r"] / ru, ru))
                nk_c = C("Neck") or sh_c.lerp(head_pr["c"], 0.35)
                anchors.append((sh_u.lerp(hu, 0.35), nk_c, k, 0.25 * sw_u))
            for o in (0, 1):
                sd = side(o)
                c_sh = C(sd + ".UpperArm")
                if c_sh:
                    anchors.append((U(11 + o), c_sh, k, 0.22 * sw_u))
                c_kn = C(sd + ".Calf")
                if c_kn and ok(25 + o):
                    anchors.append((U(25 + o), c_kn, k, 0.2 * sw_u))
            # palmas FK de los dos lados (antes de mover nada)
            fk = {}
            for o in (0, 1):
                sd = side(o)
                pr_ = palm_rest(sd)
                hb = bones.get(m.get(sd + ".Hand") or "")
                if pr_ is not None and hb and ok(15 + o, 17 + o, 19 + o):
                    fk[o] = (sd, pr_, chain.point(hb, pr_), (U(17 + o) + U(19 + o)) / 2)
            for o, (sd, pr_, fk_c, pu) in fk.items():
                anc = list(anchors)
                if (1 - o) in fk:
                    anc.append((fk[1 - o][3], fk[1 - o][2], k, 0.2 * sw_u))
                wsum, tsum, wmax = 0.0, Vector(), 0.0
                for au, ac, sc_, rad in anc:
                    dn = (pu - au).length / max(1e-4, rad * p.contact_reach)
                    c = max(0.0, min(1.0, 2.0 - dn))
                    if c <= 0.0:
                        continue
                    c = c * c * (3.0 - 2.0 * c)
                    wsum += c * c
                    tsum += (ac + (pu - au) * sc_) * (c * c)
                    wmax = max(wmax, c)
                w_prev = _contact_w.get(sd, 0.0)
                w = w_prev + ((wmax if p.contact else 0.0) - w_prev) * _alpha(0.55, dt)
                _contact_w[sd] = w
                T = fk_c.lerp(tsum / wsum, w) if (wsum > 0.0 and w > 1e-3) else fk_c.copy()
                if p.collision:
                    T = push_out(T, prox, rad_hand * p.collision_margin)
                if (T - fk_c).length > 1e-4:
                    solve_arm_ik(chain, sd, T, pr_, prox, fwd, p.collision, rad_elbow * p.collision_margin)
                if p.show_collision:
                    lines += _sphere_lines(T, rad_hand * p.collision_margin, 8)
    if p.show_collision:
        for pr in prox:
            if pr["kind"] == "sphere":
                lines += _sphere_lines(pr["c"], pr["r"], 24)
            else:
                lines += _caps_lines(pr)
        Mw = arm.matrix_world
        _draw["lines"] = [tuple(Mw @ v) for v in lines]
    else:
        _draw["lines"] = []


def _ring(c, u, v, ru, rv, n):
    pts = [c + u * (ru * math.cos(2 * math.pi * i / n)) + v * (rv * math.sin(2 * math.pi * i / n)) for i in range(n)]
    out = []
    for i in range(n):
        out += [pts[i], pts[(i + 1) % n]]
    return out


def _sphere_lines(c, r, n):
    X, Y, Z = Vector((1, 0, 0)), Vector((0, 1, 0)), Vector((0, 0, 1))
    return _ring(c, X, Y, r, r, n) + _ring(c, Y, Z, r, r, n) + _ring(c, X, Z, r, r, n)


def _caps_lines(pr):
    a, b = pr["a"], pr["b"]
    ax = (b - a).normalized() if (b - a).length > 1e-6 else Vector((0, 0, 1))
    L = pr["L"] if pr["L"] is not None else ax.orthogonal().normalized()
    F = pr["F"] if pr["F"] is not None else ax.cross(L).normalized()
    out = _ring(a, L, F, pr["rx"], pr["ry"], 24) + _ring(b, L, F, pr["rx"], pr["ry"], 24)
    for u in (L * pr["rx"], -L * pr["rx"], F * pr["ry"], -F * pr["ry"]):
        out += [a + u, b + u]
    return out


def _draw_collision():
    try:
        if not _running or not _draw["lines"]:
            return
        import gpu
        from gpu_extras.batch import batch_for_shader
        sh = gpu.shader.from_builtin("UNIFORM_COLOR")
        batch = batch_for_shader(sh, "LINES", {"pos": _draw["lines"]})
        gpu.state.blend_set("ALPHA")
        gpu.state.line_width_set(1.5)
        sh.uniform_float("color", (0.21, 0.88, 0.73, 0.8))
        batch.draw(sh)
        gpu.state.line_width_set(1.0)
        gpu.state.blend_set("NONE")
    except Exception:
        pass


# ----------------------------------------------------------------- pose T
def go_tpose():
    p = bpy.context.scene.fta
    arm = get_armature(p)
    if arm:
        for pb in arm.pose.bones:
            pb.location = (0, 0, 0)
            pb.rotation_quaternion = (1, 0, 0, 0)
            pb.rotation_euler = (0, 0, 0)
            pb.scale = (1, 1, 1)
        # el reposo de muchos modelos es una pose A: se suben los brazos a la horizontal
        m = bmap(arm)
        L, F = char_axes(arm)
        Roi = arm.matrix_world.to_3x3().normalized().inverted()
        ch = Chain(arm, 0.0)
        for s, sign in (("L", 1), ("R", -1)):
            d = Roi @ (L * sign)
            for r, c in (("UpperArm", "Forearm"), ("Forearm", "Hand"), ("Hand", "Middle1")):
                a = m.get("%s.%s" % (s, r))
                if a:
                    ch.aim(a, m.get("%s.%s" % (s, c)), d)
    for obj in face_meshes(p):
        if not obj.data.shape_keys:
            continue
        for key in driven_keys(obj):
            kb = obj.data.shape_keys.key_blocks.get(key)
            if kb:
                kb.value = 0.0
    _current.clear()
    _twist.clear()
    _contact_w.clear()
    _oe.clear()
    _gate.clear()
    _written.clear()
    _calib.reset_pose()


def toggle_tpose():
    if _hold["on"]:
        _hold["on"] = False
    else:
        _hold["on"] = True
        go_tpose()


# ------------------------------------------------------------- bucle principal
def begin_calibration():
    # Se olvida la calibracion y durante CALIB_FRAMES cuadros se promedia tu pose neutra.
    _calib["R0"] = None
    _calib["t0"] = None
    _twist.clear()
    _vis_on.clear()
    reset_room(False)
    _cal_acc.update(n=CALIB_FRAMES, B={}, cnt=0, q=None, t=None,
                    face=bpy.context.scene.fta.mode != "BODY")


def _calib_step(latest):
    if _cal_acc["n"] <= 0:
        return
    if _cal_acc["face"] and latest:
        for k, v in latest.items():
            _cal_acc["B"][k] = _cal_acc["B"].get(k, 0.0) + v
        _cal_acc["cnt"] = _cal_acc.get("cnt", 0) + 1
    _cal_acc["n"] -= 1
    if _cal_acc["n"] > 0:
        return
    cnt = _cal_acc.get("cnt", 0)
    if _cal_acc["face"] and cnt:
        _calib["B"] = {k: v / cnt for k, v in _cal_acc["B"].items()}
    if _cal_acc["q"] is not None:
        # OJO: Vector.normalized() en 4D deja la 4a componente sin tocar (asi lo documenta mathutils);
        # la media de rotaciones se normaliza como cuaternion.
        q = Quaternion(tuple(_cal_acc["q"]))
        q.normalize()
        _calib["R0"] = q.to_matrix()
        _calib["t0"] = _cal_acc["t"] / max(1, cnt)
    _cal_acc.update(B={}, q=None, t=None, cnt=0)


def _oe_filter(key, v, t, minc, beta, dc=1.0):
    # Filtro One Euro en Blender (segunda etapa): sobre el valor FINAL de cada hueso y shape key.
    st = _oe.get(key)
    if st is None or len(st[0]) != len(v) or t <= st[2] or t - st[2] > 0.5:
        _oe[key] = [list(v), [0.0] * len(v), t]
        return list(v)
    x, dx, t0 = st
    dt = t - t0
    ad = _a_cut(dc, dt)
    for i in range(len(v)):
        dx[i] += ad * ((v[i] - x[i]) / dt - dx[i])
        x[i] += _a_cut(minc + beta * abs(dx[i]), dt) * (v[i] - x[i])
    st[2] = t
    return list(x)


def _a_cut(c, dt):
    r = 2.0 * math.pi * c * dt
    return r / (r + 1.0)


def _gate_val(key, v, band):
    # Retencion: si el cambio es menor que "band" la salida no se mueve; si lo supera, avanza el exceso.
    g = _gate.get(key)
    if g is None or band <= 0.0:
        _gate[key] = v
        return v
    d = v - g
    if abs(d) > band:
        g = v - band if d > 0 else v + band
        _gate[key] = g
    return g


def _gate_quat(key, q, band):
    g = _gate.get(key)
    if g is None or band <= 0.0:
        _gate[key] = q.copy()
        return q
    ang = g.rotation_difference(q).angle
    if ang > band:
        g = g.slerp(q, (ang - band) / ang)
        _gate[key] = g
    return g.copy()


def _gate_vec(key, v, band):
    g = _gate.get(key)
    if g is None or band <= 0.0:
        _gate[key] = v.copy()
        return v
    d = v - g
    if d.length > band:
        g = v - d.normalized() * band
        _gate[key] = g
    return g.copy()


def stabilize(touched, face_on, ts):
    p = bpy.context.scene.fta
    k = STAB.get(p.stability, STAB["HIGH"])[0]
    gk, gr, gl = GATE.get(p.stability, GATE["HIGH"])
    seen = set()
    for pb, path in touched:
        key = ("b", pb.id_data.name, pb.name, path)
        if key in seen:
            continue
        seen.add(key)
        pend = _pend.get((pb.id_data.name, pb.name, path))
        v = list(pend[1]) if pend else list(getattr(pb, path))
        if path == "rotation_quaternion":
            st = _oe.get(key)
            if st is not None and sum(a * b for a, b in zip(v, st[0])) < 0.0:
                v = [-a for a in v]
            f = _oe_filter(key, v, ts, 1.5 * k, 1.5)
            n = math.sqrt(sum(a * a for a in f)) or 1.0
            q = _gate_quat(key, Quaternion([a / n for a in f]), gr)
            cur = pb.rotation_quaternion
            if abs(abs(cur.dot(q)) - 1.0) > 1e-9:      # solo si de verdad cambio (no fuerza recalculo)
                pb.rotation_quaternion = q
        elif path == "location":
            loc = _gate_vec(key, Vector(_oe_filter(key, v, ts, 1.5 * k, 0.8)), gl)
            if (pb.location - loc).length_squared > 1e-12:
                pb.location = loc
    # Lo que quedo calculado pero no paso por aqui (no deberia pasar) se escribe tal cual.
    for (an, bn, path), (pb, val) in list(_pend.items()):
        if ("b", an, bn, path) not in seen:
            setattr(pb, path, val)
    _pend.clear()
    if not face_on:
        return
    for obj in face_meshes(p):
        sk = obj.data.shape_keys
        if not sk:
            continue
        blocks = sk.key_blocks
        changed = False
        for kname, srcg, _g, _lo, _hi in rowmap(obj):
            raw_v = _current.get((obj.name, kname))
            if raw_v is None:
                continue
            fast = srcg.startswith("eyeBlink")
            kk = ("k", obj.name, kname)
            if fast:
                f = _oe_filter(kk, [raw_v], ts, 4.0 * k, 6.0)[0]
            else:
                f = _gate_val(kk, _oe_filter(kk, [raw_v], ts, 1.8 * k, 0.8, 0.7)[0], gk)
            # Casi apagada = apagada del todo: Blender se salta las shape keys en 0 (en mallas grandes
            # cada key activa cuesta milisegundos aunque no se note).
            f = 0.0 if f < 0.008 else min(1.0, f)
            last = _written.get(kk)
            if last is not None and abs(last - f) < 0.002:
                continue                       # sin cambio visible: no se toca (no fuerza recalculo)
            kb = blocks.get(kname)
            if kb:
                kb.value = f
                _written[kk] = f
                changed = True
        if changed:
            sk.update_tag()


def process(fr):
    _pend.clear()
    p = bpy.context.scene.fta
    mode = p.mode
    face_on = mode in ("FACE", "BOTH")
    body_on = mode in ("BODY", "BOTH")
    ts = fr["ts"]
    if _state["last_ts"] is not None and ts > _state["last_ts"]:
        _state["dt"] = max(1.0 / 240.0, min(0.25, ts - _state["last_ts"]))
    _state["last_ts"] = ts
    dt = _state["dt"]
    hands = None
    if p.use_hands and fr["hands"]:
        hands = dict(fr["hands"])
        if p.flip_hands:
            hands = {("R" if k == "L" else "L"): v for k, v in hands.items()}
    skip = {bone_side(k, p.mirror) for k in hands} if hands else set()
    touched = []
    chain = None
    vals = None
    latest = fr["latest"]
    if face_on and latest:
        vals = apply_face(latest, dt, write=False)   # el valor final lo escribe stabilize()
    if body_on and fr["pose"]:
        chain = apply_body(fr["pose"], fr["vis"], face_on, skip, fr["pn"], dt, fr.get("img"), ts)
    if hands:
        arm = get_armature(p)
        if arm:
            if chain is None:
                chain = Chain(arm, p.smoothing, dt)
                chain.defer = True
            apply_hands(chain, hands)
    if chain is not None:
        touched.extend(chain.touched)
    m = fr["matrix"]
    if face_on and m and (p.head_rot or p.head_pos):
        apply_head(m, chain, dt, touched)
    if chain is not None and chain.ctx is not None:
        n0 = len(chain.touched)
        apply_contacts(chain, dt)
        touched.extend(x for x in chain.touched[n0:] if x not in touched)
    if face_on and vals:
        apply_eyes(vals, dt, touched)
    _calib_step(latest if face_on else None)
    stabilize(touched, face_on and bool(latest), ts)
    if _rec["on"]:
        record_frame(touched, ts)


_last_err = {"t": 0.0}


def _log_error():
    # Un error en un cuadro no debe matar el seguimiento: se avisa (maximo cada 5 s) y se sigue.
    tb = traceback.format_exc()
    _info["error"] = tb.strip().splitlines()[-1][:120]
    now = time.time()
    if now - _last_err["t"] > 5.0:
        _last_err["t"] = now
        print("[Face Tracker by Alex] error:\n" + tb)


def poll():
    if not _running:
        return None
    try:
        sc = bpy.context.scene
        while _state["cmds"]:
            c = _state["cmds"].pop(0)
            if c == "calibrate":
                begin_calibration()
            elif c == "record":
                toggle_record()
            elif c == "tpose":
                toggle_tpose()
            elif c.startswith("mode_"):
                sc.fta.mode = c[5:]
            elif c in ("hands_0", "hands_1"):
                sc.fta.use_hands = (c == "hands_1")
            elif c == "range" and _state.get("range_in"):
                set_range(sc, _state.pop("range_in"))
        cdu = _rec.get("cd_until") or 0.0
        if cdu and time.time() >= cdu:
            begin_record()
        if _state.get("audio_q"):
            with _state["lock"]:
                aq, _state["audio_q"] = _state["audio_q"], []
            keep = []
            for fp, ts, t_in in aq:
                if attach_audio(sc, fp, ts):
                    continue
                if time.time() - t_in < 30.0:
                    keep.append((fp, ts, t_in))   # la toma aun no se horneo: se reintenta
                else:
                    _rm(fp)                       # nadie lo reclamo: no se deja basura en disco
                    _net_log("audio sin toma descartado")
            if keep:
                with _state["lock"]:
                    _state["audio_q"] = keep + _state.get("audio_q", [])
        _state["mode"] = sc.fta.mode
        _state["use_hands"] = sc.fta.use_hands
        _state["stab"] = STAB.get(sc.fta.stability, STAB["HIGH"])[0]
        now = time.time()
        if now - _stats["t"] >= 1.0:
            span = max(1e-3, now - _stats["t"])
            _stats["fps"] = (_state["count"] - _stats["c"]) / span
            _stats["afps"] = (_stats["applied"] - _stats["a0"]) / span
            _stats["t"], _stats["c"], _stats["a0"] = now, _state["count"], _stats["applied"]
        # Limite adaptativo: se mide cuanto tarda Blender en recalcular y dibujar el modelo despues de
        # cada cuadro ("ocupado") y se deja siempre ~20% libre para que la interfaz no se trabe.
        tnow = time.perf_counter()
        if _stats["measuring"]:
            gap = max(0.0, tnow - _stats["last_end"] - 1.0 / 120.0)
            _stats["busy"] = gap if _stats["busy"] == 0.0 else _stats["busy"] * 0.8 + gap * 0.2
            _stats["measuring"] = False
        min_iv = 1.0 / max(1, sc.fta.max_fps)
        if sc.fta.auto_throttle:
            min_iv = max(min_iv, (_stats["busy"] + _stats["ms"] / 1000.0) * 1.25)
        pending = []
        if tnow - _stats["last_apply"] >= min_iv:
            with _state["lock"]:
                q = _state["queue"]
                while q:
                    pending.append(q.popleft())
        pending = [f for f in pending if f["seq"] > _state["done_seq"]]
        if pending:
            # En directo solo importa el cuadro mas nuevo. Grabando se aplican todos (hasta ~25 ms de
            # trabajo) para que la toma tenga cada cuadro de la camara aunque el viewport vaya mas lento.
            if not _rec["on"]:
                pending = pending[-1:]
            t0 = time.perf_counter()
            done = 0
            for i, fr in enumerate(pending):
                if _rec["on"] and i < len(pending) - 1 and time.perf_counter() - t0 > 0.06:
                    continue
                if not _hold["on"] and not _state.get("review"):
                    process(fr)
                done += 1
            _state["done_seq"] = pending[-1]["seq"]
            _info["error"] = ""
            ms = (time.perf_counter() - t0) * 1000.0 / max(1, done)
            _stats["ms"] = ms if _stats["ms"] == 0.0 else _stats["ms"] * 0.9 + ms * 0.1
            _stats["applied"] += done
            for w in bpy.context.window_manager.windows:
                for a in w.screen.areas:
                    if a.type == "VIEW_3D":
                        a.tag_redraw()
            _stats["last_apply"] = tnow
            _stats["last_end"] = time.perf_counter()
            _stats["measuring"] = True
    except Exception:
        _log_error()
    # Sin datos (camara apagada o sin conexion) se consulta menos: Blender no gasta CPU en reposo.
    idle = time.time() - _stats.get("last_rx", 0.0) > 1.0 and not _rec["on"] and not _rec.get("cd_until")
    return 1.0 / 20.0 if idle else 1.0 / 120.0


# ----------------------------------------------------------------- operadores
class FTA_OT_start(bpy.types.Operator):
    bl_idname = "fta.start"
    bl_label = "Iniciar servidor"

    def execute(self, context):
        global _running
        if _running:
            return {"CANCELLED"}
        _rec["cd_until"] = 0.0
        try:
            start_servers()
        except OSError as e:
            stop_servers()
            if e.errno in (errno.EADDRINUSE, 10048, getattr(errno, "WSAEADDRINUSE", -1)):
                self.report({"ERROR"}, "El puerto %d ya esta en uso: puede haber otro Blender con el servidor "
                                       "encendido. Detenlo o cierralo e intenta de nuevo" % HTTP_PORT)
            else:
                self.report({"ERROR"}, "No se pudo iniciar el servidor: %s" % e)
            return {"CANCELLED"}
        except Exception as e:
            stop_servers()
            self.report({"ERROR"}, "No se pudo iniciar el servidor: %s" % e)
            return {"CANCELLED"}
        p = context.scene.fta
        obj, arm = find_target(p), get_armature(p)
        if obj:
            rowmap(obj)
        if arm:
            bmap(arm)
        _running = True
        _info["error"] = ""
        if not bpy.app.timers.is_registered(poll):
            # persistent: si no, Blender borra el temporizador al abrir otro .blend y el seguimiento muere
            bpy.app.timers.register(poll, first_interval=0.1, persistent=True)
        return {"FINISHED"}


class FTA_OT_stop(bpy.types.Operator):
    bl_idname = "fta.stop"
    bl_label = "Detener servidor"

    def execute(self, context):
        global _running
        if _rec["on"]:
            stop_record()
        _rec["cd_until"] = 0.0      # una cuenta regresiva pendiente no debe grabar sola al reiniciar
        _running = False
        stop_servers()
        return {"FINISHED"}


class FTA_OT_open_pc(bpy.types.Operator):
    bl_idname = "fta.open_pc"
    bl_label = "Abrir con la webcam de la PC"

    def execute(self, context):
        webbrowser.open("http://localhost:%d/" % HTTP_PORT)
        return {"FINISHED"}


class FTA_OT_open_qr(bpy.types.Operator):
    bl_idname = "fta.open_qr"
    bl_label = "Mostrar QR para el celular"

    def execute(self, context):
        webbrowser.open("http://localhost:%d/qr" % HTTP_PORT)
        return {"FINISHED"}


class FTA_OT_record(bpy.types.Operator):
    bl_idname = "fta.record"
    bl_label = "Grabar / Parar"

    def execute(self, context):
        if not _running:
            self.report({"ERROR"}, "Primero inicia el servidor")
            return {"CANCELLED"}
        toggle_record()
        return {"FINISHED"}


class FTA_OT_calibrate(bpy.types.Operator):
    bl_idname = "fta.calibrate"
    bl_label = "Calibrar"
    bl_description = "Toma tu pose actual como posicion neutra"

    def execute(self, context):
        begin_calibration()
        self.report({"INFO"}, "Calibrando: quedate quieto con cara neutra medio segundo")
        return {"FINISHED"}


class FTA_OT_reset_head(bpy.types.Operator):
    bl_idname = "fta.reset_head"
    bl_label = "Reiniciar cabeza"

    def execute(self, context):
        reset_head()
        return {"FINISHED"}


class FTA_OT_test(bpy.types.Operator):
    bl_idname = "fta.test"
    bl_label = "Probar mapeo"
    bl_description = "Aplica una expresion de prueba (sonrisa, boca abierta, cejas)"

    def execute(self, context):
        p = context.scene.fta
        old = p.smoothing
        p.smoothing = 0.0
        apply_face({"jawOpen": 0.6, "mouthSmileLeft": 1.0, "mouthSmileRight": 1.0,
                    "browOuterUpLeft": 1.0, "browOuterUpRight": 1.0}, raw=False)
        p.smoothing = old
        return {"FINISHED"}


class FTA_OT_reset_face(bpy.types.Operator):
    bl_idname = "fta.reset_face"
    bl_label = "Reiniciar cara"

    def execute(self, context):
        p = context.scene.fta
        old = p.smoothing
        p.smoothing = 0.0
        apply_face({})
        p.smoothing = old
        return {"FINISHED"}


class FTA_OT_tpose(bpy.types.Operator):
    bl_idname = "fta.tpose"
    bl_label = "Pose T"
    bl_description = "Devuelve al personaje a la pose T y pausa el seguimiento. Pulsalo otra vez para reanudar"

    def execute(self, context):
        toggle_tpose()
        return {"FINISHED"}


class FTA_OT_detect(bpy.types.Operator):
    bl_idname = "fta.detect"
    bl_label = "Detectar huesos y shape keys"
    bl_description = "Reconoce automaticamente los huesos y shape keys de este modelo (borra los cambios manuales)"

    def execute(self, context):
        p = context.scene.fta
        _caches["target"] = None
        _caches["retry"] = 0.0
        _caches["arm"] = None
        _caches["arm_retry"] = 0.0
        obj, arm = find_target(p), get_armature(p)
        msg = []
        if obj and obj.data.shape_keys:
            _auto_cache.clear()
            _caches.pop("meshes", None)
            n_ok = n_tot = 0
            meshes = face_meshes(p)
            for o in meshes:
                a_, b_ = fill_rows(o)
                n_ok += a_
                n_tot += b_
            msg.append("%d de %d shape keys asignadas en %d malla(s)" % (n_ok, n_tot, len(meshes)))
            nconf = len(driver_conflicts(meshes))
            if nconf:
                msg.append("%d con drivers en conflicto (ver panel Shape keys)" % nconf)
        else:
            msg.append("no hay un objeto con shape keys")
        if arm:
            msg.append("%d huesos en %s" % (fill_bones(arm), arm.name))
        else:
            msg.append("no hay armature")
        self.report({"INFO"}, " | ".join(msg))
        return {"FINISHED"}


# ------------------------------------------------------------------- paneles
class FTA_PT_main(bpy.types.Panel):
    bl_label = "Face Tracker by Alex"
    bl_idname = "FTA_PT_main"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Face Tracker"

    def draw(self, context):
        p = context.scene.fta
        col = self.layout.column(align=True)
        col.prop(p, "mode", expand=True)
        col.prop(p, "stability", text="")
        col.prop(p, "use_hands")
        col.separator()
        col.prop(p, "target")
        obj, arm = find_target(p), get_armature(p)
        nkeys = len(driven_keys(obj, False)) if obj else 0
        ntotal = (len(obj.data.shape_keys.key_blocks) - 1) if obj and obj.data.shape_keys else 0
        nbones = len(bmap(arm, False)) if arm else 0
        col.label(text="Cara: %s (%d de %d shape keys)" % (obj.name if obj else "sin detectar", nkeys, ntotal),
                  icon="SHAPEKEY_DATA")
        col.label(text="Huesos: %s (%d detectados)" % (arm.name if arm else "sin detectar", nbones),
                  icon="BONE_DATA")
        nm = len(face_meshes(p)) if obj else 0
        if nm > 1:
            col.label(text="Moviendo %d mallas del personaje" % nm, icon="MESH_DATA")
        col.operator("fta.detect", icon="VIEWZOOM")
        row = col.row(align=True)
        row.operator("fta.profile_save", text="Guardar perfil", icon="FILE_TICK")
        row.operator("fta.profile_load", text="Cargar perfil", icon="FILEBROWSER")
        col.separator()
        if _hold["on"]:
            col.operator("fta.tpose", text="Reanudar seguimiento", icon="PLAY")
        else:
            col.operator("fta.tpose", text="Volver a pose T", icon="ARMATURE_DATA")
        col.separator()
        if _running:
            col.label(text="Servidor activo", icon="RADIOBUT_ON")
            col.label(text="Recibe %.0f fps · aplica %.0f fps · %.1f ms" % (_stats["fps"], _stats["afps"], _stats["ms"]),
                      icon="GRAPH" if _stats["fps"] >= 20 else "ERROR")
            now_ = time.time()
            via = "WebSocket" if now_ - _stats["ws"] < 2 else ("HTTP" if now_ - _stats["http"] < 2 else "")
            if via:
                col.label(text="Conexion: " + via, icon="LINKED")
            if _info.get("device"):
                col.label(text="Dispositivo: " + _info["device"], icon="DESKTOP")
            busy = _stats["busy"] * 1000.0 + _stats["ms"]
            col.label(text="Blender ocupado %.0f ms por cuadro (max %.0f fps)" % (busy, 1000.0 / max(1.0, busy)),
                      icon="ERROR" if busy > 45 else "INFO")
            row = col.row(align=True)
            row.prop(p, "max_fps", text="Limite")
            row.prop(p, "auto_throttle", text="Auto")
            if busy > 45:
                col.label(text="Modelo pesado: oculta fisicas/subdivision al capturar", icon="INFO")
            if _cal_acc["n"] > 0:
                col.label(text="Calibrando... quedate quieto", icon="TIME")
            if _info["error"]:
                col.label(text="Error: " + _info["error"], icon="ERROR")
            now = time.time()
            live = [(cip, c) for cip, c in list(_clients.items()) if now - c["time"] < 15][-3:]
            if not live:
                col.label(text="Esperando que abras la pagina...", icon="TIME")
            for cip, c in live:
                col.label(text="%s (%s): conectado" % (c["kind"], cip), icon="DOT")
            if _info["https"]:
                col.label(text="Celular: " + _info["phone_url"])
            col.operator("fta.open_pc", icon="VIEW_CAMERA")
            col.operator("fta.open_qr", icon="URL")
            col.separator()
            row = col.row(align=True)
            row.operator("fta.calibrate")
            row.operator("fta.reset_head", text="Reiniciar")
            col.separator()
            if _rec["on"]:
                secs = _rec["samples"][-1][0] if _rec["samples"] else 0.0
                col.label(text="Grabando... %.1f s (%d muestras)" % (secs, _rec["n"]), icon="REC")
                col.operator("fta.record", text="Parar y guardar toma", icon="PAUSE")
            elif _rec.get("cd_until"):
                left = max(0.0, _rec["cd_until"] - time.time())
                col.label(text="Empieza en %d..." % (int(left) + 1), icon="TIME")
                col.operator("fta.record", text="Cancelar", icon="CANCEL")
            else:
                row = col.row(align=True)
                row.operator("fta.record", text="Grabar toma", icon="REC")
                row.prop(p, "rec_countdown", text="")
                if _rec["last"]:
                    col.label(text=_rec["last"], icon="CHECKMARK")
            if _state.get("review"):
                box = col.box()
                box.label(text="Revisando una toma: el directo esta en pausa", icon="PLAY")
                box.operator("fta.take_live", icon="LINKED")
            col.separator()
            col.operator("fta.stop", icon="PAUSE")
        else:
            col.operator("fta.start", icon="PLAY")


class FTA_PT_face(bpy.types.Panel):
    bl_label = "Cara"
    bl_idname = "FTA_PT_face"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Face Tracker"
    bl_parent_id = "FTA_PT_main"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        p = context.scene.fta
        col = self.layout.column()
        col.prop(p, "gain")
        col.prop(p, "smoothing")
        col.prop(p, "mirror")
        col.separator()
        rng = get_range(context.scene)
        box = col.box()
        if rng:
            box.label(text="Rango de expresiones calibrado (%d gestos)" % len(rng), icon="CHECKMARK")
            r_ = box.row(align=True)
            r_.prop(p, "use_range", text="Usar")
            r_.operator("fta.range_clear", text="Borrar", icon="X")
        else:
            box.label(text="Sin rango de expresiones", icon="INFO")
            box.label(text="En la pagina: Calibrar expresiones")
        col.separator()
        col.label(text="Ojos")
        col.prop(p, "blink_full", slider=True)
        col.prop(p, "sync_blink")
        col.prop(p, "eye_bones")
        sub = col.column()
        sub.active = p.eye_bones
        sub.prop(p, "eye_angle")
        row = col.row(align=True)
        row.operator("fta.test")
        row.operator("fta.reset_face", text="Reiniciar")


class FTA_PT_body(bpy.types.Panel):
    bl_label = "Cuerpo"
    bl_idname = "FTA_PT_body"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Face Tracker"
    bl_parent_id = "FTA_PT_main"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        col = self.layout.column()
        col.prop(context.scene.fta, "hip_rot")
        col.prop(context.scene.fta, "flip_depth")
        col.prop(context.scene.fta, "flip_hands")
        col.prop(context.scene.fta, "smoothing")
        col.separator()
        col.prop(context.scene.fta, "elbow_plane")
        col.prop(context.scene.fta, "wrist_pose")
        col.label(text="Visibilidad de articulaciones")
        row = col.row(align=True)
        row.prop(context.scene.fta, "vis_on", text="Entrar", slider=True)
        row.prop(context.scene.fta, "vis_off", text="Salir", slider=True)
        col.label(text="Aleja la camara para ver tu cuerpo entero.")


class FTA_PT_head(bpy.types.Panel):
    bl_label = "Cabeza"
    bl_idname = "FTA_PT_head"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Face Tracker"
    bl_parent_id = "FTA_PT_main"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        p = context.scene.fta
        col = self.layout.column()
        col.prop(p, "armature")
        col.prop(p, "head_rot")
        col.prop(p, "head_pos")
        col.prop(p, "rot_gain")
        col.prop(p, "pos_gain")
        col.label(text="Modo Rostro: solo se mueve el cuello.")
        col.prop(p, "neck_share")


def _edit_mesh(context):
    # Malla cuyas shape keys se muestran: la activa si es del personaje, si no la principal.
    p = context.scene.fta
    meshes = face_meshes(p)
    ao = context.active_object
    if ao and ao in meshes:
        return ao, meshes
    return (meshes[0] if meshes else None), meshes


def _row_visible(p, it):
    if p.key_only_mapped and it.src == "NONE":
        return False
    f = p.key_filter.strip().lower()
    return not f or f in it.name.lower() or f in it.src.lower()


class FTA_OT_mute_drivers(bpy.types.Operator):
    bl_idname = "fta.mute_drivers"
    bl_label = "Silenciar drivers en conflicto"
    bl_description = ("Silencia (no borra) los drivers que pisan las shape keys que mueve el tracking. "
                      "Se pueden reactivar en el editor de drivers")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        conf = driver_conflicts(face_meshes(context.scene.fta))
        for _o, fc in conf:
            fc.mute = True
        self.report({"INFO"}, "%d drivers silenciados" % len(conf))
        return {"FINISHED"}


class FTA_PT_keymap(bpy.types.Panel):
    bl_label = "Shape keys del modelo"
    bl_idname = "FTA_PT_keymap"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Face Tracker"
    bl_parent_id = "FTA_PT_main"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        p = context.scene.fta
        obj, meshes = _edit_mesh(context)
        lay = self.layout
        if not obj or not obj.data.shape_keys:
            lay.label(text="No hay un objeto con shape keys")
            return
        lay.prop(p, "all_meshes")
        tot_map = tot = 0
        for o in meshes:
            if o.data.shape_keys:
                tot += len(o.data.shape_keys.key_blocks) - 1
                tot_map += len(driven_keys(o, False))
        lay.label(text="%d mallas, %d de %d shape keys asignadas" % (len(meshes), tot_map, tot), icon="SHAPEKEY_DATA")
        if len(meshes) > 1:
            lay.label(text="Selecciona otra malla del personaje para editar la suya", icon="INFO")
        conf = driver_conflicts(meshes)
        if conf:
            box = lay.box()
            box.label(text="%d shape keys tienen drivers que pisan el tracking" % len(conf), icon="ERROR")
            box.operator("fta.mute_drivers", icon="DRIVER")
        if len(obj.fta_rows) == 0:
            lay.label(text="Pulsa Detectar huesos y shape keys")
            return
        row = lay.row(align=True)
        row.prop(p, "key_filter", text="", icon="VIEWZOOM")
        row.prop(p, "key_only_mapped", text="", icon="FILTER")
        col = lay.column(align=True)
        col.label(text="%s: que gesto mueve cada shape key" % obj.name)
        shown = 0
        for it in obj.fta_rows:
            if not _row_visible(p, it):
                continue
            shown += 1
            if shown > 400:
                col.label(text="... usa el buscador para ver el resto")
                break
            sp = col.split(factor=0.5, align=True)
            sp.label(text=it.name, icon="CHECKBOX_HLT" if it.src != "NONE" else "CHECKBOX_DEHLT")
            sp.prop(it, "src", text="")


class FTA_PT_keyfine(bpy.types.Panel):
    bl_label = "Ajuste fino"
    bl_idname = "FTA_PT_keyfine"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Face Tracker"
    bl_parent_id = "FTA_PT_keymap"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        p = context.scene.fta
        obj, _m = _edit_mesh(context)
        if not obj or not obj.data.shape_keys:
            return
        col = self.layout.column(align=True)
        col.label(text="Fuerza, y el rango del gesto que la activa")
        for it in obj.fta_rows:
            if it.src == "NONE" or not _row_visible(p, it):
                continue
            col.label(text=it.name)
            r = col.row(align=True)
            r.prop(it, "gain", text="x")
            r.prop(it, "lo", text="de")
            r.prop(it, "hi", text="a")


class FTA_PT_bonemap(bpy.types.Panel):
    bl_label = "Mapeo de huesos"
    bl_idname = "FTA_PT_bonemap"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Face Tracker"
    bl_parent_id = "FTA_PT_main"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        arm = get_armature(context.scene.fta)
        if not arm:
            self.layout.label(text="No hay armature")
            return
        if len(arm.fta_bones) == 0:
            self.layout.label(text="Pulsa Detectar huesos y shape keys")
            return
        col = self.layout.column(align=True)
        col.label(text="Cada funcion -> hueso de %s" % arm.name)
        for it in arm.fta_bones:
            if it.name[-1].isdigit() and "." in it.name:
                continue
            col.prop_search(it, "target", arm.data, "bones", text=role_label(it.name))


class FTA_PT_fingermap(bpy.types.Panel):
    bl_label = "Dedos"
    bl_idname = "FTA_PT_fingermap"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Face Tracker"
    bl_parent_id = "FTA_PT_bonemap"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        arm = get_armature(context.scene.fta)
        if not arm or len(arm.fta_bones) == 0:
            return
        col = self.layout.column(align=True)
        for it in arm.fta_bones:
            if it.name[-1].isdigit() and "." in it.name:
                col.prop_search(it, "target", arm.data, "bones", text=role_label(it.name))


class FTA_OT_floor(bpy.types.Operator):
    bl_idname = "fta.floor"
    bl_label = "Analizar suelo de nuevo"
    bl_description = ("Olvida el suelo detectado y lo vuelve a medir. Ponte de pie, quieto y de cuerpo entero "
                      "(con los pies a la vista) un par de segundos; luego camina un poco para refinarlo")

    def execute(self, context):
        reset_room(True)
        self.report({"INFO"}, "Analizando el suelo: de pie, quieto y con los pies a la vista")
        return {"FINISHED"}


class FTA_PT_takes(bpy.types.Panel):
    bl_label = "Tomas"
    bl_idname = "FTA_PT_takes"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Face Tracker"
    bl_parent_id = "FTA_PT_main"

    def draw(self, context):
        sc = context.scene
        p = sc.fta
        lay = self.layout
        if not len(sc.fta_takes):
            lay.label(text="Aun no hay tomas. Pulsa Grabar toma.", icon="INFO")
            return
        lay.template_list("FTA_UL_takes", "", sc, "fta_takes", sc, "fta_take_idx", rows=3)
        tk = _cur_take(sc)
        if tk is None:
            return
        lay.label(text=tk.info or "", icon="TIME")
        row = lay.row(align=True)
        row.operator("fta.take_use", icon="PLAY")
        row.operator("fta.take_live", text="Directo", icon="LINKED")
        row.operator("fta.take_delete", text="", icon="TRASH")
        box = lay.box()
        box.label(text="Limpiar (crea una copia, sin retraso)", icon="SMOOTHCURVE")
        r2 = box.row(align=True)
        r2.prop(p, "clean_strength")
        r2.prop(p, "clean_reduce", text="Reducir")
        box.operator("fta.take_clean", icon="BRUSH_DATA")
        row = lay.row(align=True)
        row.operator("fta.take_export", text="FBX", icon="EXPORT").fmt = "FBX"
        row.operator("fta.take_export", text="BVH", icon="EXPORT").fmt = "BVH"
        if tk.audio:
            lay.label(text="Audio en la linea de tiempo: " + tk.audio, icon="SPEAKER")
        if not bpy.data.filepath and any(t.audio for t in sc.fta_takes):
            lay.label(text="Guarda el .blend para conservar el audio", icon="ERROR")


class FTA_PT_walk(bpy.types.Panel):
    bl_label = "Caminar y suelo"
    bl_idname = "FTA_PT_walk"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Face Tracker"
    bl_parent_id = "FTA_PT_main"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        p = context.scene.fta
        col = self.layout.column()
        col.prop(p, "hip_move", text="Mover el cuerpo por el espacio")
        sub = col.column()
        sub.active = p.hip_move
        sub.prop(p, "root_mode", text="")
        if p.root_mode == "WALK":
            sub.prop(p, "walk_scale")
            sub.prop(p, "walk_vertical")
            sub.prop(p, "foot_lock")
            sub.prop(p, "cam_fov")
            st = _room.get("status")
            box = sub.box()
            if not st:
                box.label(text="Suelo: esperando ver tu cuerpo", icon="TIME")
            elif not st["ok"]:
                box.label(text="Suelo: analizando... de pie y quieto", icon="TIME")
            else:
                ang = math.degrees(Vector(st["n"]).angle(Vector((0, -1, 0))))
                box.label(text="Suelo listo (camara inclinada %.0f grados)" % ang, icon="CHECKMARK")
                box.label(text="Estas a %.1f m de la camara" % st["dist"])
                c = st["c"]
                box.label(text="Apoyo: pie izq %s · pie der %s" % ("SI" if c[0] else "no", "SI" if c[1] else "no"))
            sub.operator("fta.floor", icon="VIEW_ORTHO")
            sub.label(text="Calibrar fija tu posicion de inicio en la habitacion.", icon="INFO")
        else:
            sub.prop(p, "hip_gain")


class FTA_OT_measure(bpy.types.Operator):
    bl_idname = "fta.measure"
    bl_label = "Medir cuerpo"
    bl_description = "Mide la malla del personaje para crear su cuerpo de colision (cabeza, torso y muslos)"

    def execute(self, context):
        arm = get_armature(context.scene.fta)
        if not arm:
            self.report({"ERROR"}, "No hay armature")
            return {"CANCELLED"}
        _caches["body"].pop(arm.name, None)
        body = get_body(arm)
        if not body:
            self.report({"ERROR"}, "Faltan huesos de brazos/columna en el mapeo")
            return {"CANCELLED"}
        self.report({"INFO"}, "Cuerpo %s: %d formas de colision" %
                    ("medido de la malla" if body["measured"] else "estimado por los huesos", len(body["proxies"])))
        return {"FINISHED"}


class FTA_PT_contact(bpy.types.Panel):
    bl_label = "Contactos y colision"
    bl_idname = "FTA_PT_contact"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Face Tracker"
    bl_parent_id = "FTA_PT_main"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        p = context.scene.fta
        col = self.layout.column()
        col.prop(p, "contact")
        sub = col.column()
        sub.active = p.contact
        sub.prop(p, "contact_reach")
        col.separator()
        col.prop(p, "collision")
        sub = col.column()
        sub.active = p.collision
        sub.prop(p, "collision_margin")
        col.prop(p, "floor")
        col.separator()
        row = col.row(align=True)
        row.prop(p, "show_collision", toggle=True, icon="HIDE_OFF")
        row.operator("fta.measure", icon="MOD_MESHDEFORM")
        arm = get_armature(p)
        body = _caches["body"].get(arm.name) if arm else None
        if body:
            col.label(text="Cuerpo %s" % ("medido de la malla" if body["measured"] else "estimado (sin malla)"),
                      icon="CHECKMARK" if body["measured"] else "INFO")
        col.label(text="Funciona en modo Cuerpo o Los dos.")


class FTA_UL_takes(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_prop, index=0):
        row = layout.row(align=True)
        row.prop(item, "name", text="", emboss=False, icon="ACTION")
        if item.audio:
            row.label(text="", icon="SPEAKER")
        row.label(text="%d-%d" % (item.f0, item.f1))


def _cur_take(sc):
    if 0 <= sc.fta_take_idx < len(sc.fta_takes):
        return sc.fta_takes[sc.fta_take_idx]
    return None


class FTA_OT_take_use(bpy.types.Operator):
    bl_idname = "fta.take_use"
    bl_label = "Ver toma"
    bl_description = "Pone esta toma en el personaje para revisarla (el directo se pausa)"

    def execute(self, context):
        tk = _cur_take(context.scene)
        if not tk:
            return {"CANCELLED"}
        apply_take(context.scene, tk)
        return {"FINISHED"}


class FTA_OT_take_live(bpy.types.Operator):
    bl_idname = "fta.take_live"
    bl_label = "Volver al directo"
    bl_description = "Quita la toma del personaje (no se borra) y vuelve a seguir la camara"

    def execute(self, context):
        release_takes(context.scene)
        _state["review"] = False
        _oe.clear()
        _gate.clear()
        _written.clear()
        return {"FINISHED"}


class FTA_OT_take_delete(bpy.types.Operator):
    bl_idname = "fta.take_delete"
    bl_label = "Borrar toma"
    bl_description = "Borra la toma: su animacion y su audio"
    bl_options = {"REGISTER", "UNDO"}

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(self, event)

    def execute(self, context):
        sc = context.scene
        tk = _cur_take(sc)
        if not tk:
            return {"CANCELLED"}
        for _ob, idb, an in _take_parts(tk):
            act = bpy.data.actions.get(an)
            ad = idb.animation_data
            if ad is not None and ad.action is not None and ad.action.name == an:
                ad.action = None
            if act is not None:
                bpy.data.actions.remove(act)
        strip = _audio_strip(sc, tk)
        if strip is not None:
            _strips(sc).remove(strip)
        sc.fta_takes.remove(sc.fta_take_idx)
        sc.fta_take_idx = min(sc.fta_take_idx, len(sc.fta_takes) - 1)
        return {"FINISHED"}


def action_fcurves(act):
    # Todas las F-curves de una accion (Blender 4.4+ con capas/slots, o el formato antiguo).
    out = []
    layers = getattr(act, "layers", None)
    if layers is not None and len(layers):
        for L in layers:
            for st in L.strips:
                for cb in getattr(st, "channelbags", []):
                    out.extend(cb.fcurves)
        return out
    return list(getattr(act, "fcurves", []))


def _gauss_zero_phase(vals, sigma):
    # Suavizado gaussiano centrado: mira hacia atras Y hacia adelante, por eso no agrega retraso.
    if sigma <= 0.0 or len(vals) < 3:
        return list(vals)
    r = max(1, int(math.ceil(sigma * 3.0)))
    ker = [math.exp(-0.5 * (k / sigma) ** 2) for k in range(-r, r + 1)]
    n = len(vals)
    out = []
    for i in range(n):
        acc = wsum = 0.0
        for j, w in enumerate(ker):
            q = i + j - r
            q = -q if q < 0 else (2 * (n - 1) - q if q >= n else q)   # borde en espejo
            q = max(0, min(n - 1, q))
            acc += vals[q] * w
            wsum += w
        out.append(acc / wsum)
    return out


def _rdp(pts, tol):
    # Ramer-Douglas-Peucker: quita los keyframes que una recta entre vecinos ya reproduce (error < tol).
    if tol <= 0.0 or len(pts) < 3:
        return list(range(len(pts)))
    keep = {0, len(pts) - 1}
    stack = [(0, len(pts) - 1)]
    while stack:
        a, b = stack.pop()
        (xa, ya), (xb, yb) = pts[a], pts[b]
        best, bi = 0.0, -1
        for i in range(a + 1, b):
            x, y = pts[i]
            t = (x - xa) / (xb - xa) if xb != xa else 0.0
            e = abs(y - (ya + (yb - ya) * t))
            if e > best:
                best, bi = e, i
        if best > tol and bi > 0:
            keep.add(bi)
            stack += [(a, bi), (bi, b)]
    return sorted(keep)


def clean_action(act, sigma, tol):
    fcs = action_fcurves(act)
    data = {}
    for fc in fcs:
        n = len(fc.keyframe_points)
        if n < 3:
            continue
        co = [0.0] * (2 * n)
        fc.keyframe_points.foreach_get("co", co)
        data[fc] = (co[0::2], co[1::2])
    # Suavizado (los cuaterniones se suavizan juntos y se re-normalizan)
    groups = {}
    for fc in data:
        groups.setdefault(fc.data_path, []).append(fc)
    sm = {}
    for path, fl in groups.items():
        for fc in fl:
            sm[fc] = _gauss_zero_phase(data[fc][1], sigma)
        if path.endswith("rotation_quaternion") and len(fl) == 4:
            fl = sorted(fl, key=lambda f: f.array_index)
            n = min(len(sm[f]) for f in fl)
            for i in range(n):
                q = [sm[f][i] for f in fl]
                L = math.sqrt(sum(c * c for c in q)) or 1.0
                for f, c in zip(fl, q):
                    sm[f][i] = c / L
    # Reduccion de keyframes y escritura
    removed = total = 0
    for fc, (xs, _ys) in data.items():
        ys = sm[fc]
        idx = _rdp(list(zip(xs, ys)), tol)
        total += len(xs)
        removed += len(xs) - len(idx)
        kps = fc.keyframe_points
        kps.clear()
        kps.add(len(idx))
        flat = []
        for i in idx:
            flat += [xs[i], ys[i]]
        kps.foreach_set("co", flat)
        if tol > 0.0:
            for kp in kps:
                kp.interpolation = "BEZIER"
                kp.handle_left_type = kp.handle_right_type = "AUTO_CLAMPED"
        else:
            kps.foreach_set("interpolation", [1] * len(idx))
        fc.update()
    return removed, total


class FTA_OT_take_clean(bpy.types.Operator):
    bl_idname = "fta.take_clean"
    bl_label = "Limpiar toma"
    bl_description = ("Crea una copia de la toma suavizada sin retraso (mira antes y despues de cada frame) "
                      "y con menos keyframes. La original no se toca")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        sc = context.scene
        p = sc.fta
        tk = _cur_take(sc)
        if not tk:
            return {"CANCELLED"}
        name = tk.name + "_limpia"
        used = {t.name for t in sc.fta_takes}
        k = 2
        while name in used:
            name = "%s_limpia%d" % (tk.name, k)
            k += 1
        new = sc.fta_takes.add()
        new.name = name
        new.f0, new.f1, new.t0, new.arm_name = tk.f0, tk.f1, tk.t0, tk.arm_name
        removed = total = 0
        keys = []
        for ob, idb, an in _take_parts(tk):
            src = bpy.data.actions.get(an)
            if src is None:
                continue
            cp = src.copy()
            cp.name = an.replace(tk.name, name, 1)
            cp.use_fake_user = True
            cp["fta_take"] = name
            r_, t_ = clean_action(cp, p.clean_strength, p.clean_reduce)
            removed += r_
            total += t_
            if idb is ob and ob.type == "ARMATURE":
                new.arm_action = cp.name
            else:
                keys.append("%s|%s" % (ob.name, cp.name))
        new.key_actions = ";".join(keys)
        pct = 100.0 * removed / max(1, total)
        new.info = "Limpia de %s · %.0f%% menos keyframes" % (tk.name, pct)
        sc.fta_take_idx = len(sc.fta_takes) - 1
        apply_take(sc, new)
        self.report({"INFO"}, "%s creada (%.0f%% menos keyframes)" % (name, pct))
        return {"FINISHED"}


class FTA_OT_take_export(bpy.types.Operator, ExportHelper):
    bl_idname = "fta.take_export"
    bl_label = "Exportar toma"
    bl_description = "Exporta la toma seleccionada: FBX (huesos y shape keys, para Unity/Unreal) o BVH (solo huesos)"
    filename_ext = ".fbx"
    filter_glob: StringProperty(default="*.fbx;*.bvh", options={"HIDDEN"})
    fmt: EnumProperty(name="Formato", items=[("FBX", "FBX", ""), ("BVH", "BVH", "")], default="FBX")

    def check(self, context):
        return False   # la extension la decide el formato (FBX o BVH), no se corrige sola

    def invoke(self, context, event):
        tk = _cur_take(context.scene)
        base = bpy.path.clean_name(tk.name if tk else "toma")
        self.filepath = base + (".bvh" if self.fmt == "BVH" else ".fbx")
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        sc = context.scene
        tk = _cur_take(sc)
        if not tk:
            self.report({"ERROR"}, "No hay toma seleccionada")
            return {"CANCELLED"}
        arm = bpy.data.objects.get(tk.arm_name) if tk.arm_name else get_armature(sc.fta)
        parts = _take_parts(tk)
        meshes = [ob for ob, idb, _a in parts if ob.type == "MESH"]
        if arm is None and not meshes:
            self.report({"ERROR"}, "La toma no tiene objetos")
            return {"CANCELLED"}
        apply_take(sc, tk)
        if context.object and context.object.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        prev_sel = [o for o in context.view_layer.objects if o.select_get()]
        prev_act = context.view_layer.objects.active
        for o in prev_sel:
            o.select_set(False)
        objs = ([arm] if arm else []) + [m for m in meshes if m is not arm]
        if arm is not None:
            objs += [o for o in arm.children if o.type == "MESH" and o not in objs]
        for o in objs:
            o.select_set(True)
        context.view_layer.objects.active = arm or objs[0]
        fp = bpy.path.ensure_ext(self.filepath, ".bvh" if self.fmt == "BVH" else ".fbx")
        try:
            if self.fmt == "BVH":
                if arm is None:
                    raise RuntimeError("BVH necesita un esqueleto")
                bpy.ops.export_anim.bvh(filepath=fp, frame_start=tk.f0, frame_end=tk.f1, root_transform_only=False)
            else:
                bpy.ops.export_scene.fbx(filepath=fp, use_selection=True, object_types={"ARMATURE", "MESH"},
                                         bake_anim=True, bake_anim_use_all_actions=False,
                                         bake_anim_use_nla_strips=False, add_leaf_bones=False,
                                         bake_anim_simplify_factor=0.0)
        except Exception as e:
            self.report({"ERROR"}, "No se pudo exportar: %s" % e)
            return {"CANCELLED"}
        finally:
            for o in objs:
                o.select_set(False)
            for o in prev_sel:
                o.select_set(True)
            context.view_layer.objects.active = prev_act
        self.report({"INFO"}, "Exportado: " + fp)
        return {"FINISHED"}


class FTA_OT_range_clear(bpy.types.Operator):
    bl_idname = "fta.range_clear"
    bl_label = "Borrar rango de expresiones"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        set_range(context.scene, None)
        return {"FINISHED"}


# ------------------------------------------------------------ perfiles de personaje
PROFILE_PROPS = ("mirror", "gain", "stability", "blink_full", "sync_blink", "eye_bones", "eye_angle", "head_rot",
                 "head_pos", "pos_gain", "hip_rot", "hip_move", "root_mode", "walk_scale", "foot_lock", "cam_fov",
                 "contact", "contact_reach", "collision", "collision_margin", "floor", "elbow_plane", "wrist_pose",
                 "all_meshes", "use_range")


class FTA_OT_profile_save(bpy.types.Operator, ExportHelper):
    bl_idname = "fta.profile_save"
    bl_label = "Guardar perfil"
    bl_description = "Guarda el mapeo de shape keys y huesos, los ajustes y el rango de expresiones en un archivo"
    filename_ext = ".json"
    filter_glob: StringProperty(default="*.json", options={"HIDDEN"})

    def execute(self, context):
        sc = context.scene
        p = sc.fta
        data = {"face_tracker_profile": 1, "props": {}, "meshes": {}, "bones": {}, "range": get_range(sc) or {}}
        for k in PROFILE_PROPS:
            if hasattr(p, k):
                v = getattr(p, k)
                data["props"][k] = v if isinstance(v, (bool, int, float, str)) else list(v)
        for ob in face_meshes(p):
            data["meshes"][ob.name] = {it.name: [it.src, it.gain, it.lo, it.hi] for it in ob.fta_rows}
        arm = get_armature(p)
        if arm:
            data["bones"] = {it.name: it.target for it in arm.fta_bones}
        with open(self.filepath, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=1)
        self.report({"INFO"}, "Perfil guardado")
        return {"FINISHED"}


class FTA_OT_profile_load(bpy.types.Operator, ImportHelper):
    bl_idname = "fta.profile_load"
    bl_label = "Cargar perfil"
    bl_description = "Aplica un perfil guardado. Las shape keys se buscan por nombre en todas las mallas del personaje"
    bl_options = {"REGISTER", "UNDO"}
    filename_ext = ".json"
    filter_glob: StringProperty(default="*.json", options={"HIDDEN"})

    def execute(self, context):
        sc = context.scene
        p = sc.fta
        try:
            with open(self.filepath, encoding="utf-8") as fh:
                data = json.load(fh)
            assert data.get("face_tracker_profile")
        except Exception:
            self.report({"ERROR"}, "No es un perfil de Face Tracker valido")
            return {"CANCELLED"}
        for k, v in data.get("props", {}).items():
            if k in PROFILE_PROPS and hasattr(p, k):
                try:
                    setattr(p, k, v)
                except Exception:
                    pass
        rows = {}
        for m in data.get("meshes", {}).values():
            rows.update(m)
        n = 0
        for ob in face_meshes(p):
            if len(ob.fta_rows) == 0:
                fill_rows(ob)
            for it in ob.fta_rows:
                r_ = rows.get(it.name)
                if r_ and len(r_) == 4:
                    try:
                        it.src, it.gain, it.lo, it.hi = r_[0], float(r_[1]), float(r_[2]), float(r_[3])
                        n += 1
                    except Exception:
                        pass
        arm = get_armature(p)
        nb = 0
        if arm and data.get("bones"):
            if len(arm.fta_bones) == 0:
                fill_bones(arm)
            for it in arm.fta_bones:
                t = data["bones"].get(it.name)
                if t is not None and (t == "" or t in arm.data.bones):
                    it.target = t
                    nb += 1
        if data.get("range"):
            set_range(sc, data["range"])
        _invalidate()
        self.report({"INFO"}, "Perfil cargado: %d shape keys y %d huesos" % (n, nb))
        return {"FINISHED"}


classes = (FTA_MapItem, FTA_KeyRow, FTA_Take, FTA_Props, FTA_UL_takes, FTA_OT_take_use, FTA_OT_take_live,
           FTA_OT_take_delete, FTA_OT_take_clean, FTA_OT_take_export, FTA_OT_range_clear, FTA_OT_profile_save,
           FTA_OT_profile_load, FTA_OT_start, FTA_OT_stop, FTA_OT_open_pc, FTA_OT_open_qr,
           FTA_OT_record, FTA_OT_calibrate, FTA_OT_reset_head, FTA_OT_test, FTA_OT_reset_face,
           FTA_OT_tpose, FTA_OT_detect, FTA_OT_measure, FTA_OT_mute_drivers, FTA_OT_floor, FTA_PT_main, FTA_PT_face, FTA_PT_body, FTA_PT_head,
           FTA_PT_takes, FTA_PT_walk, FTA_PT_contact, FTA_PT_keymap, FTA_PT_keyfine, FTA_PT_bonemap, FTA_PT_fingermap)


@bpy.app.handlers.persistent
def _on_load(_dummy=None):
    # Archivo nuevo: los nombres guardados en cache ya no valen, y la calibracion/suelo eran de otra escena.
    _invalidate()
    _auto_cache.clear()
    _caches.pop("meshes", None)
    _caches["target"] = None
    _caches["retry"] = 0.0
    _current.clear()
    _oe.clear()
    _gate.clear()
    _written.clear()
    _pend.clear()
    _twist.clear()
    _contact_w.clear()
    _calib.clear()
    _calib["R0"] = None
    reset_room(True)
    _rec["on"] = False
    _rec["samples"] = []
    _rec["cd_until"] = 0.0
    _hold["on"] = False
    _state["review"] = False
    _draw["lines"] = []
    if _running and not bpy.app.timers.is_registered(poll):
        bpy.app.timers.register(poll, first_interval=0.1, persistent=True)


_PROPS = (("Scene", "fta"), ("Object", "fta_rows"), ("Object", "fta_bones"), ("Scene", "fta_takes"),
          ("Scene", "fta_take_idx"))


def _purge_stale():
    # Si un registro anterior fallo a medias, quedan clases y propiedades viejas registradas y Blender
    # se niega a registrar de nuevo ("already registered"). Se limpian antes de empezar.
    for owner, prop in _PROPS:
        typ = getattr(bpy.types, owner)
        if prop in typ.bl_rna.properties or hasattr(typ, prop):
            try:
                delattr(typ, prop)
            except Exception:
                pass
    for c in reversed(classes):
        for old in _registered_like(c):
            try:
                bpy.utils.unregister_class(old)
            except Exception:
                pass


def _registered_like(c):
    # Clases ya registradas con el mismo nombre (de este modulo o de una carga anterior del addon).
    # Blender no expone los PropertyGroup en bpy.types, asi que se buscan por herencia.
    out = []
    for base in c.__bases__:
        try:
            subs = base.__subclasses__()
        except TypeError:
            continue
        for sub in subs:
            if sub.__name__ == c.__name__ and getattr(sub, "is_registered", False) and sub not in out:
                out.append(sub)
    return out


def register():
    _purge_stale()
    done = []
    try:
        for c in classes:
            bpy.utils.register_class(c)
            done.append(c)
        bpy.types.Scene.fta = PointerProperty(type=FTA_Props)
        bpy.types.Object.fta_rows = CollectionProperty(type=FTA_KeyRow)
        bpy.types.Object.fta_bones = CollectionProperty(type=FTA_MapItem)
        bpy.types.Scene.fta_takes = CollectionProperty(type=FTA_Take)
        bpy.types.Scene.fta_take_idx = IntProperty(default=-1)
    except Exception:
        # Registro atomico: si algo falla, se deshace todo y el addon se puede volver a activar.
        for owner, prop in _PROPS:
            try:
                delattr(getattr(bpy.types, owner), prop)
            except Exception:
                pass
        for c in reversed(done):
            try:
                bpy.utils.unregister_class(c)
            except Exception:
                pass
        raise
    if _on_load not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(_on_load)
    if _draw["handle"] is None and not bpy.app.background:
        _draw["handle"] = bpy.types.SpaceView3D.draw_handler_add(_draw_collision, (), "WINDOW", "POST_VIEW")


def unregister():
    global _running
    # Una grabacion en curso se guarda como toma en vez de perderse.
    if _rec.get("on") and _rec.get("samples"):
        try:
            stop_record()
        except Exception:
            _log_error()
    _rec["on"] = False
    _rec["cd_until"] = 0.0
    _state["review"] = False      # al reactivar, el directo no debe quedar en pausa sin motivo visible
    _hold["on"] = False
    _running = False
    try:
        if bpy.app.timers.is_registered(poll):
            bpy.app.timers.unregister(poll)
    except Exception:
        pass
    stop_servers()
    for h in list(bpy.app.handlers.load_post):
        if getattr(h, "__name__", "") == "_on_load" and getattr(h, "__module__", "") == __name__:
            bpy.app.handlers.load_post.remove(h)
    if _draw["handle"] is not None:
        try:
            bpy.types.SpaceView3D.draw_handler_remove(_draw["handle"], "WINDOW")
        except Exception:
            pass
        _draw["handle"] = None
    # Cada paso por separado: si uno falla, los demas se desregistran igual.
    for owner, prop in _PROPS:
        try:
            delattr(getattr(bpy.types, owner), prop)
        except Exception:
            pass
    for c in reversed(classes):
        try:
            bpy.utils.unregister_class(c)
        except Exception:
            pass
