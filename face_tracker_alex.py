# SPDX-License-Identifier: GPL-3.0-or-later
# Face Tracker by Alex
# Copyright (C) 2026 Alexander Casanova
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.

bl_info = {
    "name": "Face Tracker by Alex",
    "author": "Alex",
    "version": (2, 2, 0),
    "blender": (4, 0, 0),
    "location": "Vista 3D > Barra lateral (N) > Face Tracker",
    "description": "Mueve la cara y la cabeza de tu modelo con la camara de tu PC o celular",
    "category": "Animation",
}

import bpy
import ssl
import json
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
from bpy.props import (PointerProperty, BoolProperty, FloatProperty, StringProperty, EnumProperty,
                       CollectionProperty)

HTTP_PORT = 8765
HTTPS_PORT = 8766

_B = Matrix(((1, 0, 0), (0, 0, -1), (0, 1, 0)))
_MX = Matrix(((-1, 0, 0), (0, 1, 0), (0, 0, 1)))

_state = {"latest": None, "matrix": None, "pose": None, "vis": None, "mode": "FACE",
          "hands": None, "use_hands": False, "want_base": False, "pn": None, "fresh": False, "count": 0, "cmds": []}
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
_rec = {"on": False, "t0": 0.0, "f0": 1, "n": 0}
_info = {"ip": "", "https": False, "note": "", "phone_url": "", "error": ""}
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
    </div>

    <aside class="panel">
      <section class="sec">
        <h2>Acciones</h2>
        <div class="actions">
          <button id="cal" disabled>Calibrar</button>
          <button id="rec" disabled data-on="0">Grabar</button>
          <button id="tp" disabled data-on="0">Pose T</button>
        </div>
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
          <button class="sw" id="prec" role="switch" aria-checked="false">Cuerpo en alta precisión<i></i></button>
        </div>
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
  BODY: "Sigue brazos, torso y piernas. Aléjate hasta que la cámara te vea de cuerpo entero.",
  BOTH: "Sigue cuerpo y cara a la vez. Pesa más: si va lento, usa solo uno."
};
const BASE = "https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.14";
const FACE_MODEL = "https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task";
const POSE_MODEL = "https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_lite/float16/1/pose_landmarker_lite.task";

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
  if (ia > 0 && bl < ia * 0.7) return ["slow", "La conexión con Blender va lenta: llegan " + bl + " de " + ia + " cuadros.",
    "Acerca el celular al router, o usa la webcam de la PC."];
  if (ia < 24) return ["slow", "El seguimiento va a " + ia + " fps.", "Prueba con menos modos activos."];
  return ["ok", "Todo va bien.", ""];
}
function renderDiag(cam, ia, bl) {
  const r = diagnose(cam, ia, bl);
  $("diag").dataset.level = r[0];
  $("d-cam").textContent = cam || "–"; $("d-ia").textContent = ia; $("d-bl").textContent = bl;
  $("diag-title").textContent = r[1];
  $("diag-tip").textContent = r[2];
  $("diag-ms").textContent = Object.keys(perf).map((k) => k + " " + Math.round(perf[k]) + " ms").join(", ");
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
class OneEuro {
  constructor(minC, beta) { this.minC = minC; this.beta = beta; this.x = null; this.dx = null; this.t = 0; }
  static a(c, dt) { const r = 2 * Math.PI * c * dt; return r / (r + 1); }
  f(v, t) {
    if (!this.x || this.x.length !== v.length) { this.x = v.slice(); this.dx = v.map(() => 0); this.t = t; return v.slice(); }
    const dt = Math.max(1e-3, t - this.t); this.t = t;
    const ad = OneEuro.a(1, dt);
    for (let i = 0; i < v.length; i++) {
      this.dx[i] += ad * ((v[i] - this.x[i]) / dt - this.dx[i]);
      this.x[i] += OneEuro.a(this.minC + this.beta * Math.abs(this.dx[i]), dt) * (v[i] - this.x[i]);
    }
    return this.x.slice();
  }
  reset() { this.x = null; }
}
let smooth = true, precise = false;
const fBlend = new OneEuro(3, 12), fMat = new OneEuro(2, 6), fPose = new OneEuro(1.2, 6), fPn = new OneEuro(1.5, 0.05);
const fHand = { L: new OneEuro(1.5, 6), R: new OneEuro(1.5, 6) };
$("stab").onclick = () => {
  smooth = !smooth;
  $("stab").setAttribute("aria-checked", smooth ? "true" : "false");
  [fBlend, fMat, fPose, fPn, fHand.L, fHand.R].forEach((f) => f.reset());
  toast(smooth ? "Movimiento estabilizado" : "Movimiento sin filtrar");
};
$("prec").onclick = () => {
  precise = !precise;
  $("prec").setAttribute("aria-checked", precise ? "true" : "false");
  try { if (pose) pose.close(); } catch (e) {}
  pose = null; fPose.reset();
  toast(precise ? "Cuerpo en alta precisión: usa más recursos" : "Cuerpo en modo rápido");
  if (started) ensureModels();
};
let stream = null, timer = null, raf = 0, active = false, runId = 0, toastT = 0, recPrev = false;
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
  if (stream) stream.getTracks().forEach((t) => t.stop());
  stream = null; v.srcObject = null; started = false;
  frame.classList.remove("on"); mirror.classList.remove("on", "busy");
  cal.disabled = true; rec.disabled = true; tp.disabled = true;
  clearCanvas(); setOri(null);
  seenFace = false; seenPose = false; fails = 0; sent = 0; det = 0; camFrames = 0;
  $("diag").dataset.level = "idle";
  $("diag-title").textContent = "Enciende la cámara y aquí verás cuántos fps tienes y por qué.";
  setState("idle", "Cámara apagada");
  toast("Seguimiento detenido");
}
$("stop").onclick = stopCam;
$("nok").onclick = () => { $("notice").hidden = true; go.click(); };
function cmd(c) { fetch("/cmd?c=" + c, { method: "POST" }).catch(() => {}); }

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
  if (!meshOn) clearCanvas();
};
fetch("/mode").then((r) => r.json()).then((j) => {
  if (j.mode) applyMode(j.mode, false);
  if (typeof j.hands === "boolean") applyHands(j.hands, false);
}).catch(() => {});

