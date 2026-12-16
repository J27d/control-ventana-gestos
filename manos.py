"""Reconocimiento de gestos con la mano:

      mediapipe  ->  21 puntos preentrenados  ->  ~5 reglas geometricas  ->  etiqueta
      (el 20%)                                   (el 20%)                 (el 80%)

Corre en la consola, sin ventana de cámara, y actúa sobre la ventana que esté
en primer plano: cerrar el puño la agarra, abrir la mano la restaura y deslizar
la palma la pasa a otro monitor. El gesto de paz con ambas manos pausa o
reanuda el control.
Se cierra con Ctrl+C.

Nada se entrena aquí: no hay dataset propio, ni modelo propio, ni GPU.
"""

import math
import os
import sys
import time
import urllib.request
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from statistics import median
from typing import Optional

from puntero_escritorio import EntradaWindows, PunteroEscritorio
from selector_ventanas import OpcionVentana, SelectorVentanas

# Índices de los puntos que devuelve el modelo de mediapipe: 0 muñeca,
# pulgar (1-4), índice (5-8), mayor (9-12), anular (13-16), meñique (17-20).
MUNECA, PULGAR_ARTICULACION, PULGAR_PUNTA, MAYOR_NUDILLO, MENIQUE_NUDILLO = 0, 3, 4, 9, 17
INDICE_NUDILLO, INDICE_PUNTA, MAYOR_PUNTA = 5, 8, 12

# (punta, articulación media) de los cuatro dedos largos.
DEDOS = ((8, 6), (12, 10), (16, 14), (20, 18))
NUDILLOS = (MUNECA, 5, 9, 13, 17)

URL_MODELO = (
    "https://storage.googleapis.com/mediapipe-models/hand_landmarker/"
    "hand_landmarker/float16/1/hand_landmarker.task"
)

# Tamaño al que se achica la ventana agarrada, y tamaño de la ventana chica.
TAMANIO_CHICO = (320, 240)

# Tacto del arrastre: más de 1 recorre más pantalla con el mismo movimiento de
# mano; la animación es la fracción del camino que falta que se hace por cuadro.
# La zona muerta se mide como fracción del ancho de la cámara.
SENSIBILIDAD = 1.0
ANIMACION = 0.35
ZONA_MUERTA = 0.0035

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
CLASES_PROTEGIDAS = {
    "Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd", "Windows.UI.Core.CoreWindow",
}

# ShowWindow
SW_MAXIMIZE = 3
SW_RESTORE = 9


def _distancia(a, b):
    return math.dist(a, b)


def _dedo_recto(puntos, base):
    nudillo, media, distal, punta = puntos[base:base + 4]
    eje = tuple(b - a for a, b in zip(nudillo, media))
    tramo = tuple(b - a for a, b in zip(media, punta))
    norma = math.hypot(*eje) * math.hypot(*tramo)
    cadena = _distancia(nudillo, media) + _distancia(media, distal) + _distancia(distal, punta)
    return (norma > 0 and sum(a * b for a, b in zip(eje, tramo)) >= 0.45 * norma
            and _distancia(nudillo, punta) >= 0.80 * cadena)


def dedos_extendidos(puntos):
    """Evalúa la flexión de cada dedo en los puntos 2D o 3D recibidos."""
    dedos = tuple(_dedo_recto(puntos, punta - 3) for punta, _ in DEDOS)
    # El pulgar también puede abrirse de lado, con una flexión en su base.
    pulgar = _distancia(
        puntos[PULGAR_PUNTA], puntos[MENIQUE_NUDILLO]
    ) > _distancia(
        puntos[PULGAR_ARTICULACION], puntos[MENIQUE_NUDILLO]
    )
    return (pulgar, *dedos)


