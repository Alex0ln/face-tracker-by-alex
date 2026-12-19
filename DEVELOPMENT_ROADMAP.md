# Face Tracker by Alex — Auditoría técnica y hoja de ruta

**Versión auditada:** 4.0.0 (`face_tracker_alex.py`, 5 904 líneas)
**Fecha de la auditoría:** 18 de diciembre de 2026
**Entorno de prueba:** Blender 5.1.2 sin interfaz (paquete `bpy` 5.1.2, Python 3.13, Linux), Node 24 + jsdom para la página, `ruff`, `eslint 9` y `vermin` para análisis estático.

> Esta es la entrega de la **Fase 0** (solo análisis). Al final de cada fase posterior se añade su resultado en la sección [Estado de las fases](#estado-de-las-fases).

---

## 1. Resumen ejecutivo

El addon funciona y cubre un alcance amplio: cara, cabeza, cuerpo, manos, caminar, contactos, grabación por tomas, audio, limpieza, exportación y perfiles. La auditoría encontró **17 errores** (4 críticos, 6 altos, 7 medios o bajos). Ninguno impide el uso normal, pero varios aparecen en situaciones reales: conexión inestable, desactivar el addon a mitad de una grabación, un segundo Blender abierto o un fallo al registrar.

Prioridad de la Fase 1: que nada se pierda (tomas, conexión) y que el addon siempre pueda activarse, desactivarse y reiniciarse limpio.

## 2. Arquitectura

```
┌──────────────────────────── Navegador (PC o celular) ────────────────────────────┐
│ página embebida (PAGE, 1 171 líneas de HTML/CSS/JS)                              │
│  getUserMedia ─► MediaPipe Tasks Vision 0.10.14 (CDN)                             │
│    FaceLandmarker (52 blendshapes + matriz)  PoseLandmarker (33 pts)  HandLandmarker│
│  filtros One Euro · perfil de dispositivo · asistente de rango · voz (MediaRecorder)│
│  transporte: WebSocket binario (float64 ts + float32[]) │ HTTP POST JSON (respaldo) │
└───────────────────────────────────────┬──────────────────────────────────────────┘
                                        │ 8765 HTTP / 8766 HTTPS (certificado propio)
┌───────────────────────────── Blender (hilos del servidor) ───────────────────────┐
│ QuietServer (ThreadingHTTPServer) ─► Handler: GET / · /mode · /qr · /ws          │
│                                      POST /data · /cmd · /range · /hello · /audio  │
│ parse_binary / JSON ─► publish() ─► _state["queue"] (deque 64) + _state["frame"]  │
└───────────────────────────────────────┬──────────────────────────────────────────┘
                                        │ (cola con candado)
┌──────────────────────────── Blender (hilo principal) ────────────────────────────┐
│ bpy.app.timers ► poll() (120 Hz, límite adaptativo de fps)                         │
│   comandos ─► process(frame)                                                      │
│     apply_face ─► face_values (neutro, rango, parpadeo) ─► _current por shape key  │
│     apply_body (Chain) ─► cadera/columna/brazos/piernas, aim_pole, room_update      │
│     apply_hands ─► dedos      apply_head ─► cuello/cabeza      apply_eyes          │
│     apply_contacts ─► IK brazos, colisiones, floor_clamp, pies anclados            │
│     stabilize ─► One Euro + zona de retención ─► escritura única (_pend/_written)  │
│     record_frame ─► _rec["samples"]  ──(al parar)──► bake_samples ─► Action/toma   │
│   audio_q ─► attach_audio ─► tira de sonido en el editor de secuencias              │
│ UI: 11 paneles · 22 operadores · 4 PropertyGroup · UIList de tomas                  │
└──────────────────────────────────────────────────────────────────────────────────┘
```

**Hilos:** el hilo principal de Blender (todo `bpy`), un hilo por servidor (`serve_forever`) y un hilo por conexión (HTTP keep-alive o WebSocket). Los hilos de red **nunca** tocan `bpy`: solo escriben en `_state` (cola con candado, listas y diccionarios con operaciones atómicas).

**Estado global:** unos 30 diccionarios a nivel de módulo (`_state`, `_rec`, `_calib`, `_room`, `_oe`, `_gate`, `_written`, `_pend`, `_caches`…). Se limpian en `_on_load` (al abrir otro `.blend`) y parcialmente en `stop`/`unregister`.

**Datos persistentes en el `.blend`:** `Scene.fta` (ajustes), `Scene.fta_takes`, `Object.fta_rows` (mapeo de shape keys), `Object.fta_bones` (mapeo de huesos), `Scene.fta.range_json` (rango de expresiones), acciones de tomas con `use_fake_user` y la propiedad `fta_take`.

## 3. Inventario de funciones

| Área | Implementación | Estado | Verificado en esta auditoría |
|---|---|---|---|
| Servidor HTTP/HTTPS | `start_servers`, `QuietServer`, `Handler` | Funciona | Sí: arranque, rutas, errores HTTP |
| WebSocket binario | `Handler._ws`, `parse_binary` | Funciona (frágil, ver E-03 a E-05) | Sí: protocolo real con cliente propio |
| Certificado HTTPS | `make_cert_py` / OpenSSL | Funciona | Parcial: no hay celular en el entorno |
| Página de captura | `PAGE` (MediaPipe, filtros, UI) | Funciona | Sí con jsdom; sin cámara real |
| Cara (52 gestos) | `apply_face`, `face_values`, `rowmap` | Funciona | Sí: valores llegan a shape keys |
| Mapeo de shape keys | `auto_rows`, `token_rule`, `split_sides` | Funciona | Sí: 7 convenciones de nombres (v3.2) |
| Cabeza / ojos | `apply_head`, `apply_eyes` | Funciona | Sí |
| Cuerpo | `apply_body`, `Chain`, `aim_pole` | Funciona | Sí (rig sintético, v3.1 a 3.4) |
| Manos / dedos | `apply_hands`, `palm_frame` | Funciona | Parcial: sin datos reales de manos |
| IK brazos y piernas | `solve_arm_ik`, `solve_leg_ik` | Funciona | Sí (sintético) |
| Caminar / suelo | `room_update`, `solve_translation`, `_fit_floor` | Funciona | Sí: inclinación 20.1° frente a 20° reales |
| Contactos / colisiones | `measure_body`, `apply_contacts`, `push_out` | Funciona | Sí (sintético) |
| Estabilidad | `_oe_filter`, `_gate_*`, `stabilize` | Funciona | Sí: temblor medido por nivel |
| Calibración | `begin_calibration`, `_calib_step` | Funciona | Sí |
| Rango de expresiones | `set_range`, `get_range`, asistente JS | Funciona | Sí |
| Grabación | `record_frame`, `bake_samples`, `stop_record` | Funciona | Sí: 5 min / 9 000 frames |
| Tomas | `FTA_Take`, `apply_take`, `release_takes` | Funciona | Sí |
| Audio | `/audio`, `attach_audio` | Funciona | Sí (WAV sintético); sin micrófono real |
| Limpieza | `clean_action`, `_gauss_zero_phase`, `_rdp` | Funciona | Sí: 0 frames de retraso |
| Exportación | `FTA_OT_take_export` (FBX/BVH) | Funciona | Sí: archivos generados |
| Perfiles | `FTA_OT_profile_save/load` | Funciona | Sí: ida y vuelta |
| Perfil de dispositivo | `detectDevice`, `benchStep` (JS) | Funciona | Sí con jsdom |

## 4. Errores encontrados

Severidad: **C** crítico (pérdida de datos o el addon queda inutilizable), **A** alto, **M** medio, **B** bajo.

| ID | Sev. | Error | Evidencia | Fase |
|---|---|---|---|---|
| E-01 | C | Si `register()` falla a mitad, deja clases registradas y el addon **no se puede volver a activar** hasta reiniciar Blender | Prueba 11: "already registered as a subclass 'FTA_MapItem'". Ya ocurrió en la v3.2 | 1 |
| E-02 | C | Desactivar el addon (o recargarlo) **mientras graba descarta la toma** sin guardarla | Prueba 9: 40 muestras en memoria, 0 tomas guardadas | 1 |
| E-03 | C | Un mensaje WebSocket mal formado (corto, con conteos absurdos, JSON que no es objeto) **cierra la conexión**; la página tarda ~5 s en reconectar y se pierden cuadros | Prueba 5 | 1 |
| E-04 | C | Al detener el servidor, la cuenta regresiva queda pendiente y **al volver a iniciarlo graba sola** | Lectura de `poll`/`FTA_OT_stop` | 1 |
| E-05 | A | Mensajes fragmentados por WebSocket se acumulan **sin límite de memoria** | Prueba 6: aceptó 3.6 MB sin terminar el mensaje | 1 |
| E-06 | A | Valores no finitos (NaN/Inf) se aplican: un cuadro con NaN en la matriz produce un **tirón de 7°** en el cuello | probe_nan | 1 |
| E-07 | A | Audio subido que no se asigna a una toma deja el **archivo temporal para siempre** | Prueba 8 | 1 |
| E-08 | A | Condición de carrera en la cola de audio: un audio que llega mientras `poll` la reescribe **se pierde** | Lectura: `_state["audio_q"] = keep` sin candado | 1 |
| E-09 | A | En Windows, `SO_REUSEADDR` permite que **dos Blender abran el mismo puerto** sin error; los cuadros llegan a uno u otro | Semántica de Windows + `allow_reuse_address = 1` heredado | 1 |
| E-10 | A | Detener el servidor no cierra las conexiones abiertas: la página sigue "conectada" a un servidor detenido | Prueba 10 | 1 |
| E-11 | M | El error de puerto ocupado se muestra crudo ("[Errno 98] Address already in use") | Prueba 2 | 1 |
| E-12 | M | `unregister()` puede quedar a medias si una clase falla al desregistrarse | Lectura | 1 |
| E-13 | M | El temporizador consulta 120 veces por segundo aunque no lleguen datos (CPU en reposo) | Lectura de `poll` | 1 |
| E-14 | M | Grabación larga en memoria: ~104 MB cada 5 min (30 min ≈ 600 MB) | probe_rec | 5 |
| E-15 | M | `apply_take` cambia el rango de frames de la escena sin avisar | Lectura | 5 |
| E-16 | B | El estado (cuenta regresiva, REC) solo se envía a la página cuando llegan cuadros: sin cara en la imagen, la página no se actualiza | Lectura de `_ws` | 9 |
| E-17 | B | Archivos abiertos sin `with` (certificado) y socket sin cerrar si `local_ip` falla | ruff SIM115 | 1 |
| E-18 | C | Calibrar con la cabeza un poco girada hace **saltar el cuello hasta 61°** al terminar y tarda segundos en volver: la media de rotaciones se normaliza con `Vector.normalized()`, que en 4D deja la cuarta componente sin tocar | Hallado durante la Fase 1 al probar E-06 con la cabeza girada (probe_cal) | 1 |

## 5. Cuellos de botella de rendimiento (medidos)

| Punto | Medida | Comentario |
|---|---|---|
| Recalcular malla pesada en Blender (Lynae, 90 865 vértices, 145 shape keys) | 35 ms por cambio de shape key, 23 ms por cambio de huesos | Es el límite real en modelos pesados; ya mitigado con escritura única y límite adaptativo |
| Proceso Python por cuadro | 2–6 ms (cara) | Aceptable |
| Horneado de toma | 1.1 s para 9 000 frames × 70 canales | Aceptable |
| Memoria de grabación | ~104 MB / 5 min | Ver E-14 |
| `measure_body` | Bucle Python por vértice (hasta 40 000 muestreados) | Una vez por personaje; candidato a numpy |
| Sondeo del temporizador | 120 Hz constante | Ver E-13 |
| Navegador | Depende del equipo; 640×480 por defecto y perfil automático | Medición real pendiente con cámara |

## 6. Deuda técnica

- **Un solo archivo de 5 904 líneas**, con la página web (1 171 líneas) embebida como texto. Dificulta revisar y probar. Separarlo exige pasar a un paquete (carpeta) o a una Extensión de Blender (Fase 10).
- **Unos 30 diccionarios globales** de estado. Funcionan, pero el reinicio de estado está repartido entre `_on_load`, `go_tpose`, `reset_head`, `stop` y `unregister`.
- **26 `except Exception` genéricos**, 14 de ellos con `pass` (`ruff BLE001`/`S110`): esconden errores reales.
- **Sin pruebas automáticas en el repositorio** (se añaden en la Fase 1).
- **Código duplicado**: `solve_arm_ik` y `solve_leg_ik`; tres caminos de reinicio de filtros.
- **Rutas de mapeo heredadas** (`auto_keys_from_names`, `EXTRA`) conviven con el reconocimiento por palabras.
- **Interfaz solo en español**, sin sistema de traducción de Blender (`bpy.app.translations`).
- Variable JS `busy` sin uso desde la v3.3.

## 7. Riesgos de compatibilidad

| Riesgo | Detalle | Mitigación actual | Fase |
|---|---|---|---|
| Blender 4.0–4.3 | Sin acciones con slots (`fcurve_ensure_for_datablock`, `Action.slots`, `layers`) ni `SequenceEditor.strips` | Hay ramas de compatibilidad, **sin probar** en 4.x | 10 |
| Formato de addon | Addon heredado con `bl_info`; Blender 4.2+ promueve las Extensiones (`blender_manifest.toml`) | Sigue funcionando en 5.1 | 10 |
| Navegadores | Safari iOS: WebSocket con certificado propio puede fallar; formatos de MediaRecorder | Respaldo HTTP; detección de formato | 9 |
| MediaPipe | Versión fijada 0.10.14 desde CDN | Fijada (no cambia sola) | 7 |
| Windows | Puertos (E-09), firewall, rutas con acentos | — | 1 / 10 |
| Python | Mínimo requerido 3.7 (vermin) | Blender 4.0 usa 3.10: sin riesgo | — |

## 8. Dependencias

| Dependencia | Dónde | Tipo | Riesgo |
|---|---|---|---|
| Blender `bpy`, `mathutils`, `gpu`, `bpy_extras` | addon | Incluida en Blender | API cambiante entre versiones |
| `numpy` | ajuste del suelo (PCA) | Incluida en Blender | Bajo; hay alternativa si falla |
| `cryptography` u OpenSSL | certificado HTTPS | Opcional | Sin ella no hay cámara en el celular |
| MediaPipe Tasks Vision 0.10.14 | jsDelivr | Internet (primera carga) | Sin internet no hay seguimiento |
| Modelos `.task` (cara, pose full/heavy/lite, manos) | storage.googleapis.com | Internet | Ídem |
| Fuente Geist | Google Fonts | Internet | Solo estética |
| qrcodejs 1.0.0 | cdnjs | Internet | Sin él no se dibuja el QR (la URL sigue visible) |

No hay paquetes de Python externos que instalar.

## 9. Seguridad (para la Fase 10)

- El servidor escucha en `0.0.0.0` **sin autenticación**: cualquier equipo de la misma red puede enviar datos, iniciar o detener grabaciones y subir audio (hasta 80 MB por petición).
- El certificado es propio y su clave privada vive en la carpeta de configuración de Blender del usuario.
- La página QR inserta la URL y la nota sin escapar (contenido generado localmente, riesgo bajo).
- Propuesta: un token aleatorio por sesión en la URL del QR y de la webcam, y límite total de almacenamiento temporal de audio.

## 10. Hoja de ruta priorizada

| Fase | Versión | Objetivo | Criterio de validación |
|---|---|---|---|
| **1** | 4.1.0 | Estabilidad: E-01 a E-13, E-17 y E-18 | Batería de estabilidad en Blender 5.1.2 en verde; las funciones existentes siguen pasando |
| 2 | 4.2.0 | Cara: precisión de cejas, ojos, mandíbula y labios; lip-sync; transiciones; calibración | Prueba de gestos con datos grabados reales; medición de temblor y respuesta |
| 3 | 4.3.0 | Cuerpo y manos: torsiones, codos, rodillas, pies, dedos, proporciones | Rigs Mixamo, Rigify, MMD y VRoid sin torsiones ni giros bruscos en secuencias de prueba |
| 4 | 4.4.0 | Filtrado: revisar One Euro, interpolación de rotaciones, optimización de keys | Comparativa antes y después (temblor, retraso, fidelidad) por nivel |
| 5 | 4.5.0 | Grabación y audio: E-14, E-15, recuperación de tomas, tiempos | Toma de 30 min con memoria acotada; audio alineado ±1 frame |
| 6 | 4.6.0 | Compatibilidad de personajes y validación de mapeos | Informe por convención; mapeo manual nunca se pisa sin avisar |
| 7 | 4.7.0 | Rendimiento: `measure_body`, sondeo, navegador | Benchmarks antes y después |
| 8 | 4.8.0 | Interfaz de Blender en 10 secciones | Revisión de flujo completo |
| 9 | 4.9.0 | Interfaz del navegador: selección de cámara, estado, E-16 | PC y celular |
| 10 | 5.0.0 | Seguridad, Blender 4.x, Extensión, QA final | Lista completa de la fase |

## 11. Límites del entorno de prueba

- **Sin cámara, micrófono ni GPU:** MediaPipe no se ejecuta aquí. La captura real se valida con datos sintéticos que siguen el formato exacto de MediaPipe, y en el Blender del autor cuando está abierto.
- **Linux:** los fallos propios de Windows (E-09) se corrigen según la documentación del sistema, pero no se pueden ejecutar aquí.
- **Sin interfaz:** los paneles se validan dibujándolos con un `layout` simulado, no a la vista.

---

## Estado de las fases

| Fase | Estado | Resultado |
|---|---|---|
| 0 — Auditoría | ✅ Completa | Este documento |
| 1 — Estabilidad (4.1.0) | ✅ Completa | E-01 a E-13, E-17 y E-18 corregidos. `tests/test_stability.py`: **24 de 24** en Blender 5.1.2. La 4.0.0 con la misma batería falla las 13 pruebas de errores y pasa las 7 de regresión y estrés. Ver detalle abajo |
| 2 — Cara (4.2.0) | Pendiente | — |

### Fase 1 — detalle de la validación

**Cómo se probó.** Blender 5.1.2 real sin interfaz (paquete `bpy` de PyPI, Linux). Las pruebas encienden el servidor de verdad y hablan con él por WebSocket y HTTP como lo hace la página, con cuadros en el formato binario exacto de la página.

**Qué cubre la batería** (24 pruebas):
- Una prueba por error E-01 a E-13 y E-18, que falla en la 4.0.0 y pasa en la 4.1.0 (E-01 tiene dos: registro a medias y recarga sin desactivar).
- Regresión: la cara llega a las shape keys; cuadros de cuerpo (pose, visibilidad, imagen) intactos; grabar, revisar, limpiar, exportar FBX y borrar una toma; perfil de personaje ida y vuelta; rango de expresiones por la red; los 11 paneles se dibujan.
- Estrés: 3 000 cuadros por 25 conexiones que se abren y cierran: llegan los 3 000, no quedan hilos vivos y la memoria no crece.
- Al final, desactivar el addon deja Blender sin clases, propiedades, temporizadores ni puertos abiertos.

**Lo que no se pudo probar aquí** (queda para la prueba en el PC del autor):
- E-09 es propio de Windows (`SO_EXCLUSIVEADDRUSE`). La corrección sigue la documentación de Windows, pero solo se ejecutó el camino de Linux.
- Captura real con cámara y micrófono: no hay hardware en el entorno de prueba.
- Paneles a la vista: se dibujan con un `layout` simulado.

**Hallazgo durante la fase.** E-18 no estaba en la auditoría: apareció al probar E-06 con la cabeza girada en lugar de recta. Era el error más visible para el usuario de toda la lista, porque ocurría en cada calibración con la cabeza no del todo de frente.