cal.onclick = () => {
  cmd("calibrate");
  cal.textContent = "Calibrado"; toast("Pose neutra guardada");
  setTimeout(() => { cal.textContent = "Calibrar"; }, 1400);
};
rec.onclick = () => cmd("record");
tp.onclick = () => cmd("tpose");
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
    if (needPose) pose = await make(tasks.PoseLandmarker, precise ? POSE_MODEL.split("lite").join("full") : POSE_MODEL,
      { numPoses: 1, minPoseDetectionConfidence: .6, minPosePresenceConfidence: .6, minTrackingConfidence: .6 });
    if (needHand) hand = await make(tasks.HandLandmarker, HAND_MODEL, { numHands: 2, minHandDetectionConfidence: .6, minHandPresenceConfidence: .6, minTrackingConfidence: .6 });
  } catch (e) {
    setState("error", "No se pudo cargar el modelo de IA. Revisa tu conexión a internet.");
  }
  loadingModels = false;
}

function send(o) {
  if (busy || performance.now() < retryAt) return;
  busy = true;
  fetch("/data", { method: "POST", body: JSON.stringify(o) })
    .then((r) => r.json())
    .then((j) => {
      fails = 0; sent++; setRec(j.rec, j.n); setHold(!!j.hold);
      if (j.mode && j.mode !== mode) applyMode(j.mode, false);
      if (typeof j.hands === "boolean" && j.hands !== handsOn) applyHands(j.hands, false);
    })
    .catch(() => { fails++; retryAt = performance.now() + 1000; })
    .finally(() => { busy = false; });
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
      video: { facingMode: "user", width: 640, height: 480, frameRate: { ideal: 30 } }, audio: false });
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

    await ensureModels();
    if (!active || run !== runId) return;
    cal.disabled = false;
    rec.disabled = false;
    tp.disabled = false;

    timer = setInterval(() => {
      if (loadingModels) { sent = 0; $("diag-title").textContent = "Cargando el modelo de IA…"; return; }
      const seen = (mode !== "BODY" && seenFace) || (mode !== "FACE" && seenPose);
      if (fails > 2) setState("error", "Blender no responde. Revisa que el servidor esté activo.");
      else if (!seen) setState("search", mode === "FACE" ? "No veo tu cara. Acércate a la luz." : "No te veo. Aléjate para entrar en cuadro.");
      else setState("live", "Conectado a Blender · " + sent + " fps");
      lite = det < 20;
      renderDiag(v.requestVideoFrameCallback ? camFrames : det, det, sent);
      sent = 0; det = 0; camFrames = 0;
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
        clearCanvas();
        const tStart = performance.now();
        let dms = 0;
        let t = performance.now();
        if (face && mode !== "BODY") {
          const r = face.detectForVideo(v, ts);
          seenFace = !!(r.faceBlendshapes && r.faceBlendshapes.length);
          if (!seenFace) { setOri(null); fBlend.reset(); fMat.reset(); }
          if (seenFace) {
            const cats = r.faceBlendshapes[0].categories, raw = cats.map((c) => c.score);
            const sv = smooth ? fBlend.f(raw, ts / 1000) : raw;
            cats.forEach((c, i) => { o[c.categoryName] = r4(sv[i]); });
            setMeter("jaw", o.jawOpen);
            setMeter("smile", (o.mouthSmileLeft + o.mouthSmileRight) / 2 * 1.4);
            setMeter("brow", Math.max(o.browInnerUp, o.browOuterUpLeft, o.browOuterUpRight));
            setMeter("blink", (o.eyeBlinkLeft + o.eyeBlinkRight) / 2);
            if (r.facialTransformationMatrixes && r.facialTransformationMatrixes.length) {
              const md = Array.from(r.facialTransformationMatrixes[0].data);
              o._m = (smooth ? fMat.f(md, ts / 1000) : md).map(r4);
              setOri(o._m);
            }
            if (meshOn && r.faceLandmarks && r.faceLandmarks.length) dms += T(() => drawFace(r.faceLandmarks[0], lite));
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
              const P = (smooth ? fPose.f(P0, ts / 1000) : P0).map(r4);
              cache.P = P; cache.V = V; cache.pl = r.landmarks[0];
              const sa = r.landmarks[0][11], sb = r.landmarks[0][12];
              cache.pn = [(sa.x + sb.x) / 2 * cv.width, (sa.y + sb.y) / 2 * cv.height,
                          Math.hypot((sa.x - sb.x) * cv.width, (sa.y - sb.y) * cv.height)];
              if (smooth) cache.pn = fPn.f(cache.pn, ts / 1000);
              cache.pn = cache.pn.map(r4);
            } else { cache.P = null; cache.V = null; cache.pl = null; cache.pn = null; fPose.reset(); fPn.reset(); }
            ema("cuerpo", performance.now() - t);
          }
          if (cache.P) { o._p = cache.P; o._v = cache.V; if (cache.pn) o._n = cache.pn; dms += T(() => drawPose(cache.pl)); any = true; }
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
          dms += T(() => drawHands(cache.hl));
        }
        if (any) send(o);
        ema("dibujo", dms);
        ema("total", performance.now() - tStart);
      }
      } catch (e) { console.error("Face Tracker:", e); }
      raf = requestAnimationFrame(loop);
    };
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


