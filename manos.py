"""Reconocimiento de gestos con la mano:

      mediapipe  ->  21 puntos preentrenados  ->  ~5 reglas geometricas  ->  etiqueta
      (el 20%)                                   (el 20%)                 (el 80%)

Corre en la consola, sin ventana de cámara, y actúa sobre la ventana que esté
en primer plano: cerrar el puño la agarra, la achica y la mueve con la mano;
abrir la mano la restaura. Se cierra con Ctrl+C.

Nada se entrena aquí: no hay dataset propio, ni modelo propio, ni GPU.
"""

import math
import sys
import urllib.request
from pathlib import Path

# Índices de los puntos que devuelve el modelo de mediapipe: 0 muñeca,
# pulgar (1-4), índice (5-8), mayor (9-12), anular (13-16), meñique (17-20).
MUNECA, PULGAR_ARTICULACION, PULGAR_PUNTA, MAYOR_NUDILLO, MENIQUE_NUDILLO = 0, 3, 4, 9, 17
INDICE_PUNTA = 8

# (punta, articulación) por dedo: un dedo está extendido cuando su punta queda
# más lejos de la muñeca que su articulación media. Así la rotación de la mano
# y la distancia a la cámara se cancelan solas.
DEDOS = ((8, 6), (12, 10), (16, 14), (20, 18))
NUDILLOS = (MUNECA, 5, 9, 13, 17)

URL_MODELO = (
    "https://storage.googleapis.com/mediapipe-models/hand_landmarker/"
    "hand_landmarker/float16/1/hand_landmarker.task"
)

# Tamaño al que se achica la ventana agarrada, y tamaño de la ventana chica.
TAMANIO_CHICO = (320, 240)

# Tacto del arrastre: más de 1 recorre más pantalla con el mismo movimiento de
# mano; la animación es la fracción del camino que falta que se hace por cuadro
# (arranca rápido y frena sola); por debajo de la zona muerta es temblor.
SENSIBILIDAD = 1.4
ANIMACION = 0.35
ZONA_MUERTA = 6.0

# Para darlo por puño, cada punta tiene que quedar bastante más cerca de la
# muñeca que su articulación: un puño a medio cerrar ya las acerca, pero no tanto.
MARGEN_PUNO = 0.85

# Zoom con la pinza de la otra mano: apertura pulgar-índice (en unidades de la
# mano) que da el tamaño mínimo o el máximo, y cuánto se agranda respecto del
# tamaño de agarre (320x240).
PINZA_CERRADA = 0.3
PINZA_ABIERTA = 1.5
ZOOM_MINIMO = 0.5
ZOOM_MAXIMO = 3.0

# Ventanas del escritorio que nunca se agarran (se rompería la interfaz).
CLASES_PROTEGIDAS = {"Progman", "WorkerW", "Shell_TrayWnd", "Windows.UI.Core.CoreWindow"}

# ShowWindow
SW_MAXIMIZE = 3
SW_RESTORE = 9


