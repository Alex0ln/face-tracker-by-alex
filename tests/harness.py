"""Utilidades para probar Face Tracker by Alex dentro de Blender sin interfaz.

Se usan con el paquete oficial ``bpy`` de PyPI (misma version que tu Blender):

    python3.13 -m venv .venv && .venv/bin/pip install bpy==5.1.2
    .venv/bin/python tests/test_stability.py face_tracker_alex.py
"""
import array
import base64
import importlib.util
import json
import os
import socket
import struct
import sys

import bpy

IDENT = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, -50, 1]


def load_addon(path, name="face_tracker_alex"):
    """Carga el archivo del addon como modulo y lo registra."""
    if name in sys.modules:
        try:
            sys.modules[name].unregister()
        except Exception:
            pass
        del sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    mod.register()
    return mod


def pump(mod, n=3):
    """En bpy no corre el bucle de eventos: se llama poll() a mano (sin limite de fps)."""
    for _ in range(n):
        mod._stats["last_apply"] = 0.0
        mod.poll()


class WS:
    """Cliente WebSocket minimo (enmascarado, como un navegador)."""

    def __init__(self, port):
        self.s = socket.create_connection(("127.0.0.1", port), timeout=5)
        key = base64.b64encode(os.urandom(16)).decode()
        self.s.sendall(("GET /ws HTTP/1.1\r\nHost: x\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                        "Sec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\n\r\n" % key).encode())
        r = b""
        while b"\r\n\r\n" not in r:
            r += self.s.recv(1024)
        self.ok = r.startswith(b"HTTP/1.1 101")

    def send(self, payload, op=2, fin=True):
        n = len(payload)
        mk = os.urandom(4)
        b0 = (0x80 if fin else 0) | op
        if n < 126:
            hdr = bytes((b0, 0x80 | n))
        elif n < 65536:
            hdr = bytes((b0, 0x80 | 126)) + struct.pack(">H", n)
        else:
            hdr = bytes((b0, 0x80 | 127)) + struct.pack(">Q", n)
        self.s.sendall(hdr + mk + bytes(c ^ mk[i % 4] for i, c in enumerate(payload)))

    def text(self, obj):
        self.send(json.dumps(obj).encode(), 1)

    def drain(self, wait=0.3):
        """Lee lo que mando el servidor (si no, cerrar con datos sin leer corta la conexion de golpe)."""
        self.s.settimeout(wait)
        try:
            while self.s.recv(65536):
                pass
        except OSError:
            pass

    def close(self):
        try:
            self.s.close()
        except OSError:
            pass


def frame_bin(ts, names, vals=None, matrix=None, pose=None, vis=None, img=None):
    """Cuadro binario con el mismo formato que envia la pagina (version 2)."""
    f = [2, 0, 0]
    flags = 0
    if vals is not None:
        flags |= 1
        f[2] = len(names)
        f += [vals.get(n, 0.0) for n in names]
    if matrix is not None:
        flags |= 2
        f += matrix
    if pose is not None:
        flags |= 4
        f += pose + (vis or [1.0] * 33)
    if img is not None:
        flags |= 32
        f += img
    f[1] = flags
    return struct.pack("<d", ts) + array.array("f", f).tobytes()


def face_mesh(scene, name="Cara", keys=("jawOpen", "eyeBlinkLeft", "mouthSmileLeft")):
    me = bpy.data.meshes.new(name)
    me.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])
    ob = bpy.data.objects.new(name, me)
    scene.collection.objects.link(ob)
    ob.shape_key_add(name="Basis")
    for k in keys:
        ob.shape_key_add(name=k)
    return ob


def simple_rig(scene, name="Rig"):
    ad = bpy.data.armatures.new(name)
    arm = bpy.data.objects.new(name, ad)
    scene.collection.objects.link(arm)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode="EDIT")
    for n, h, t, par in (("Hips", (0, 0, 1), (0, 0, 1.1), None), ("Spine", (0, 0, 1.1), (0, 0, 1.3), "Hips"),
                         ("Neck", (0, 0, 1.45), (0, 0, 1.55), "Spine"), ("Head", (0, 0, 1.55), (0, 0, 1.75), "Neck")):
        b = ad.edit_bones.new(n)
        b.head, b.tail = h, t
        if par:
            b.parent = ad.edit_bones[par]
    bpy.ops.object.mode_set(mode="OBJECT")
    return arm