def dedos_juntos_horizontales(puntos, articulaciones):
    """Dos dedos cercanos que apuntan hacia el mismo lado de la imagen."""
    escala = _distancia(articulaciones[MUNECA], articulaciones[MAYOR_NUDILLO])
    nudillos = _distancia(articulaciones[INDICE_NUDILLO], articulaciones[MAYOR_NUDILLO])
    separacion = _distancia(articulaciones[INDICE_PUNTA], articulaciones[MAYOR_PUNTA])
    if escala <= 0 or separacion > max(1.45 * nudillos, 0.35 * escala):
        return False

    palma_visible = max(_distancia(puntos[MUNECA], puntos[MAYOR_NUDILLO]),
                        _distancia(puntos[INDICE_NUDILLO], puntos[MENIQUE_NUDILLO]))
    xi, yi = (b - a for a, b in zip(puntos[INDICE_NUDILLO], puntos[INDICE_PUNTA]))
    xm, ym = (b - a for a, b in zip(puntos[MAYOR_NUDILLO], puntos[MAYOR_PUNTA]))
    return (xi * xm > 0 and abs(xi) >= max(1.15 * abs(yi), 0.22 * palma_visible)
            and abs(xm) >= max(1.15 * abs(ym), 0.22 * palma_visible))


def clasificar(puntos, articulaciones=None):
    """Clasifica la postura de una mano a partir de sus puntos."""
    mano = articulaciones if articulaciones is not None else puntos
    pulgar, indice, mayor, anular, menique = dedos_extendidos(mano)
    escala = _distancia(mano[MUNECA], mano[MAYOR_NUDILLO]) or 1e-6
    separacion_pinza = _distancia(mano[PULGAR_PUNTA], mano[INDICE_PUNTA]) / escala

    # El OK primero: su círculo de pulgar e índice también cumple la regla de palma.
    # El índice tiene que estar doblado; en una palma abierta el pulgar puede
    # quedar cerca del índice sin que haya OK.
    if (
        not indice
        and mayor
        and anular
        and menique
        and separacion_pinza < 0.5
    ):
        return "ok"
    if indice and mayor and anular and menique:
        return "palma"
    if pulgar and not (indice or mayor or anular or menique):
        # Arriba quiere decir que la punta queda por encima de la articulación
        # de la que cuelga (la y crece hacia abajo).
        return "pulgar arriba" if puntos[PULGAR_PUNTA][1] < puntos[PULGAR_ARTICULACION][1] else "desconocido"
    if indice and mayor and not (anular or menique):
        return "paz"
    if indice and not (mayor or anular or menique):
        return "señalar"
    if not (pulgar or indice or mayor or anular or menique) and _bien_doblado(mano):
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


def _limitar_posicion(posicion, tamanio, area):
    x, y = posicion
    ancho, alto = tamanio
    izquierda, arriba, derecha, abajo = area
    return (
        min(max(x, izquierda), max(izquierda, derecha - ancho)),
        min(max(y, arriba), max(arriba, abajo - alto)),
    )


def posicion_ventana(ancla_mano, ancla_ventana, mano, pantalla, ventana, ganancia=1.0,
                     origen=(0, 0)):
    """Adónde iría la ventana con la mano en `mano`, dentro del área útil.

    La mano va en anchos de cámara — (x/ancho, y/ancho), no (x/ancho, y/alto) —
    así los dos ejes se miden en la misma unidad: una diagonal de la mano sigue
    siendo una diagonal en pantalla aunque la pantalla no sea 4:3.
    """
    escala = pantalla[0] * ganancia
    x = ancla_ventana[0] + (mano[0] - ancla_mano[0]) * escala
    y = ancla_ventana[1] + (mano[1] - ancla_mano[1]) * escala
    izquierda, arriba = origen
    return _limitar_posicion((x, y), ventana,
                             (izquierda, arriba, izquierda + pantalla[0], arriba + pantalla[1]))