def _distancia(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def dedos_extendidos(puntos):
    """(pulgar, índice, mayor, anular, meñique) extendidos, de 21 puntos (x, y)."""
    muneca = puntos[MUNECA]
    dedos = tuple(
        _distancia(puntos[punta], muneca) > _distancia(puntos[articulacion], muneca)
        for punta, articulacion in DEDOS
    )
    # El pulgar bisagra de costado, fuera del plano de la palma: está afuera
    # cuando su punta se aleja del nudillo del meñique.
    pulgar = _distancia(puntos[PULGAR_PUNTA], puntos[MENIQUE_NUDILLO]) > _distancia(
        puntos[PULGAR_ARTICULACION], puntos[MENIQUE_NUDILLO]
    )
    return (pulgar, *dedos)


def clasificar(puntos):
    """Nombra el gesto de una mano: puno, palma, paz, pulgar arriba, ok o desconocido."""
    pulgar, indice, mayor, anular, menique = dedos_extendidos(puntos)
    escala = _distancia(puntos[MUNECA], puntos[MAYOR_NUDILLO]) or 1e-6

    # El OK primero: su círculo de pulgar e índice también cumple la regla de palma.
    # El índice tiene que estar doblado; en una palma abierta el pulgar puede
    # quedar cerca del índice sin que haya OK.
    if (
        not indice
        and mayor
        and anular
        and menique
        and _distancia(puntos[PULGAR_PUNTA], puntos[INDICE_PUNTA]) < 0.5 * escala
    ):
        return "ok"
    if sum((pulgar, indice, mayor, anular, menique)) >= 4:
        return "palma"
    if pulgar and not (indice or mayor or anular or menique):
        # Arriba quiere decir que la punta queda por encima de la articulación
        # de la que cuelga (la y crece hacia abajo).
        return "pulgar arriba" if puntos[PULGAR_PUNTA][1] < puntos[PULGAR_ARTICULACION][1] else "desconocido"
    if indice and mayor and not (anular or menique):
        return "paz"
    if not (pulgar or indice or mayor or anular or menique) and _bien_doblado(puntos):
        return "puno"
    return "desconocido"


def _bien_doblado(puntos):
    """Un puño cerrado de verdad, no uno a medio cerrar."""
    muneca = puntos[MUNECA]
    return all(
        _distancia(puntos[punta], muneca) < MARGEN_PUNO * _distancia(puntos[articulacion], muneca)
        for punta, articulacion in DEDOS
    )


def apertura_pinza(puntos):
    """Apertura de la pinza pulgar-índice, medida en unidades de la propia mano."""
    escala = _distancia(puntos[MUNECA], puntos[MAYOR_NUDILLO]) or 1e-6
    return _distancia(puntos[PULGAR_PUNTA], puntos[INDICE_PUNTA]) / escala


def factor_zoom(pinza):
    """Cuánto agrandar la ventana según la apertura de la pinza de la otra mano."""
    proporcion = (pinza - PINZA_CERRADA) / (PINZA_ABIERTA - PINZA_CERRADA)
    return ZOOM_MINIMO + min(max(proporcion, 0.0), 1.0) * (ZOOM_MAXIMO - ZOOM_MINIMO)


def centro_palma(puntos):
    """Centro estable de la mano: promedio de la muñeca y los cuatro nudillos."""
    return (
        sum(puntos[i][0] for i in NUDILLOS) / len(NUDILLOS),
        sum(puntos[i][1] for i in NUDILLOS) / len(NUDILLOS),
    )


def posicion_ventana(ancla_mano, ancla_ventana, mano, pantalla, ventana, ganancia=1.0):
    """Adónde iría la ventana si la mano está en `mano`, sin salirse de la pantalla.

    La mano va en anchos de cámara — (x/ancho, y/ancho), no (x/ancho, y/alto) —
    así los dos ejes se miden en la misma unidad: una diagonal de la mano sigue
    siendo una diagonal en pantalla aunque la pantalla no sea 4:3.
    """
    escala = pantalla[0] * ganancia
    x = ancla_ventana[0] + (mano[0] - ancla_mano[0]) * escala
    y = ancla_ventana[1] + (mano[1] - ancla_mano[1]) * escala
    return (
        min(max(0.0, x), pantalla[0] - ventana[0]),
        min(max(0.0, y), pantalla[1] - ventana[1]),
    )


class Agarre:
    """Ciclo de vida del arrastre de la ventana que está en primer plano.

    El puño agarra la ventana, la achica y la mueve con la mano; abrir la mano
    la restaura. El arrastre es relativo al punto donde se cerró el puño, así
    la ventana no salta. El movimiento se anima por cuadros (frena solo) y una
    zona muerta ignora el temblor de la mano. Un parpadeo del detector no la
    suelta.
    """

    MARGEN_PERDIDAS = 5
    CUADROS_PUNO = 4   # cuadros seguidos de puño cerrado antes de agarrar

    def __init__(self, pantalla, tamanio_chico, ventana_en_primer_plano,
                 sensibilidad=SENSIBILIDAD, animacion=ANIMACION, zona_muerta=ZONA_MUERTA):
        self.pantalla = pantalla
        self.tamanio_chico = tamanio_chico
        self.sensibilidad = sensibilidad
        self.animacion = animacion
        self.zona_muerta = zona_muerta
        self._ventana_en_primer_plano = ventana_en_primer_plano
        self._ventana = None   # la ventana agarrada, si hay
        self._ancla = None     # (mano, esquina) del momento en que se cerró el puño
        self._posicion = None  # dónde está la ventana ahora, animada, en px
        self._tamanio = None   # cuánto mide ahora la ventana, animado
        self._perdidas = 0
        self._puno_seguidos = 0

    @property
    def agarrando(self):
        """True mientras el puño mantiene agarrada una ventana."""
        return self._ventana is not None

    def actualizar(self, gesto, mano, pinza=None):
        """Un cuadro del detector.

        gesto: etiqueta del gesto de la mano que arrastra o None; mano: (x, y) en
        anchos de cámara; pinza: apertura de la pinza de la otra mano o None.
        """
        if gesto == "puno" and mano is not None:
            self._perdidas = 0
            self._puno_seguidos += 1
            if self._ventana is None:
                # sólo agarra con el puño ya cerrado y sostenido unos cuadros,
                # no mientras la mano se va cerrando
                if self._puno_seguidos >= self.CUADROS_PUNO:
                    self._agarrar(mano)
            else:
                self._mover(mano, pinza)
            return
        self._puno_seguidos = 0
        if self._ventana is not None:
            # Cualquier cuadro sin puño cuenta igual: un gesto que parpadea a
            # desconocido, una mano que se abre o una que sale del cuadro.
            # Recién suelta si el puño falta varios cuadros seguidos.
            self._perdidas += 1
            if self._perdidas > self.MARGEN_PERDIDAS:
                self.soltar()

    def _agarrar(self, mano):
        ventana = self._ventana_en_primer_plano()
        if ventana is None:
            return
        ventana.achicar(*self.tamanio_chico)
        x, y = ventana.rect[:2]
        # que nazca ya dentro de la pantalla: el ancla es esa esquina
        x = min(max(0, x), self.pantalla[0] - self.tamanio_chico[0])
        y = min(max(0, y), self.pantalla[1] - self.tamanio_chico[1])
        if (x, y) != ventana.rect[:2]:
            ventana.ubicar(x, y, *self.tamanio_chico)
        self._ventana = ventana
        self._ancla = (mano, (float(x), float(y)))
        self._posicion = (float(x), float(y))
        self._tamanio = (float(self.tamanio_chico[0]), float(self.tamanio_chico[1]))

    def _mover(self, mano, pinza):
        objetivo_tamanio = self._tamanio_objetivo(pinza)
        dw = objetivo_tamanio[0] - self._tamanio[0]
        dh = objetivo_tamanio[1] - self._tamanio[1]
        animar_tamanio = max(abs(dw), abs(dh)) >= 1.0
        if animar_tamanio:
            self._tamanio = (
                self._tamanio[0] + dw * self.animacion,
                self._tamanio[1] + dh * self.animacion,
            )
        mano_inicial, ventana_inicial = self._ancla
        objetivo = posicion_ventana(
            mano_inicial, ventana_inicial, mano, self.pantalla, self._tamanio,
            self.sensibilidad,
        )
        dx = objetivo[0] - self._posicion[0]
        dy = objetivo[1] - self._posicion[1]
        animar_posicion = max(abs(dx), abs(dy)) >= self.zona_muerta
        if animar_posicion:
            # animación: cada cuadro hace una fracción del camino que falta, así
            # arranca rápido y frena solo al llegar
            self._posicion = (
                self._posicion[0] + dx * self.animacion,
                self._posicion[1] + dy * self.animacion,
            )
        if animar_tamanio or animar_posicion:
            self._ventana.ubicar(
                self._posicion[0], self._posicion[1], self._tamanio[0], self._tamanio[1]
            )

    def _tamanio_objetivo(self, pinza):
        """Tamaño al que va la ventana: sin la pinza de la otra mano, el que tiene."""
        if pinza is None:
            return self._tamanio
        factor = factor_zoom(pinza)
        return (
            min(self.tamanio_chico[0] * factor, self.pantalla[0]),
            min(self.tamanio_chico[1] * factor, self.pantalla[1]),
        )

    def soltar(self):
        """Restaura la ventana agarrada, si hay alguna."""
        if self._ventana is not None:
            self._ventana.restaurar()
        self._ventana = None
        self._ancla = None
        self._posicion = None
        self._tamanio = None
        self._perdidas = 0


def _usuario():
    """user32 con los tipos declarados: si no, ctypes trunca los manejadores."""
    import ctypes
    from ctypes import wintypes

    u = ctypes.windll.user32
    u.GetForegroundWindow.restype = wintypes.HWND
    u.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    u.SetWindowPos.argtypes = [
        wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
        ctypes.c_int, ctypes.c_int, ctypes.c_uint,
    ]
    u.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    u.IsZoomed.argtypes = [wintypes.HWND]
    u.GetClassNameW.argtypes = [wintypes.HWND, ctypes.c_wchar_p, ctypes.c_int]
    u.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(ctypes.c_ulong)]
    return u