class QuietServer(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        pass


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 30

    def setup(self):
        # El saludo TLS se hace aqui, en el hilo de cada conexion, y no en el hilo principal del servidor.
        if hasattr(self.request, "do_handshake"):
            self.request.settimeout(10)
            self.request.do_handshake()
        super().setup()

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
        if p == "/":
            self._send(200, PAGE.encode("utf-8"))
        elif p == "/mode":
            self._send(200, json.dumps({"mode": _state["mode"], "hands": _state["use_hands"]}).encode(), "application/json")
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
        if n < 0 or n > 1000000:
            self.close_connection = True
            self._send(400)
            return
        raw = self.rfile.read(n) if n else b""
        if path == "/cmd":
            c = query.split("c=")[-1]
            if c in ("calibrate", "record") or c in ("mode_FACE", "mode_BODY", "mode_BOTH", "hands_0", "hands_1", "tpose"):
                _state["cmds"].append(c)
            self._send(200, b"{}", "application/json")
            return
        try:
            d = json.loads(raw)
            vals = {k: float(v) for k, v in d.items() if isinstance(v, (int, float))}
        except Exception:
            self._send(400)
            return
        m = d.get("_m")
        _state["matrix"] = [float(x) for x in m] if isinstance(m, list) and len(m) == 16 else None
        pp, vv = d.get("_p"), d.get("_v")
        if isinstance(pp, list) and len(pp) == 99:
            _state["pose"] = [float(x) for x in pp]
            _state["vis"] = [float(x) for x in vv] if isinstance(vv, list) and len(vv) == 33 else None
        else:
            _state["pose"] = None
        nn = d.get("_n")
        _state["pn"] = [float(x) for x in nn] if isinstance(nn, list) and len(nn) >= 3 else None
        hh = d.get("_h")
        hands = {}
        if isinstance(hh, list):
            for item in hh:
                try:
                    if item["s"] in ("L", "R") and len(item["w"]) == 63:
                        hands[item["s"]] = [float(x) for x in item["w"]]
                except Exception:
                    pass
        _state["hands"] = hands or None
        _state["latest"] = vals
        _state["fresh"] = True
        _state["count"] += 1
        body = json.dumps({"rec": _rec["on"], "n": _rec["n"], "mode": _state["mode"], "hands": _state["use_hands"], "hold": _hold["on"]}).encode()
        self._send(200, body, "application/json")


# ------------------------------------------------------------------- red
def local_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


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
        if open(ipf).read() == ip:
            return cert, key
    try:
        make_cert_py(ip, cert, key)
        open(ipf, "w").write(ip)
        return cert, key
    except Exception:
        pass
    exe = find_openssl()
    if not exe:
        return None
    flags = 0x08000000 if os.name == "nt" else 0
    subprocess.run([exe, "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                    "-keyout", key, "-out", cert, "-days", "825",
                    "-subj", "/CN=face-tracker",
                    "-addext", "subjectAltName=IP:%s,DNS:localhost" % ip],
                   check=True, capture_output=True, timeout=60, creationflags=flags)
    open(ipf, "w").write(ip)
    return cert, key


def start_servers():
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
        except Exception:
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
SIDED = ("Clavicle", "UpperArm", "Forearm", "Hand", "Thigh", "Calf", "Foot", "Toe")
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
           "Little": "Menique"}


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
_caches = {"k": {}, "b": {}, "target": None, "retry": 0.0, "arm": None, "arm_retry": 0.0}