class Agarre:
    """Ciclo de vida del arrastre de la ventana que está en primer plano.

    El puño agarra la ventana, la achica y la mueve con la mano; abrir la mano
    la restaura. El arrastre es relativo al punto donde se cerró el puño y
    queda dentro del área útil del monitor donde se agarró la ventana.
    `pantalla` puede ser una función que devuelve esa área para una ventana,
    o un par ancho/alto para una pantalla con origen en (0, 0).
    """

    MARGEN_PERDIDAS = 5
    CUADROS_PUNO = 4   # cuadros seguidos de puño cerrado antes de agarrar

    def __init__(self, pantalla, tamanio_chico, ventana_en_primer_plano,
                 sensibilidad=SENSIBILIDAD, animacion=ANIMACION, zona_muerta=ZONA_MUERTA):
        self._area_de_ventana = pantalla if callable(pantalla) else lambda _: (0, 0, *pantalla)
        self.tamanio_chico = tamanio_chico
        self.sensibilidad = sensibilidad
        self.animacion = animacion
        self.zona_muerta = zona_muerta
        self._ventana_en_primer_plano = ventana_en_primer_plano
        self._ventana = None   # la ventana agarrada, si hay
        self._area = None
        self._pantalla = None
        self._ancla = None     # (mano, esquina) del momento en que se cerró el puño
        self._muestras_mano = deque(maxlen=3)
        self._mano_filtrada = None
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
        area = self._area_de_ventana(ventana)
        if area is None:
            return
        izquierda, arriba, derecha, abajo = area
        self._area = area
        self._pantalla = (derecha - izquierda, abajo - arriba)
        ancho = min(self.tamanio_chico[0], self._pantalla[0])
        alto = min(self.tamanio_chico[1], self._pantalla[1])
        ventana.achicar(ancho, alto, area)
        x, y = ventana.rect[:2]
        self._ventana = ventana
        self._ancla = (mano, (float(x), float(y)))
        self._muestras_mano.extend((mano, mano, mano))
        self._mano_filtrada = mano
        self._posicion = (float(x), float(y))
        self._tamanio = (float(ancho), float(alto))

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
        # La mediana descarta saltos de un solo cuadro. La zona muerta compara
        # la mano filtrada con su último objetivo, independientemente del monitor.
        self._muestras_mano.append(mano)
        centro = tuple(median(eje) for eje in zip(*self._muestras_mano))
        if max(abs(a - b) for a, b in zip(centro, self._mano_filtrada)) >= self.zona_muerta:
            self._mano_filtrada = centro

        mano_inicial, ventana_inicial = self._ancla
        objetivo = posicion_ventana(
            mano_inicial, ventana_inicial, self._mano_filtrada, self._pantalla, self._tamanio,
            self.sensibilidad, origen=self._area[:2],
        )
        dx = objetivo[0] - self._posicion[0]
        dy = objetivo[1] - self._posicion[1]
        posicion = objetivo
        if max(abs(dx), abs(dy)) > 1.0:
            posicion = (
                self._posicion[0] + dx * self.animacion,
                self._posicion[1] + dy * self.animacion,
            )
        posicion = _limitar_posicion(posicion, self._tamanio, self._area)
        if animar_tamanio or posicion != self._posicion:
            self._posicion = posicion
            self._ventana.ubicar(*posicion, *self._tamanio, area=self._area)

    def _tamanio_objetivo(self, pinza):
        """Tamaño al que va la ventana: sin la pinza de la otra mano, el que tiene."""
        if pinza is None:
            return self._tamanio
        factor = factor_zoom(pinza)
        return (
            min(self.tamanio_chico[0] * factor, self._pantalla[0]),
            min(self.tamanio_chico[1] * factor, self._pantalla[1]),
        )

    def soltar(self):
        """Restaura la ventana agarrada, si hay alguna."""
        if self._ventana is not None:
            self._ventana.restaurar()
        self._ventana = None
        self._area = None
        self._pantalla = None
        self._ancla = None
        self._muestras_mano.clear()
        self._mano_filtrada = None
        self._posicion = None
        self._tamanio = None
        self._perdidas = 0
        self._puno_seguidos = 0


@dataclass(frozen=True)
class ManoDetectada:
    gesto: str
    centro: tuple[float, float]
    apertura: float
    punta_indice: Optional[tuple[float, float]] = None
    dedos_horizontales: bool = False


