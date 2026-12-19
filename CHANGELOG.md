# Changelog

Todos los cambios importantes de **Face Tracker by Alex**. El formato sigue [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/) y el proyecto usa [versionado semántico](https://semver.org/lang/es/).

Las referencias **E-xx** apuntan a los errores documentados en [DEVELOPMENT_ROADMAP.md](DEVELOPMENT_ROADMAP.md).

## [4.1.0] — 2026-12-18 · Fase 1: estabilidad

Sin funciones nuevas: esta versión hace que lo existente sea confiable. Verificado con `tests/test_stability.py` en Blender 5.1.2 (24 de 24 pruebas). La 4.0.0, con la misma batería, falla las 13 pruebas de errores y pasa las 7 de regresión y estrés, lo que confirma que las pruebas miden los errores y no otra cosa.

### Corregido
- **E-18 — La calibración hacía saltar el cuello hasta 61°** cuando calibrabas con la cabeza un poco girada, y tardaba segundos en volver. Causa: la media de rotaciones se normalizaba con `Vector.normalized()`, que en 4D deja la cuarta componente sin tocar. Ahora se normaliza como cuaternión.
- **E-01 — Un registro fallido dejaba el addon imposible de reactivar** ("already registered"). El registro ahora es atómico y limpia restos de cargas anteriores, incluida una recarga sin desactivar.
- **E-02 — Desactivar o recargar el addon mientras grababa perdía la toma.** Ahora se guarda como toma antes de desactivar.
- **E-03 — Un mensaje mal formado cortaba la conexión** y la página perdía ~5 s de captura. Ahora se descarta solo ese mensaje.
- **E-04 — Detener el servidor durante la cuenta regresiva** hacía que, al volver a iniciarlo, empezara a grabar solo.
- **E-05 — Mensajes fragmentados sin límite de memoria.** Tope de 2 MB por mensaje (un cuadro real pesa ~1 KB).
- **E-06 — Valores NaN o infinitos llegaban a los huesos** (tirón de 7.7° en el cuello). Se descartan solo las partes dañadas del cuadro.
- **E-07 — Audio que no se asignaba a ninguna toma quedaba en disco para siempre.** Se borra a los 30 s, y el audio temporal de sesiones anteriores se limpia al iniciar el servidor.
- **E-08 — Condición de carrera en la cola de audio** que podía perder una grabación de voz.
- **E-09 — En Windows, dos Blender podían abrir el mismo puerto sin error.** Ahora el puerto se pide en exclusiva.
- **E-10 — Detener el servidor dejaba conexiones abiertas**: la página seguía "conectada" a un servidor apagado. Ahora se cierran (en 0.3 s) y la página se reconecta sola al volver.
- **E-11 — Mensaje de puerto ocupado ilegible.** Ahora dice qué pasa: "El puerto 8765 ya está en uso: puede haber otro Blender con el servidor encendido".
- **E-12 — `unregister()` podía quedar a medias** si una clase fallaba; ahora cada paso es independiente.
- **E-13 — El temporizador consultaba 120 veces por segundo** aunque no llegaran datos. En reposo baja a 20 Hz y vuelve a 120 Hz al llegar un cuadro.
- **E-17 — Archivos y sockets que no se cerraban** (certificado HTTPS, IP local).
- El modo "revisando toma" y la pausa ya no sobreviven a desactivar y reactivar el addon.
- Peticiones HTTP con datos de tipo incorrecto ya no cortan la conexión (responden 400).

### Añadido
- Tope de 500 MB para el audio temporal en disco (responde 507 si se supera).
- Registro interno de problemas de red (`_netlog`) y contador de cuadros descartados, para el diagnóstico de la Fase 8.
- Batería de pruebas `tests/` (estabilidad y regresión) ejecutable con el paquete `bpy` de PyPI.

## [4.0.0] — 2026-12-09

### Añadido
- Tomas con cuenta regresiva, acciones separadas por toma y panel de tomas.
- Audio de la toma grabado en el navegador y sincronizado en el editor de secuencias.
- Limpieza de tomas sin retraso y reducción de keyframes; exportación FBX y BVH.
- Asistente de calibración del rango de expresiones; perfiles de personaje; atajos de teclado en la página.

## [3.x] — 2026-11-30

### Añadido
- Caminar por la habitación con análisis del suelo y pies anclados (3.4).
- Contactos con el propio cuerpo, colisiones medidas de la malla e IK de brazos (3.1).
- Reconocimiento de shape keys por palabras para CC4, VRoid, MMD, Daz, Fuse y Ready Player Me, con visemas (3.2).
- WebSocket binario, cola de cuadros y límite adaptativo de fps (3.3, 3.5).
- Estabilidad en dos etapas con zona de retención (3.2); configuración automática según el dispositivo (3.6).
- Grabación remuestreada al fps de la escena, sin cuadros perdidos (3.0).

## [2.2.0]
- Versión inicial publicada: cara, cabeza, cuerpo y dedos con MediaPipe; mapeo automático de huesos y shape keys; conexión por QR para el celular.