def _invalidate(self=None, context=None):
    _caches["k"].clear()
    _caches["b"].clear()
    _caches["arm"] = None
    _caches["arm_retry"] = 0.0


class FTA_MapItem(bpy.types.PropertyGroup):
    target: StringProperty(name="Destino", update=_invalidate)


PAIR_BASES = sorted({g[:-4] for g in ARKIT if g.endswith("Left")})
COMPOSITES = tuple(b + "Any" for b in PAIR_BASES) + ("eyeBlinkBoth", "smileOpen", "funnelPucker")
SOURCES = ARKIT + COMPOSITES
SRC_ITEMS = [("NONE", "(ninguno)", "Esta shape key no se mueve")] + [(s, s, "") for s in SOURCES]


def src_value(src, v):
    # Valor de un gesto, o de una combinacion (XAny = el mayor de Left/Right).
    if src in v:
        return v[src]
    if src.endswith("Any"):
        b = src[:-3]
        return max(v.get(b + "Left", 0.0), v.get(b + "Right", 0.0))
    if src == "eyeBlinkBoth":
        return min(v.get("eyeBlinkLeft", 0.0), v.get("eyeBlinkRight", 0.0))
    if src == "smileOpen":
        return min(max(v.get("mouthSmileLeft", 0.0), v.get("mouthSmileRight", 0.0)), v.get("jawOpen", 0.0))
    if src == "funnelPucker":
        return max(v.get("mouthFunnel", 0.0), v.get("mouthPucker", 0.0))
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
# Para otras convenciones: patron en el nombre -> (gesto, desde, hasta, fuerza).
FUZZY = (
    (r"angry|怒", "browDownAny", 0.4, 1.0, 1.0),
    (r"sorrow|sad|困", "browInnerUp", 0.4, 1.0, 1.0),
    (r"surpris|びっくり", "eyeWideAny", 0.0, 1.0, 1.0),
    (r"joy|happy|smile|fun|笑", "mouthSmileAny", 0.0, 1.0, 1.0),
    (r"blink|close|まばたき", "eyeBlinkAny", 0.0, 1.0, 1.0),
    (r"lookup", "eyeLookUpAny", 0.0, 1.0, 1.0),
    (r"lookdown", "eyeLookDownAny", 0.0, 1.0, 1.0),
    (r"^i$|mthi$|^い$", "mouthStretchAny", 0.0, 1.0, 1.0),
)