class Deslizamiento:
    """Reconoce un movimiento cardinal después de mostrar la palma quieta."""

    TIEMPO_ESTABLE = 0.12
    TIEMPO_MAXIMO = 0.55
    TIEMPO_REARME = 0.18
    RADIO_ESTABLE = 0.025  # fracciones del ancho de la cámara
    DISTANCIA = 0.13
    DOMINANCIA = 1.35

    def __init__(self):
        self._ancla = None
        self._desde = None
        self._inicio_movimiento = None
        self._ultima_palma = None
        self._consumido = False

    def actualizar(self, centro, ahora):
        if centro is None:
            self._ancla = None
            self._inicio_movimiento = None
            if self._ultima_palma is not None and ahora - self._ultima_palma >= self.TIEMPO_REARME:
                self._consumido = False
            return None

        self._ultima_palma = ahora
        if self._consumido:
            return None
        if self._ancla is None:
            self._ancla, self._desde = centro, ahora
            return None

        dx, dy = centro[0] - self._ancla[0], centro[1] - self._ancla[1]
        if self._inicio_movimiento is None:
            if max(abs(dx), abs(dy)) <= self.RADIO_ESTABLE:
                return None
            if ahora - self._desde < self.TIEMPO_ESTABLE:
                self._ancla, self._desde = centro, ahora
                return None
            self._inicio_movimiento = ahora
        elif ahora - self._inicio_movimiento > self.TIEMPO_MAXIMO:
            self._ancla, self._desde = centro, ahora
            self._inicio_movimiento = None
            return None

        direccion = None
        if abs(dx) >= self.DISTANCIA and abs(dx) >= self.DOMINANCIA * abs(dy):
            direccion = "derecha" if dx > 0 else "izquierda"
        elif abs(dy) >= self.DISTANCIA and abs(dy) >= self.DOMINANCIA * abs(dx):
            direccion = "abajo" if dy > 0 else "arriba"
        if direccion is not None:
            self._consumido = True
        return direccion


class GestoSostenido:
    """Dispara una vez tras sostener la postura y se rearma al retirarla."""

    TIEMPO_REARME = 0.18

    def __init__(self, duracion):
        self._duracion = duracion
        self._inicio = None
        self._ultimo = None
        self._consumido = False

    def interrumpir(self):
        self._inicio = None

    def actualizar(self, presente, ahora):
        if not presente:
            self.interrumpir()
            if self._ultimo is not None and ahora - self._ultimo >= self.TIEMPO_REARME:
                self._consumido = False
            return False
        self._ultimo = ahora
        if self._inicio is None:
            self._inicio = ahora
        if not self._consumido and ahora - self._inicio >= self._duracion:
            self._consumido = True
            return True
        return False


class ControlGestos:
    """Coordina el arrastre, el traslado, el selector, el puntero y la pausa."""

    TIEMPO_PAZ = 1.0
    TIEMPO_OK = 0.5
    TIEMPO_PULGAR = 0.18
    CORTE_DE_CUADROS = 0.30

    def __init__(self, agarre, trasladar, selector=None, puntero=None):
        self.activo = True
        self._agarre = agarre
        self._trasladar = trasladar
        self._selector = selector
        self._puntero = puntero
        self._deslizamiento = Deslizamiento()
        self._paz = GestoSostenido(self.TIEMPO_PAZ)
        self._ok = GestoSostenido(self.TIEMPO_OK)
        self._pulgar = GestoSostenido(self.TIEMPO_PULGAR)
        self._ultimo_cuadro = None

    def actualizar(self, manos, ahora):
        if self._ultimo_cuadro is not None and ahora - self._ultimo_cuadro > self.CORTE_DE_CUADROS:
            self._paz.interrumpir()
            self._ok.interrumpir()
            self._pulgar.interrumpir()
            self._deslizamiento.actualizar(None, ahora)
            if self._selector is not None and self._selector.abierto:
                self._selector.apuntar(None, ahora)
            if self._puntero is not None:
                self._puntero.interrumpir()
        self._ultimo_cuadro = ahora

        manos_en_paz = sum(mano.gesto == "paz" for mano in manos)
        if self._paz.actualizar(manos_en_paz == 2, ahora):
            self.activo = not self.activo
            self._agarre.soltar()
            if self._selector is not None:
                self._selector.cerrar()
            if self._puntero is not None:
                self._puntero.cancelar()
            self._ok.actualizar(False, ahora)
            self._pulgar.actualizar(False, ahora)
            self._deslizamiento.actualizar(None, ahora)
            return "paz"

        puno = next((mano for mano in manos if mano.gesto == "puno"), None)
        principal = puno or (manos[0] if manos else None)
        gesto = principal.gesto if principal is not None else None
        if not self.activo:
            self._ok.actualizar(False, ahora)
            self._deslizamiento.actualizar(None, ahora)
            return "paz" if manos_en_paz else None
        if self._selector is not None and self._actualizar_selector(manos, ahora):
            if self._puntero is not None:
                self._puntero.cancelar()
            self._deslizamiento.actualizar(None, ahora)
            return gesto

        estaba_agarrando = self._agarre.agarrando
        if self._puntero is not None:
            if estaba_agarrando:
                self._puntero.cancelar()
            elif self._puntero.actualizar(principal, ahora, varias_manos=len(manos) > 1):
                self._agarre.actualizar(None, None)
                self._deslizamiento.actualizar(None, ahora)
                return gesto

        pinza = next((mano.apertura for mano in manos if mano is not puno), None) if puno else None
        self._agarre.actualizar(gesto, principal.centro if principal else None, pinza)

        palmas = [mano.centro for mano in manos if mano.gesto == "palma"]
        palma_libre = len(palmas) == 1 and not (puno or manos_en_paz or estaba_agarrando)
        direccion = self._deslizamiento.actualizar(palmas[0] if palma_libre else None, ahora)
        if direccion is not None:
            self._trasladar(direccion)
        return gesto

    def _actualizar_selector(self, manos, ahora):
        mano = manos[0] if len(manos) == 1 else None
        gesto = mano.gesto if mano is not None else None
        puede_alternar = self._selector.abierto or self._puntero is None or not self._puntero.capturado
        if self._ok.actualizar(gesto == "ok" and not self._agarre.agarrando and puede_alternar, ahora):
            self._selector.alternar()
            return True

        abierto = self._selector.abierto
        confirmar = self._pulgar.actualizar(abierto and gesto == "pulgar arriba", ahora)
        if abierto:
            self._selector.apuntar(mano.punta_indice if gesto == "señalar" else None, ahora)
            if confirmar:
                self._selector.confirmar()
        return abierto