def _consola():
    """La ventana de la consola que corre el programa, si la hay."""
    try:
        import ctypes
        kernel = ctypes.windll.kernel32
        kernel.GetConsoleWindow.restype = ctypes.c_void_p
        return kernel.GetConsoleWindow()
    except AttributeError:  # fuera de Windows
        return None


class Ventana:
    """Una ventana cualquiera del escritorio, a través de Win32."""

    _NO_ZORDER = 0x0004 | 0x0010  # NOZORDER | NOACTIVATE: no se le roba el foco

    def __init__(self, manejador):
        self.manejador = manejador
        self.rect = self._rect()
        self.rect_inicial = self.rect   # la geometría a la que se vuelve al soltar
        self.maximizada = bool(_usuario().IsZoomed(manejador))

    def _rect(self):
        import ctypes
        from ctypes import wintypes

        rect = wintypes.RECT()
        _usuario().GetWindowRect(self.manejador, ctypes.byref(rect))
        return (rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top)

    def _colocar(self, x, y, ancho=0, alto=0, extra=0):
        _usuario().SetWindowPos(self.manejador, 0, round(x), round(y), int(ancho), int(alto),
                                self._NO_ZORDER | extra)

    def achicar(self, ancho, alto):
        if self.maximizada:  # una ventana maximizada no obedece a SetWindowPos
            _usuario().ShowWindow(self.manejador, SW_RESTORE)
            self.rect = self._rect()
        else:
            self.rect = self.rect_inicial
        self.ubicar(self.rect[0], self.rect[1], ancho, alto)

    def ubicar(self, x, y, ancho, alto):
        """Posición y tamaño en una sola llamada."""
        self._colocar(x, y, ancho, alto)
        self.rect = self._rect()

    def restaurar(self):
        if self.maximizada:
            _usuario().ShowWindow(self.manejador, SW_MAXIMIZE)
        else:
            self._colocar(self.rect_inicial[0], self.rect_inicial[1], *self.rect_inicial[2:])
        self.rect = self._rect()