def auto_rows(names):
    # names -> {shape key: (gesto, desde, hasta, fuerza)}
    km = auto_keys_from_names(names)
    by_key = {}
    for g, k in km.items():
        by_key.setdefault(k, []).append(g)
    rows = {}
    for k, gs in by_key.items():
        if len(gs) == 1:
            rows[k] = (gs[0], 0.0, 1.0, 1.0)
            continue
        bases = {g[:-4] if g.endswith("Left") else (g[:-5] if g.endswith("Right") else None) for g in gs}
        if None not in bases and len(bases) == 1:
            rows[k] = (bases.pop() + "Any", 0.0, 1.0, 1.0)
        else:
            rows[k] = (sorted(gs, key=ARKIT.index)[0], 0.0, 1.0, 1.0)
    for k in names:
        if k in rows:
            continue
        n = nk(k)
        if n in NAMED:
            rows[k] = NAMED[n]
            continue
        for pat, g, lo, hi, gain in FUZZY:
            if re.search(pat, n):
                rows[k] = (g, lo, hi, gain)
                break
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
    bones = arm.data.bones
    res = {it.name: it.target for it in arm.fta_bones if it.target and it.target in bones}
    _caches["b"][arm.name] = res
    return res


# --------------------------------------------------------------- propiedades
class FTA_Props(bpy.types.PropertyGroup):
    target: PointerProperty(name="Cara", type=bpy.types.Object,
                            poll=lambda s, o: o.type == "MESH", update=_invalidate)
    gain: FloatProperty(name="Ganancia", default=1.0, min=0.0, max=3.0)
    smoothing: FloatProperty(name="Suavizado", default=0.5, min=0.0, max=0.95)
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
            cnt = len(auto_keys(o))
            if cnt > best_n:
                best, best_n = o, cnt
    _caches["target"] = best.name if best else None
    _caches["retry"] = time.time() + 2.0
    return best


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
def apply_face(values):
    p = bpy.context.scene.fta
    obj = find_target(p)
    if not obj or not obj.data.shape_keys:
        return
    rows = rowmap(obj)
    blocks = obj.data.shape_keys.key_blocks
    base = _calib.get("B")
    vals = {}
    for ark, val in values.items():
        if base:
            b = base.get(ark, 0.0)
            val = max(0.0, (val - b) / max(0.25, 1.0 - b))
        if p.mirror:
            if ark.endswith("Left"):
                ark = ark[:-4] + "Right"
            elif ark.endswith("Right"):
                ark = ark[:-5] + "Left"
        vals[ark] = val
    s = p.smoothing
    for key, srcg, gain, lo, hi in rows:
        v = (src_value(srcg, vals) - lo) / max(1e-4, hi - lo)
        t = max(0.0, min(1.0, v * gain * p.gain))
        kb = blocks.get(key)
        if kb:
            cur = _current.get(key, 0.0)
            cur += (t - cur) * (1.0 - s)
            _current[key] = cur
            kb.value = cur
    obj.data.shape_keys.update_tag()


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