@dataclass(frozen=True)
class Monitor:
    manejador: int
    rect: tuple[int, int, int, int]
    area_trabajo: tuple[int, int, int, int]
    dispositivo: str = ""


def monitor_vecino(origen, monitores, direccion, rect_ventana=None):
    """Elige el vecino que mejor sigue la dirección desde la ventana."""
    eje, signo = {"derecha": (0, 1), "izquierda": (0, -1),
                  "abajo": (1, 1), "arriba": (1, -1)}[direccion]
    otro = 1 - eje
    rect = origen.rect
    borde = rect[eje + 2] if signo > 0 else -rect[eje]
    centro = (rect[otro] + rect[otro + 2]) / 2
    if rect_ventana is not None:
        centro = rect_ventana[otro] + rect_ventana[otro + 2] / 2
        centro = min(max(centro, rect[otro]), rect[otro + 2])
    candidatos = []
    for monitor in monitores:
        destino = monitor.rect
        borde_vecino = destino[eje] if signo > 0 else -destino[eje + 2]
        distancia = borde_vecino - borde
        if distancia < 0:
            continue
        solape = min(rect[otro + 2], destino[otro + 2]) - max(rect[otro], destino[otro])
        desvio = max(destino[otro] - centro, centro - destino[otro + 2], 0)
        orden = (solape <= 0, desvio > 0, math.hypot(distancia, desvio), -solape)
        candidatos.append((orden, monitor))
    return min(candidatos, key=lambda candidato: candidato[0], default=(None, None))[1]


def rect_en_monitor(rect, origen, destino):
    """Conserva el tamaño y la posición relativa dentro del área útil que quepan."""
    x, y, ancho, alto = rect
    posiciones = []
    tamanios = []
    for eje, posicion, tamanio in ((0, x, ancho), (1, y, alto)):
        espacio_origen = origen[eje + 2] - origen[eje] - tamanio
        proporcion = (posicion - origen[eje]) / espacio_origen if espacio_origen > 0 else 0.5
        proporcion = min(max(proporcion, 0), 1)
        espacio_destino = destino[eje + 2] - destino[eje]
        tamanio = min(tamanio, espacio_destino)
        posiciones.append(round(destino[eje] + proporcion * (espacio_destino - tamanio)))
        tamanios.append(tamanio)
    return (*posiciones, *tamanios)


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
    u.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
    u.MonitorFromWindow.restype = wintypes.HMONITOR
    u.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    u.IsZoomed.argtypes = [wintypes.HWND]
    u.GetClassNameW.argtypes = [wintypes.HWND, ctypes.c_wchar_p, ctypes.c_int]
    u.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(ctypes.c_ulong)]
    return u


