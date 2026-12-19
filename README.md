<p align="center">
  <img src="docs/banner.png" alt="Face Tracker by Alex — Captura de movimiento facial y corporal para Blender" width="100%">
</p>

<p align="center">
  <b>Captura de movimiento facial y corporal en tiempo real para Blender, con la cámara de tu PC o de tu celular.</b><br>
  <sub>Real-time facial & body motion capture for Blender using your webcam or phone — no suit, no markers, no Python packages.</sub>
</p>

<p align="center">
  <img alt="Blender 4.0+" src="https://img.shields.io/badge/Blender-4.0%2B-E87D0D?logo=blender&logoColor=white">
  <img alt="Versión 4.1.0" src="https://img.shields.io/badge/versi%C3%B3n-4.1.0-8b5cf6">
  <img alt="Pruebas 24 de 24" src="https://img.shields.io/badge/pruebas-24%2F24-22c55e">
  <img alt="MediaPipe" src="https://img.shields.io/badge/MediaPipe-Tasks%20Vision-0097A7">
  <img alt="Probado en Blender 5.1" src="https://img.shields.io/badge/probado%20en-Blender%205.1-E87D0D">
  <img alt="Licencia GPL-3.0" src="https://img.shields.io/badge/licencia-GPL--3.0-blue">
</p>

<p align="center">
  <a href="#instalación">Instalación</a> ·
  <a href="#uso-rápido">Uso rápido</a> ·
  <a href="#funciones">Funciones</a> ·
  <a href="#flujo-de-trabajo-profesional">Flujo profesional</a> ·
  <a href="#solución-de-problemas">Problemas</a> ·
  <a href="#novedades">Novedades</a>
</p>

---

## ¿Qué es?

**Face Tracker by Alex** es un addon para Blender que mueve la cara, la cabeza, el cuerpo y los dedos de tu personaje con tu propia cámara, y graba la actuación como animación lista para usar o exportar.

El seguimiento corre en el navegador con **MediaPipe** (de Google) y el addon recibe los datos por una conexión local. Por eso **no hay que instalar librerías de Python dentro de Blender**: es un solo archivo `.py`.

Nació de un problema real: animar a mano las expresiones de mis modelos tomaba demasiado tiempo. Con el addon haces el gesto frente a la cámara y el personaje lo copia al instante.

## Funciones

### Captura
- **52 expresiones faciales** estilo ARKit (parpadeo, mirada, cejas, mejillas, boca, lengua) conectadas a las shape keys de tu modelo, más **visemas** (A, I, U, E, O, PP, FF…) para lip-sync.
- **Cabeza y cuello**, con reparto ajustable entre ambos, y **huesos de los ojos** que siguen tu mirada.
- **Cuerpo completo**: cadera, columna, hombros, brazos y piernas, con **codos y rodillas que se doblan en el plano correcto**.
- **Dedos** de las dos manos, y giro de muñeca aunque no actives el seguimiento de dedos.
- **Caminar por la habitación**: posición real en 3D (también acercarte y alejarte de la cámara), **análisis automático del suelo**, pasos escalados al tamaño del personaje y **pies anclados** que no patinan.
- **Contactos con el propio cuerpo**: si te tocas la cabeza, el personaje se toca la suya aunque tenga otras proporciones.
- **Colisiones**: el addon mide la malla del personaje y evita que manos y codos atraviesen la cabeza, el torso o las piernas.

### Calidad y estabilidad
- **Filtrado en dos etapas** (One Euro en el navegador y en Blender) con selector de **Estabilidad**: Rápida, Equilibrada, Estable o Cine.
- **Zona de retención**: con la cara quieta no tiembla nada; los movimientos reales pasan sin retraso.
- **Calibración de expresiones**: un asistente mide el rango de *tu* cara para que tu máximo sea el 100 % del personaje.
- **Parpadeo inteligente**: cierre completo aunque la cámara no llegue al 100 %, sincronización de ambos ojos y guiños respetados.

### Producción
- **Tomas con nombre**: cuenta regresiva, cada toma como animación separada y una lista para revisar, renombrar o borrar.
- **Audio sincronizado**: graba tu voz desde el navegador y aparece en la línea de tiempo en el frame exacto.
- **Limpieza sin retraso**: suavizado de la toma completa hacia adelante y hacia atrás, y reducción de keyframes.
- **Exportación** a **FBX** (huesos y shape keys, para Unity o Unreal) o **BVH**.
- **Perfiles de personaje**: guarda el mapeo, los ajustes y la calibración en un archivo y reutilízalos.