def apply_head(m, chain=None):
    sc = bpy.context.scene
    p = sc.fta
    arm = get_armature(p)
    touched = []
    if not arm:
        return touched
    neck, head, posb = head_bones(arm)
    if p.mode == "FACE":
        # En modo Rostro solo se mueve el cuello: la cabeza y la posicion quedan en reposo.
        pb0 = arm.pose.bones.get(head) if head else None
        if pb0:
            pb0.rotation_quaternion = (1, 0, 0, 0)
        pb0 = arm.pose.bones.get(posb) if posb else None
        if pb0:
            pb0.location = (0, 0, 0)
        hp0 = bmap(arm).get("Hips")
        pb0 = arm.pose.bones.get(hp0) if hp0 else None
        if pb0:
            pb0.location = (0, 0, 0)
    M = Matrix(((m[0], m[4], m[8], m[12]), (m[1], m[5], m[9], m[13]),
                (m[2], m[6], m[10], m[14]), (m[3], m[7], m[11], m[15])))
    R = _B @ M.to_3x3().normalized() @ _B.transposed()
    t = _B @ Vector((m[12], m[13], m[14])) / 100.0
    if p.mirror:
        R = _MX @ R @ _MX
        t.x = -t.x
    if _calib["R0"] is None:
        _calib["R0"] = R.copy()
        _calib["t0"] = t.copy()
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
                    pb.rotation_mode = "QUATERNION"
                    pb.rotation_quaternion = (Rr.inverted() @ Dm @ Rr).to_quaternion()
                    touched.append((pb, "rotation_quaternion"))
    if chain is not None:
        touched = chain.touched
    if p.head_pos and p.mode != "FACE" and posb and not _flags["root"]:
        dt = Ro.inverted() @ ((t - _calib["t0"]) * p.pos_gain)
        pb = arm.pose.bones.get(posb)
        if pb:
            Rr = pb.bone.matrix_local.to_3x3().normalized()
            pb.location = Rr.inverted() @ dt
            touched.append((pb, "location"))
    return touched


def reset_head():
    p = bpy.context.scene.fta
    arm = get_armature(p)
    _calib.reset_pose()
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
def toggle_record():
    if _rec["on"]:
        _rec["on"] = False
        return
    _rec.update(on=True, t0=time.time(), f0=bpy.context.scene.frame_current, n=0)


def record_frame(touched):
    sc = bpy.context.scene
    obj = find_target(sc.fta)
    f = _rec["f0"] + int(round((time.time() - _rec["t0"]) * sc.render.fps / sc.render.fps_base))
    if obj and obj.data.shape_keys and sc.fta.mode != "BODY":
        for key in driven_keys(obj):
            kb = obj.data.shape_keys.key_blocks.get(key)
            if kb:
                kb.keyframe_insert("value", frame=f)
    seen = set()
    for pb, path in touched:
        k = (pb.name, path)
        if k in seen:
            continue
        seen.add(k)
        pb.keyframe_insert(path, frame=f)
    if f > sc.frame_end:
        sc.frame_end = f
    if sc.frame_current != f:
        sc.frame_current = f
    _rec["n"] += 1


# -------------------------------------------------------------------- cuerpo
_touched_names = set()
_flags = {"root": False}


class Chain:
    # Mantiene la rotacion en espacio armature de cada hueso para poder
    # apuntar los huesos de padre a hijo sin tener que actualizar la escena.
    def __init__(self, arm, smoothing):
        self.arm = arm
        self.s = smoothing
        self.c = {}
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
        if self.s > 0:
            q = pb.rotation_quaternion.copy().slerp(q, 1.0 - self.s)
        pb.rotation_quaternion = q
        self.c[b.name] = self.rest0(b) @ q.to_matrix()
        self.touched.append((pb, "rotation_quaternion"))
        _touched_names.add(b.name)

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