def _monitores():
    import ctypes
    from ctypes import wintypes

    class MonitorInfo(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("rcMonitor", wintypes.RECT),
            ("rcWork", wintypes.RECT),
            ("dwFlags", wintypes.DWORD),
            ("szDevice", wintypes.WCHAR * 32),
        ]

    tipo_callback = ctypes.WINFUNCTYPE(
        wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(wintypes.RECT),
        wintypes.LPARAM,
    )
    u = _usuario()
    u.EnumDisplayMonitors.argtypes = [
        wintypes.HDC, ctypes.POINTER(wintypes.RECT), tipo_callback, wintypes.LPARAM,
    ]
    u.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MonitorInfo)]
    monitores = []

    @tipo_callback
    def agregar(manejador, _contexto, _rect, _datos):
        info = MonitorInfo()
        info.cbSize = ctypes.sizeof(info)
        if u.GetMonitorInfoW(manejador, ctypes.byref(info)):
            rect, area = info.rcMonitor, info.rcWork
            dispositivo = info.szDevice.rsplit("\\", 1)[-1]
            monitores.append(Monitor(manejador, (rect.left, rect.top, rect.right, rect.bottom),
                                     (area.left, area.top, area.right, area.bottom), dispositivo))
        return True

    return monitores if u.EnumDisplayMonitors(None, None, agregar, 0) else []


def _activar_dpi_por_monitor():
    """Usa el mismo espacio de píxeles para los monitores y las ventanas."""
    import ctypes

    if sys.platform == "win32":
        configurar = getattr(ctypes.windll.user32, "SetThreadDpiAwarenessContext", None)
        if configurar is not None:
            configurar.argtypes = [ctypes.c_void_p]
            configurar.restype = ctypes.c_void_p
            configurar(ctypes.c_void_p(-4))  # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2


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
    _NO_SIZE = 0x0001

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
        return _usuario().SetWindowPos(self.manejador, 0, round(x), round(y), int(ancho),
                                       int(alto), self._NO_ZORDER | extra)

    def achicar(self, ancho, alto, area=None):
        if self.maximizada:  # una ventana maximizada no obedece a SetWindowPos
            _usuario().ShowWindow(self.manejador, SW_RESTORE)
            self.rect = self._rect()
        else:
            self.rect = self.rect_inicial
        self.ubicar(self.rect[0], self.rect[1], ancho, alto, area=area)

    def ubicar(self, x, y, ancho, alto, area=None):
        """Posición y tamaño en una sola llamada."""
        if area is not None:
            x, y = _limitar_posicion((x, y), (ancho, alto), area)
        self._colocar(x, y, ancho, alto)
        self.rect = self._rect()
        if area is not None:
            # Algunas aplicaciones imponen un tamaño mínimo mayor al solicitado.
            posicion = _limitar_posicion(self.rect[:2], self.rect[2:], area)
            if posicion != self.rect[:2]:
                self._colocar(*posicion, extra=self._NO_SIZE)
                self.rect = self._rect()

    def restaurar(self):
        if self.maximizada:
            _usuario().ShowWindow(self.manejador, SW_MAXIMIZE)
        else:
            self._colocar(self.rect_inicial[0], self.rect_inicial[1], *self.rect_inicial[2:])
        self.rect = self._rect()

    def trasladar(self, origen, destino):
        """Mueve el rectángulo normal y recupera el estado maximizado en destino."""
        if self.maximizada:
            _usuario().ShowWindow(self.manejador, SW_RESTORE)
        try:
            rect = rect_en_monitor(self._rect(), origen.area_trabajo, destino.area_trabajo)
            return bool(self._colocar(*rect))
        finally:
            if self.maximizada:
                _usuario().ShowWindow(self.manejador, SW_MAXIMIZE)
            self.rect = self._rect()


def _clase_de_ventana(usuario, manejador):
    import ctypes

    clase = ctypes.create_unicode_buffer(128)
    usuario.GetClassNameW(manejador, clase, len(clase))
    return clase.value