def ventana_en_primer_plano():
    """La ventana con el foco ahora, o None si no hay una agarrable."""
    try:
        import ctypes

        u = _usuario()
        manejador = u.GetForegroundWindow()
        if not manejador or manejador == _consola():
            return None
        clase = ctypes.create_unicode_buffer(128)
        u.GetClassNameW(manejador, clase, 128)
    except AttributeError:  # fuera de Windows
        return None
    if clase.value in CLASES_PROTEGIDAS:
        return None
    return Ventana(manejador)


def _tamanio_pantalla():
    """Ancho y alto de la pantalla, para no mandar la ventana afuera."""
    try:
        u = _usuario()
        return u.GetSystemMetrics(0), u.GetSystemMetrics(1)
    except AttributeError:  # fuera de Windows
        return 1920, 1080


def _ruta_modelo():
    """El único recurso externo: el modelo preentrenado, bajado una sola vez."""
    ruta = Path(__file__).with_name("hand_landmarker.task")
    if not ruta.exists():
        print(f"Bajando el modelo de manos una sola vez -> {ruta.name}")
        urllib.request.urlretrieve(URL_MODELO, ruta)
    return str(ruta)


def main():
    import cv2
    import mediapipe as mp
    from mediapipe.tasks import python as mp_python
    from mediapipe.tasks.python import vision

    detector = vision.HandLandmarker.create_from_options(
        vision.HandLandmarkerOptions(
            base_options=mp_python.BaseOptions(model_asset_path=_ruta_modelo()),
            running_mode=vision.RunningMode.VIDEO,
            num_hands=2,
        )
    )

    camara = cv2.VideoCapture(0)
    if not camara.isOpened():
        sys.exit("No se encontró ninguna cámara.")

    print("La ventana que se quiere agarrar tiene que estar en primer plano.")
    print("Al cerrar el puño se achica y se mueve; al abrir la mano se restaura.")
    print("Con el puño cerrado, la otra mano en pinza la agranda o achica. Ctrl+C para salir.")
    agarre = Agarre(_tamanio_pantalla(), TAMANIO_CHICO, ventana_en_primer_plano)
    gesto_anterior = None
    try:
        while True:
            leido, cuadro = camara.read()
            if not leido:
                continue
            cuadro = cv2.flip(cuadro, 1)  # espejado, para que la mano sea un espejo
            alto, ancho = cuadro.shape[:2]
            imagen = mp.Image(
                image_format=mp.ImageFormat.SRGB,
                data=cv2.cvtColor(cuadro, cv2.COLOR_BGR2RGB),
            )
            resultado = detector.detect_for_video(
                imagen, int(cv2.getTickCount() / cv2.getTickFrequency() * 1000)
            )

            # A píxeles: en coordenadas normalizadas la x viene dividida por
            # el ancho y la y por el alto, así que en un cuadro 4:3 las
            # distancias horizontales quedan encogidas un 25%.
            manos_vistas = [
                [(p.x * ancho, p.y * alto) for p in mano]
                for mano in resultado.hand_landmarks
            ]

            if manos_vistas:
                gestos = [clasificar(puntos) for puntos in manos_vistas]
                # la mano que arrastra es la del puño; si ninguna lo es, la primera
                i_puno = next((i for i, g in enumerate(gestos) if g == "puno"), 0)
                gesto = gestos[i_puno]
                x_palma, y_palma = centro_palma(manos_vistas[i_puno])
                # en anchos de cámara: los dos ejes en la misma unidad
                mano_normalizada = (x_palma / ancho, y_palma / ancho)
                # la otra mano hace de pinza para el zoom
                otras = [
                    apertura_pinza(puntos)
                    for i, puntos in enumerate(manos_vistas)
                    if i != i_puno
                ]
                pinza = otras[0] if gesto == "puno" and otras else None
            else:
                gesto = None
                mano_normalizada = None
                pinza = None

            agarre.actualizar(gesto, mano_normalizada, pinza)

            estado = (gesto, agarre.agarrando)
            if estado != gesto_anterior:
                print(f"gesto: {gesto or '-'} | ventana: {'agarrada' if agarre.agarrando else 'suelta'}")
                gesto_anterior = estado
    except KeyboardInterrupt:
        pass
    finally:
        agarre.soltar()
        camara.release()
        detector.close()


if __name__ == "__main__":
    main()