def apply_body(P, V, with_face, skip_hands=(), pn=None):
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

    def ok(*idx):
        if not V or len(V) < 33:
            return True
        return all(V[i] >= 0.5 for i in idx)

    def arm_dir(v):
        return Roi @ v.normalized() if v.length > 1e-4 else None

    ch = Chain(arm, p.smoothing)
    _flags["root"] = False
    hips = m.get("Hips")
    hb = arm.data.bones.get(hips) if hips else None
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
    if hb and p.hip_move and pn and len(pn) >= 3 and ok(11, 12):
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
                if p.smoothing > 0:
                    dloc = pbh.location.copy().lerp(dloc, 1.0 - p.smoothing)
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
        for bone, child, a, b in (("UpperArm", "Forearm", 11 + o, 13 + o),
                                  ("Forearm", "Hand", 13 + o, 15 + o),
                                  ("Thigh", "Calf", 23 + o, 25 + o),
                                  ("Calf", "Foot", 25 + o, 27 + o),
                                  ("Foot", "Toe", 27 + o, 31 + o)):
            if R_(bone) and ok(a, b):
                d = arm_dir(pt(b) - pt(a))
                if d is not None:
                    ch.aim(R_(bone), R_(child), d)
        if R_("Hand") and ok(15 + o, 17 + o, 19 + o) and s not in skip_hands:
            d = arm_dir((pt(17 + o) + pt(19 + o)) / 2 - pt(15 + o))
            if d is not None:
                ch.aim(R_("Hand"), R_("Middle1"), d)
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
    obj = find_target(p)
    if obj and obj.data.shape_keys:
        for key in driven_keys(obj):
            kb = obj.data.shape_keys.key_blocks.get(key)
            if kb:
                kb.value = 0.0
    _current.clear()
    _calib.reset_pose()


def toggle_tpose():
    if _hold["on"]:
        _hold["on"] = False
    else:
        _hold["on"] = True
        go_tpose()


# ------------------------------------------------------------- bucle principal
def process():
    p = bpy.context.scene.fta
    mode = p.mode
    face_on = mode in ("FACE", "BOTH")
    body_on = mode in ("BODY", "BOTH")
    hands = None
    if p.use_hands and _state["hands"]:
        hands = dict(_state["hands"])
        if p.flip_hands:
            hands = {("R" if k == "L" else "L"): v for k, v in hands.items()}
    skip = {bone_side(k, p.mirror) for k in hands} if hands else set()
    touched = []
    chain = None
    if face_on and _state["latest"]:
        if _state["want_base"]:
            _calib["B"] = dict(_state["latest"])
            _state["want_base"] = False
        apply_face(_state["latest"])
    if body_on and _state["pose"]:
        chain = apply_body(_state["pose"], _state["vis"], face_on, skip, _state["pn"])
    if hands:
        arm = get_armature(p)
        if arm:
            if chain is None:
                chain = Chain(arm, p.smoothing)
            apply_hands(chain, hands)
    if chain is not None:
        touched = chain.touched
    m = _state["matrix"]
    if face_on and m and (p.head_rot or p.head_pos):
        touched = apply_head(m, chain)
    if _rec["on"]:
        record_frame(touched)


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
        while _state["cmds"]:
            c = _state["cmds"].pop(0)
            if c == "calibrate":
                _calib["R0"] = None
                _calib["t0"] = None
                # La linea base de la expresion solo se toma si se sigue la cara.
                _state["want_base"] = bpy.context.scene.fta.mode != "BODY"
            elif c == "record":
                toggle_record()
            elif c == "tpose":
                toggle_tpose()
            elif c.startswith("mode_"):
                bpy.context.scene.fta.mode = c[5:]
            elif c in ("hands_0", "hands_1"):
                bpy.context.scene.fta.use_hands = (c == "hands_1")
        _state["mode"] = bpy.context.scene.fta.mode
        _state["use_hands"] = bpy.context.scene.fta.use_hands
        if _state["fresh"]:
            _state["fresh"] = False
            if not _hold["on"]:
                process()
                _info["error"] = ""
            for w in bpy.context.window_manager.windows:
                for a in w.screen.areas:
                    if a.type == "VIEW_3D":
                        a.tag_redraw()
    except Exception:
        _log_error()
    return 1.0 / 60.0