def ventana_en_primer_plano():
    """La ventana con el foco ahora, o None si no hay una agarrable."""
    try:
        u = _usuario()
        manejador = u.GetForegroundWindow()
        if not manejador or manejador == _consola():
            return None
        clase = _clase_de_ventana(u, manejador)
    except AttributeError:  # fuera de Windows
        return None
    if clase in CLASES_PROTEGIDAS:
        return None
    return Ventana(manejador)


def _proceso_de_ventana(usuario, manejador):
    import ctypes

    proceso = ctypes.c_ulong()
    usuario.GetWindowThreadProcessId(manejador, ctypes.byref(proceso))
    return proceso.value


def _listar_ventanas():
    import ctypes
    from ctypes import wintypes

    tipo_callback = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    u = _usuario()
    u.EnumWindows.argtypes = [tipo_callback, wintypes.LPARAM]
    u.IsWindowVisible.argtypes = [wintypes.HWND]
    u.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    estilo_de_ventana = getattr(u, "GetWindowLongPtrW", u.GetWindowLongW)
    estilo_de_ventana.argtypes = [wintypes.HWND, ctypes.c_int]
    estilo_de_ventana.restype = ctypes.c_ssize_t
    atributo_dwm = ctypes.windll.dwmapi.DwmGetWindowAttribute
    atributo_dwm.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
    monitores = {m.manejador: m.dispositivo for m in _monitores()}
    consola, propio = _consola(), os.getpid()
    titulo = ctypes.create_unicode_buffer(512)
    opciones = []

    @tipo_callback
    def agregar(manejador, _datos):
        if manejador == consola or not u.IsWindowVisible(manejador):
            return True
        proceso = _proceso_de_ventana(u, manejador)
        if not proceso or proceso == propio or _clase_de_ventana(u, manejador) in CLASES_PROTEGIDAS:
            return True
        estilo = estilo_de_ventana(manejador, -20)  # GWL_EXSTYLE
        if estilo & (0x80 | 0x08000000) and not estilo & 0x40000:  # TOOLWINDOW/NOACTIVATE, APPWINDOW
            return True
        ocultada = wintypes.DWORD()
        atributo_dwm(manejador, 14, ctypes.byref(ocultada), ctypes.sizeof(ocultada))  # DWMWA_CLOAKED
        if ocultada.value or not u.GetWindowTextW(manejador, titulo, len(titulo)):
            return True
        texto = " ".join(titulo.value.split())
        if texto:
            monitor = u.MonitorFromWindow(manejador, 2)  # MONITOR_DEFAULTTONEAREST
            opciones.append(OpcionVentana(manejador, proceso, texto, monitores.get(monitor) or "Pantalla"))
        return True

    return opciones if u.EnumWindows(agregar, 0) else []


def _activar_ventana(opcion):
    """Solicita el foco. El selector comprueba después si se concedió."""
    import ctypes
    from ctypes import wintypes

    u = _usuario()
    u.IsWindowVisible.argtypes = [wintypes.HWND]
    u.IsIconic.argtypes = [wintypes.HWND]
    u.ShowWindowAsync.argtypes = [wintypes.HWND, ctypes.c_int]
    u.SetForegroundWindow.argtypes = [wintypes.HWND]
    manejador = opcion.manejador
    if not u.IsWindowVisible(manejador) or _proceso_de_ventana(u, manejador) != opcion.proceso:
        return False
    if u.IsIconic(manejador):
        u.ShowWindowAsync(manejador, SW_RESTORE)
    u.SetForegroundWindow(manejador)
    return True


