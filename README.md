<p align="center">
  <img src="docs/banner.png" alt="Face Tracker by Alex — Facial motion capture for Blender" width="100%">
</p>

<p align="center">
  <b>Captura de movimiento facial y corporal en tiempo real para Blender, usando la cámara de tu PC o de tu celular.</b><br>
  <sub>Real-time facial & body motion capture for Blender using your webcam or phone.</sub>
</p>

<p align="center">
  <img alt="Blender 4.0+" src="https://img.shields.io/badge/Blender-4.0%2B-E87D0D?logo=blender&logoColor=white">
  <img alt="Versión 2.2.0" src="https://img.shields.io/badge/versi%C3%B3n-2.2.0-8b5cf6">
  <img alt="MediaPipe" src="https://img.shields.io/badge/MediaPipe-Tasks%20Vision-0097A7">
  <img alt="Python" src="https://img.shields.io/badge/Python-bpy-3776AB?logo=python&logoColor=white">
  <img alt="Licencia GPL-3.0" src="https://img.shields.io/badge/licencia-GPL--3.0-blue">
</p>

---

## ¿Qué es?

**Face Tracker by Alex** es un addon para Blender que mueve la cara, la cabeza y el cuerpo de tu personaje con tu propia cámara. Nació de un problema real: animar a mano las expresiones faciales de mis modelos tomaba demasiado tiempo. Con este addon, haces el gesto frente a la cámara y el personaje lo copia al instante, y puedes grabarlo como animación.

El seguimiento corre en el navegador con **MediaPipe**, y el addon recibe los datos a través de un pequeño servidor local. Por eso no hay que instalar librerías de Python dentro de Blender.

## Funciones

- **Expresiones faciales**: los 52 gestos estilo ARKit (parpadeo, cejas, boca, mirada…) se conectan con las shape keys de tu modelo.
- **Cabeza y cuello**: rotación y posición de la cabeza, con reparto ajustable entre cuello y cabeza.
- **Cuerpo**: seguimiento de pose (cadera, columna, brazos y piernas) con el modelo *Pose Landmarker*.
- **Dedos**: seguimiento de manos y dedos con *Hand Landmarker*.
- **PC o celular**: usa la webcam del computador o escanea un **código QR** para usar la cámara del celular (misma red Wi‑Fi).
- **Detección automática**: reconoce huesos y shape keys de modelos Mixamo, Rigify, MMD (nombres en japonés) y rigs genéricos.
- **Mapeo editable**: elige qué gesto mueve cada shape key, con fuerza y rango por gesto, y ajuste fino.
- **Grabación**: graba la actuación como keyframes en la línea de tiempo.
- **Herramientas de ajuste**: calibrar la pose neutra, suavizado, espejo izquierda/derecha, probar el mapeo y volver a la pose T.

## Requisitos

- **Blender 4.0 o superior** (probado en Blender 5.1).
- Conexión a internet la primera vez que abres la página de seguimiento (carga MediaPipe y sus modelos desde CDN).
- Un navegador moderno: Chrome o Edge recomendados.
- Para usar el celular: PC y celular conectados a la **misma red Wi‑Fi**.
- *Opcional*: OpenSSL, que se usa para crear el certificado HTTPS local que necesita la cámara del celular. Si no lo encuentra, el addon usa su propio método.

## Instalación

1. Descarga [`face_tracker_alex.py`](face_tracker_alex.py) (o el repositorio completo como ZIP).
2. En Blender ve a **Edit → Preferences → Add-ons**.
3. Abre el menú **⌄** (arriba a la derecha) → **Install from Disk…** y elige `face_tracker_alex.py`.
4. Activa la casilla **Face Tracker by Alex**.
5. En la vista 3D pulsa **N** y abre la pestaña **Face Tracker**.

## Uso rápido

1. Selecciona tu personaje (la armadura o la malla con shape keys).
2. Pulsa **Detectar huesos y shape keys**.
3. Pulsa **Iniciar servidor**.
4. Elige **Abrir con la webcam de la PC** o **Mostrar QR para el celular**.
5. Mira al frente y pulsa **Calibrar**.
6. ¡Muévete! Cuando quieras guardar la animación, pulsa **Grabar / Parar**.

> **Consejo:** si alguna expresión se ve exagerada o no se mueve, ajústala en **Shape keys del modelo → Ajuste fino**.

## Paneles

| Panel | Para qué sirve |
|-------|----------------|
| **Face Tracker by Alex** | Servidor, cámara (PC o QR), grabación, calibración y pose T |
| **Cara** | Ganancia, suavizado y espejo de las expresiones |
| **Cabeza** | Rotación, posición y reparto con el cuello |
| **Cuerpo** | Cadera, desplazamiento y profundidad |
| **Shape keys del modelo** | Qué gesto mueve cada shape key |
| **Ajuste fino** | Fuerza y rango de cada gesto |
| **Mapeo de huesos** | Qué hueso corresponde a cada parte del cuerpo |
| **Dedos** | Mapeo de los huesos de los dedos |

## Cómo funciona

```
Cámara ──► Navegador (MediaPipe: cara, pose y manos)
                │  landmarks + blendshapes
                ▼
     Servidor local del addon (HTTP 8765 / HTTPS 8766)
                │
                ▼
   Blender: shape keys + rotación de huesos (+ keyframes al grabar)
```

## Solución de problemas

- **El celular no abre la cámara:** el navegador exige HTTPS. Acepta el aviso del certificado local la primera vez.
- **El celular no conecta:** revisa que ambos equipos estén en la misma red y que el firewall permita los puertos 8765 y 8766.
- **Pocos fps:** cierra otras pestañas, activa la aceleración por hardware del navegador y usa buena iluminación.

## Licencia

Este proyecto se distribuye bajo la licencia **GNU General Public License v3.0 o posterior**, la misma familia de licencias que usa Blender. Puedes usarlo, estudiarlo, modificarlo y compartirlo; si distribuyes una versión modificada, también debe publicarse bajo GPL‑3.0 con su código fuente. Consulta el archivo [LICENSE](LICENSE) para el texto completo.

## Autor

**Alexander Casanova**, artista 3D y desarrollador creativo · Ingeniería Multimedia, Universidad Autónoma de Occidente (Cali, Colombia).

- Portafolio: [alex0ln.github.io](https://alex0ln.github.io)
- LinkedIn: [Harold Alexander Arce Casanova](https://www.linkedin.com/in/harold-alexander-arce-casanova-5689882a9)
- Instagram: [@alexx._0l](https://www.instagram.com/alexx._0l/)

---

<sub>Usa <a href="https://ai.google.dev/edge/mediapipe/solutions/vision/face_landmarker">MediaPipe Tasks Vision</a> de Google para la detección de cara, pose y manos.</sub>