### Compatibilidad
- **Detección automática** de huesos y shape keys para **Mixamo, Rigify, VRoid/VRM, MMD** (nombres en japonés), **Character Creator 3/4, Ready Player Me, Daz, Fuse** y rigs genéricos.
- **Varias mallas a la vez**: pestañas, cejas, dientes y lengua se mueven junto con la cara.
- **PC o celular**: usa la webcam o escanea un **código QR** con el celular (misma red Wi-Fi).
- **Configuración automática según tu equipo**: detecta la tarjeta gráfica, los núcleos y si es celular, y elige resolución, modelo de IA y nivel de detalle.

## Requisitos

| | |
|---|---|
| **Blender** | 4.0 o superior (desarrollado y probado en **Blender 5.1**) |
| **Navegador** | Chrome o Edge recomendados. Safari en iPhone también funciona |
| **Internet** | Solo la primera vez que abres la página, para descargar MediaPipe y sus modelos |
| **Celular** *(opcional)* | En la misma red Wi-Fi que el PC |
| **OpenSSL** *(opcional)* | Para el certificado HTTPS local que pide la cámara del celular. Si no está, el addon usa su propio método |

## Instalación

1. Descarga [`face_tracker_alex.py`](face_tracker_alex.py) (botón **Download raw file**) o el repositorio como ZIP.
2. En Blender ve a **Edit → Preferences → Add-ons**.
3. Abre el menú **⌄** (arriba a la derecha) → **Install from Disk…** y elige `face_tracker_alex.py`.
4. Activa **Face Tracker by Alex**.
5. En la vista 3D pulsa **N** y abre la pestaña **Face Tracker**.

> **Actualizar:** instala el archivo nuevo encima del anterior y reinicia Blender. Tus mapeos y calibraciones se guardan dentro de cada `.blend`.

## Uso rápido

1. Pulsa **Detectar huesos y shape keys** (el addon encuentra solo tu personaje).
2. Pulsa **Iniciar servidor**.
3. Elige **Abrir con la webcam de la PC** o **Mostrar QR para el celular**.
4. En la página, pulsa **Encender cámara** y elige el modo: **Rostro**, **Cuerpo** o **Los dos**.
5. Mira al frente con la cara relajada y pulsa **Calibrar**.
6. Para grabar, pulsa **Grabar toma** (o **Espacio** en la página). Tras la cuenta regresiva, actúa y vuelve a pulsar para terminar.

> **Primera vez con un personaje:** haz también **Calibrar expresiones** en la página (unos 20 segundos) para que el personaje aproveche todo tu rango de gestos.

## Flujo de trabajo profesional

### 1. Preparar el personaje
- **Detectar huesos y shape keys** asigna cada shape key al gesto que le corresponde. Revisa el panel **Shape keys del modelo**: tiene buscador, filtro "solo asignadas" y contador.
- Si el modelo trae **drivers** que pisan las shape keys (común en CC4, VRM o Daz), el panel lo avisa y **Silenciar drivers en conflicto** los desactiva sin borrarlos.
- Para el cuerpo, pulsa **Medir cuerpo** en **Contactos y colisión** y activa **Ver colisiones** para comprobar las formas.
- Cuando todo esté a tu gusto, **Guardar perfil** para reutilizarlo en otros proyectos.

### 2. Calibrar
- **Calibrar** guarda tu pose neutra (cabeza, cuerpo y expresión), promediando medio segundo.
- **Calibrar expresiones** (en la página) recorre 7 pasos: cara neutra, boca abierta, sonrisa, cejas arriba, ceño, ojos cerrados y beso.
- Para **caminar**: aléjate hasta verte de cuerpo entero, quédate quieto unos 2 segundos hasta que el panel diga **Suelo listo**, y pulsa **Calibrar** en el punto de partida.