def _posicionar_selector(manejador_tk, anterior):
    import ctypes
    from ctypes import wintypes

    u = _usuario()
    u.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    u.GetAncestor.restype = wintypes.HWND
    u.SetForegroundWindow.argtypes = [wintypes.HWND]
    marco = u.GetAncestor(manejador_tk, 2) or manejador_tk  # GA_ROOT
    origen = u.MonitorFromWindow(anterior or marco, 2)
    monitor = next((m for m in _monitores() if m.manejador == origen), None)
    rect = wintypes.RECT()
    if monitor is not None and u.GetWindowRect(marco, ctypes.byref(rect)):
        izq, arriba, der, abajo = monitor.area_trabajo
        x = max(izq, (izq + der - (rect.right - rect.left)) // 2)
        y = max(arriba, (arriba + abajo - (rect.bottom - rect.top)) // 2)
        u.SetWindowPos(marco, None, x, y, 0, 0, 0x0015)  # NOSIZE | NOZORDER | NOACTIVATE
    u.SetForegroundWindow(marco)
    return marco


def _monitor_de_ventana(ventana, monitores):
    manejador = _usuario().MonitorFromWindow(ventana.manejador, 2)  # MONITOR_DEFAULTTONEAREST
    return next((monitor for monitor in monitores if monitor.manejador == manejador), None)


def _area_trabajo_de_ventana(ventana):
    monitor = _monitor_de_ventana(ventana, _monitores())
    return monitor.area_trabajo if monitor is not None else None


def trasladar_ventana_en_primer_plano(direccion):
    ventana = ventana_en_primer_plano()
    if ventana is None:
        return False
    monitores = _monitores()
    origen = _monitor_de_ventana(ventana, monitores)
    if origen is None:
        return False
    destino = monitor_vecino(origen, monitores, direccion, ventana.rect)
    return ventana.trasladar(origen, destino) if destino is not None else False


def _ruta_modelo():
    """El único recurso externo: el modelo preentrenado, bajado una sola vez."""
    ruta = Path(__file__).with_name("hand_landmarker.task")
    if not ruta.exists():
        print(f"Bajando el modelo de manos una sola vez -> {ruta.name}")
        urllib.request.urlretrieve(URL_MODELO, ruta)
    return str(ruta)


def main():
    _activar_dpi_por_monitor()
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
    print("Con el puño cerrado, la otra mano en pinza la agranda o achica.")
    print("Sostén la palma quieta un instante y deslízala para pasar al monitor vecino.")
    print("Mantén OK medio segundo para abrir el selector. Apunta con el índice y confirma con pulgar arriba.")
    print("Fuera del selector, apunta con el índice y confirma con el pulgar para hacer clic.")
    print("Para hacer scroll, junta el índice y el medio en horizontal y mueve la mano arriba o abajo.")
    print("Saca la mano del encuadre un instante para volver a los gestos de ventana.")
    print("Mantén el gesto de paz con ambas manos a la vez durante un segundo para pausar o reanudar.")
    print("Ctrl+C para salir.")
    agarre = Agarre(_area_trabajo_de_ventana, TAMANIO_CHICO, ventana_en_primer_plano)
    selector = SelectorVentanas(_listar_ventanas, _usuario().GetForegroundWindow,
                                 _activar_ventana, _posicionar_selector)
    entrada = EntradaWindows(_usuario(), _monitores)
    control = ControlGestos(agarre, trasladar_ventana_en_primer_plano, selector, PunteroEscritorio(entrada))
    estado_anterior = None
    try:
        while True:
            selector.procesar_eventos()
            entrada.procesar_eventos()
            leido, cuadro = camara.read()
            if not leido:
                control.actualizar((), time.monotonic())
                time.sleep(0.03)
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
            manos = []
            mundo = resultado.hand_world_landmarks
            for i, mano in enumerate(resultado.hand_landmarks):
                puntos = [(p.x * ancho, p.y * alto) for p in mano]
                articulaciones = ([(p.x, p.y, p.z) for p in mundo[i]] if i < len(mundo) and mundo[i]
                                  else [(p.x * ancho, p.y * alto, p.z * ancho) for p in mano])
                x_palma, y_palma = centro_palma(puntos)
                indice = mano[INDICE_PUNTA]
                gesto = clasificar(puntos, articulaciones)
                manos.append(ManoDetectada(
                    gesto, (x_palma / ancho, y_palma / ancho),
                    apertura_pinza(puntos), (indice.x, indice.y),
                    dedos_horizontales=gesto == "paz" and dedos_juntos_horizontales(puntos, articulaciones),
                ))
            gesto = control.actualizar(manos, time.monotonic())

            estado = (control.activo, gesto, agarre.agarrando)
            if estado != estado_anterior:
                modo = "activo" if control.activo else "pausado"
                ventana = "agarrada" if agarre.agarrando else "suelta"
                print(f"control: {modo} | gesto: {gesto or '-'} | ventana: {ventana}")
                estado_anterior = estado
    except KeyboardInterrupt:
        pass
    finally:
        agarre.soltar()
        camara.release()
        detector.close()
        selector.destruir()
        entrada.destruir()


if __name__ == "__main__":
    main()