# ----------------------------------------------------------------- operadores
class FTA_OT_start(bpy.types.Operator):
    bl_idname = "fta.start"
    bl_label = "Iniciar servidor"

    def execute(self, context):
        global _running
        if _running:
            return {"CANCELLED"}
        try:
            start_servers()
        except Exception as e:
            stop_servers()
            self.report({"ERROR"}, "No se pudo iniciar: %s" % e)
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
            bpy.app.timers.register(poll, first_interval=0.1)
        return {"FINISHED"}


class FTA_OT_stop(bpy.types.Operator):
    bl_idname = "fta.stop"
    bl_label = "Detener servidor"

    def execute(self, context):
        global _running
        _running = False
        _rec["on"] = False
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
        _calib["R0"] = None
        _calib["t0"] = None
        _state["want_base"] = context.scene.fta.mode != "BODY"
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
                    "browOuterUpLeft": 1.0, "browOuterUpRight": 1.0})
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
            n_ok, n_tot = fill_rows(obj)
            msg.append("%d de %d shape keys asignadas en %s" % (n_ok, n_tot, obj.name))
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
        col.operator("fta.detect", icon="VIEWZOOM")
        col.separator()
        if _hold["on"]:
            col.operator("fta.tpose", text="Reanudar seguimiento", icon="PLAY")
        else:
            col.operator("fta.tpose", text="Volver a pose T", icon="ARMATURE_DATA")
        col.separator()
        if _running:
            col.label(text="Servidor activo", icon="RADIOBUT_ON")
            col.label(text="Frames recibidos: %d" % _state["count"])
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
                col.label(text="Grabando... %d frames" % _rec["n"], icon="REC")
                col.operator("fta.record", text="Parar grabacion", icon="PAUSE")
            else:
                col.operator("fta.record", text="Grabar animacion", icon="REC")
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
        col.prop(context.scene.fta, "hip_move")
        col.prop(context.scene.fta, "hip_gain")
        col.prop(context.scene.fta, "flip_depth")
        col.prop(context.scene.fta, "flip_hands")
        col.prop(context.scene.fta, "smoothing")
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


class FTA_PT_keymap(bpy.types.Panel):
    bl_label = "Shape keys del modelo"
    bl_idname = "FTA_PT_keymap"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Face Tracker"
    bl_parent_id = "FTA_PT_main"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        obj = find_target(context.scene.fta)
        if not obj or not obj.data.shape_keys:
            self.layout.label(text="No hay un objeto con shape keys")
            return
        if len(obj.fta_rows) == 0:
            self.layout.label(text="Pulsa Detectar huesos y shape keys")
            return
        col = self.layout.column(align=True)
        col.label(text="Cada shape key de %s: que gesto la mueve" % obj.name)
        for it in obj.fta_rows:
            sp = col.split(factor=0.5, align=True)
            sp.label(text=it.name)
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
        obj = find_target(context.scene.fta)
        if not obj or not obj.data.shape_keys:
            return
        col = self.layout.column(align=True)
        col.label(text="Fuerza, y el rango del gesto que la activa")
        for it in obj.fta_rows:
            if it.src == "NONE":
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


classes = (FTA_MapItem, FTA_KeyRow, FTA_Props, FTA_OT_start, FTA_OT_stop, FTA_OT_open_pc, FTA_OT_open_qr,
           FTA_OT_record, FTA_OT_calibrate, FTA_OT_reset_head, FTA_OT_test, FTA_OT_reset_face,
           FTA_OT_tpose, FTA_OT_detect, FTA_PT_main, FTA_PT_face, FTA_PT_body, FTA_PT_head,
           FTA_PT_keymap, FTA_PT_keyfine, FTA_PT_bonemap, FTA_PT_fingermap)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    bpy.types.Scene.fta = PointerProperty(type=FTA_Props)
    bpy.types.Object.fta_rows = CollectionProperty(type=FTA_KeyRow)
    bpy.types.Object.fta_bones = CollectionProperty(type=FTA_MapItem)


def unregister():
    global _running
    _running = False
    _rec["on"] = False
    if bpy.app.timers.is_registered(poll):
        bpy.app.timers.unregister(poll)
    stop_servers()
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
    del bpy.types.Scene.fta
    del bpy.types.Object.fta_rows
    del bpy.types.Object.fta_bones