### 3. Grabar tomas
- **Grabar toma** cuenta regresiva (0 a 10 s) y graba. Cada toma se guarda como `Toma_001`, `Toma_002`… con su propia animación.
- Con **Grabar mi voz con la toma** activado en la página, el audio aparece en el editor de secuencias alineado con la animación.
- Durante la grabación se guardan **todos** los cuadros de la cámara aunque el viewport vaya más lento, y al terminar se remuestrean al fps de tu escena.

### 4. Revisar, limpiar y exportar
- En el panel **Tomas**: **Ver toma** la pone en el personaje (el directo se pausa); **Directo** vuelve a la cámara.
- **Limpiar toma** crea una copia suavizada sin retraso y con menos keyframes; la original no se toca.
- **FBX** o **BVH** exporta la toma seleccionada.

> Guarda el `.blend` antes de grabar con audio: los archivos de voz se copian a la carpeta `face_tracker_audio` junto al proyecto.

## Atajos de teclado (en la página)

| Tecla | Acción |
|---|---|
| <kbd>Espacio</kbd> | Grabar / parar (o cancelar la cuenta regresiva) |
| <kbd>C</kbd> | Calibrar |
| <kbd>P</kbd> | Pausa (pose T) / reanudar |
| <kbd>1</kbd> <kbd>2</kbd> <kbd>3</kbd> | Modo Rostro / Cuerpo / Los dos |
| <kbd>H</kbd> | Detectar dedos |
| <kbd>Esc</kbd> | Cancelar el asistente de expresiones |

## Paneles

| Panel | Para qué sirve |
|---|---|
| **Face Tracker by Alex** | Servidor, cámara, estabilidad, calibración, grabación, rendimiento y perfiles |
| **Tomas** | Lista de tomas: revisar, renombrar, borrar, limpiar y exportar |
| **Caminar y suelo** | Desplazamiento por la habitación, escala de pasos, pies anclados y estado del suelo |
| **Contactos y colisión** | Contactos con el cuerpo, colisiones, pies sobre el suelo y vista de colisiones |
| **Cara** | Ganancia, rango de expresiones, parpadeo y huesos de los ojos |
| **Cabeza** | Rotación, posición y reparto con el cuello |
| **Cuerpo** | Cadera, codos y rodillas, muñecas y confianza de las articulaciones |
| **Shape keys del modelo** | Qué gesto mueve cada shape key, con buscador y ajuste fino |
| **Mapeo de huesos / Dedos** | Qué hueso corresponde a cada parte del cuerpo |

## Cómo funciona

```
 Cámara (PC o celular)
        │
        ▼
 Navegador ─ MediaPipe: cara (52 gestos + matriz de cabeza), pose (33 puntos) y manos
        │    filtro One Euro · perfil automático según tu equipo · voz (opcional)
        │
        │  WebSocket binario (~1 KB por cuadro)  ·  HTTP como respaldo
        ▼
 Servidor local del addon  (HTTP 8765 · HTTPS 8766 para el celular)
        │
        ▼
 Blender
   ├─ cara: mapeo de gestos → shape keys (todas las mallas del personaje)
   ├─ cuerpo: rotaciones, IK de brazos y piernas, contactos, colisiones, suelo
   ├─ estabilización final + límite adaptativo de fps
   └─ grabación → acciones por toma (+ audio en el editor de secuencias)
```

## Rendimiento

- El panel principal muestra **"Recibe X fps · aplica Y fps"** y **"Blender ocupado N ms por cuadro"**, y la página indica dónde se pierden los fps: cámara, detección, red o Blender.
- El addon ajusta solo el ritmo para que Blender no se trabe con modelos pesados. Puedes fijar un límite manual.
- La cámara arranca en la resolución adecuada para tu equipo y **nunca se reconfigura sola** durante la captura.
- **Modelos muy pesados** (por ejemplo MMD con cientos de cuerpos rígidos): desactiva la física o la subdivisión en el viewport mientras capturas.

## Solución de problemas

| Problema | Solución |
|---|---|
| El celular no abre la cámara | El navegador exige HTTPS: acepta el aviso del certificado local la primera vez |
| El celular no conecta | Ambos equipos en la misma red; permite los puertos 8765 y 8766 en el firewall |
| Pocos fps | Revisa el diagnóstico de la página; cierra pestañas, activa la aceleración por hardware del navegador y usa buena luz |
| Blender se traba | Mira "Blender ocupado" en el panel; deja **Auto** activado y oculta físicas o subdivisión |
| Una expresión no se mueve | Revisa **Shape keys del modelo** (puede estar sin asignar o con un driver en conflicto) |
| Un gesto se ve exagerado o débil | Haz **Calibrar expresiones** o ajusta la fuerza en **Ajuste fino** |
| El personaje no se mueve | Puede estar en **Pose T** (pulsa Reanudar) o revisando una toma (pulsa **Directo**) |
| El personaje recorre una distancia rara al caminar | Ajusta el **campo de visión** de tu cámara (webcam 60–70°, celular 70–80°) |
| "El puerto 8765 ya está en uso" | Hay otro Blender con el servidor encendido: detenlo o ciérralo e intenta de nuevo |

## Pruebas

El repositorio incluye una batería de pruebas que carga el addon en un Blender real sin interfaz, enciende el servidor y le habla como lo hace la página:

```bash
python3.13 -m venv .venv
.venv/bin/pip install bpy==5.1.2
.venv/bin/python tests/test_stability.py face_tracker_alex.py
```

Cubre los errores corregidos en la 4.1 (conexiones, datos inválidos, registro, grabación, audio), las funciones principales (cara, cuerpo, tomas, exportación, perfiles, paneles) y una prueba de estrés de 3 000 cuadros. La auditoría completa y la hoja de ruta están en [DEVELOPMENT_ROADMAP.md](DEVELOPMENT_ROADMAP.md).

## Novedades

Historial completo en [CHANGELOG.md](CHANGELOG.md).

### 4.1.0 — estabilidad
- La calibración ya no hace saltar el cuello cuando calibras con la cabeza un poco girada.
- Un mensaje dañado ya no corta la conexión; los valores NaN o infinitos nunca llegan al personaje.
- Desactivar el addon mientras grabas guarda la toma en vez de perderla.
- Detener el servidor cierra las conexiones y cancela la cuenta regresiva pendiente.
- El addon siempre se puede volver a activar, aunque una carga anterior haya fallado.
- El audio temporal se limpia solo y tiene un tope de 500 MB.
- Mensaje claro cuando el puerto está ocupado; en Windows, dos Blender ya no pueden compartir el puerto.
- Menos uso de CPU cuando no llegan datos.

### 4.0.0
- Tomas con cuenta regresiva, acciones separadas y lista de tomas.
- Audio de la toma grabado en el navegador y sincronizado en el editor de secuencias.
- Limpieza de tomas sin retraso y reducción de keyframes; exportación FBX y BVH.
- Asistente de calibración de expresiones y perfiles de personaje.
- Atajos de teclado en la página.

### 3.x
- Caminar por la habitación con análisis del suelo y pies anclados.
- Contactos con el propio cuerpo, colisiones medidas de la malla e IK de brazos.
- Reconocimiento de shape keys por palabras (CC4, VRoid, MMD, Daz, Fuse, Ready Player Me) y visemas.
- Conexión WebSocket binaria, cola de cuadros y límite adaptativo de fps.
- Estabilidad en dos etapas con zona de retención; configuración automática según el dispositivo.
- Grabación sin cuadros perdidos, remuestreada al fps de la escena.

## Licencia

Este proyecto se distribuye bajo la **GNU General Public License v3.0 o posterior**, la misma familia de licencias que usa Blender. Puedes usarlo, estudiarlo, modificarlo y compartirlo; si distribuyes una versión modificada, también debe publicarse bajo GPL-3.0 con su código fuente. Consulta [LICENSE](LICENSE) para el texto completo.

## Autor

**Alexander Casanova**, artista 3D y desarrollador creativo · Ingeniería Multimedia, Universidad Autónoma de Occidente (Cali, Colombia).

- LinkedIn: [Harold Alexander Arce Casanova](https://www.linkedin.com/in/harold-alexander-arce-casanova-5689882a9)
- Instagram: [@alexx._0l](https://www.instagram.com/alexx._0l/)

¿Encontraste un error o tienes una idea? Abre un [issue](https://github.com/Alex0ln/face-tracker-by-alex/issues).

---

<sub>Usa <a href="https://ai.google.dev/edge/mediapipe/solutions/vision/face_landmarker">MediaPipe Tasks Vision</a> de Google para la detección de cara, pose y manos.</sub>
