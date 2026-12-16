"""Máquina de estados y entrada de Windows para el puntero de escritorio."""

import ctypes
import math
from ctypes import wintypes
from dataclasses import dataclass


@dataclass(frozen=True)
class PuntoFijado:
    posicion: tuple[int, int]
    destino: int
    foco: int


def _vecino_en_borde(origen, monitores, punto):
    """Cruza solo por el tramo de borde que comparten los dos monitores."""
    izq, sup, der, inf = origen.rect
    x, y = punto
    bordes = ((x - izq, 0, False, izq, y), (der - 1 - x, 0, True, der, y),
              (y - sup, 1, False, sup, x), (inf - 1 - y, 1, True, inf, x))
    for distancia, eje, despues, borde, paralelo in sorted(bordes):
        if distancia > 7:
            break
        otro = 1 - eje
        for monitor in monitores:
            rect = monitor.rect
            separacion = rect[eje] - borde if despues else borde - rect[eje + 2]
            if monitor != origen and 0 <= separacion <= 2 and rect[otro] <= paralelo < rect[otro + 2]:
                return monitor, eje
    return None


class PunteroEscritorio:
    TIEMPO_INICIO = 0.50
    TIEMPO_FIJAR = 0.25
    TIEMPO_CLIC = 0.30
    TIEMPO_TRANSICION = 0.90
    TIEMPO_SOLTAR = 0.35
    TIEMPO_BORDE = 0.55
    TIEMPO_SCROLL = 0.35
    MARGEN_PERDIDA_SCROLL = 0.23
    ZONA_MUERTA_SCROLL = 0.02  # fracción del ancho de la cámara
    RECORRIDO_SCROLL_MAXIMO = 0.15
    PASOS_MAXIMOS_POR_SEGUNDO = 18
    INTERVALO_SCROLL_MAXIMO = 0.15
    MARGEN_CAMARA = 0.16

    def __init__(self, entrada):
        self._entrada = entrada
        self._monitores = []
        self._monitor = None
        self._desde_indice = None
        self._ultimo_indice = None
        self._desde_neutro = None
        self._puntero = None
        self._punto_visible = None
        self._recentrar_eje = None
        self._borde = None
        self._desde_borde = None
        self._ancla = None
        self._desde_ancla = None
        self._fijado = None
        self._desde_pulgar = None
        self._scroll_bloqueado = False
        self._reiniciar_scroll()

    @property
    def capturado(self):
        return self._monitor is not None or self._desde_scroll is not None

    def cancelar(self):
        self.interrumpir()
        self._monitor = None
        self._desde_neutro = None
        self._recentrar_eje = None

    def interrumpir(self):
        """Retira la acción preparada sin dejar pasar gestos de ventana."""
        self._desde_indice = None
        self._ultimo_indice = None
        self._desde_pulgar = None
        self._reiniciar_scroll()
        self._puntero = None
        if self._punto_visible is not None:
            self._entrada.ocultar()
            self._punto_visible = None
        self._borde = None
        self._ancla = None
        self._fijado = None

    def _reiniciar_scroll(self):
        self._desde_scroll = None
        self._centro_scroll = None
        self._ultimo_scroll = None
        self._instante_rueda = None
        self._pasos_pendientes = 0.0

    def actualizar(self, mano, ahora, *, varias_manos=False):
        """Devuelve si el puntero está usando el cuadro para sus gestos."""
        if varias_manos:
            capturado = self.capturado
            self._desde_neutro = None
            self._scroll_bloqueado = True
            self.interrumpir()
            return capturado

        gesto = mano.gesto if mano is not None else None
        gesto_scroll = gesto == "paz" and mano.dedos_horizontales
        if not gesto_scroll:
            self._scroll_bloqueado = False
        if self.capturado and gesto is None:
            if self._desde_neutro is None:
                self._desde_neutro = ahora
            if ahora - self._desde_neutro >= self.TIEMPO_SOLTAR:
                self.cancelar()
                return True
        else:
            self._desde_neutro = None

        if self._centro_scroll is not None and (not gesto_scroll or self._instante_rueda is None):
            if ahora - self._ultimo_scroll > self.MARGEN_PERDIDA_SCROLL:
                self._scroll_bloqueado = gesto_scroll
                self.interrumpir()
            elif not gesto_scroll:
                # Sin postura no se emite rueda. Si reaparece, se retoma con
                # el mismo centro, sin recuperar pasos del intervalo perdido.
                self._instante_rueda = None
                self._pasos_pendientes = 0.0
                return True

        if gesto == "señalar" and mano.punta_indice is not None:
            if self._desde_scroll is not None or self._desde_pulgar is not None:
                self._fijado = None
                self._ancla = None
            self._desde_pulgar = None
            self._reiniciar_scroll()
            self._apuntar(mano.punta_indice, ahora)
            return True

        self._desde_indice = None
        cerca_del_indice = (self._ultimo_indice is not None
                            and ahora - self._ultimo_indice <= self.TIEMPO_TRANSICION)
        if gesto_scroll:
            self._desde_pulgar = None
            if not self._scroll_bloqueado:
                preferido = self._punto_visible if cerca_del_indice and self._recentrar_eje is None else None
                self._desplazar(mano.centro[1], ahora, preferido)
            return True
        if self._desde_scroll is not None:
            self._reiniciar_scroll()
        if self._monitor is None:
            return False
        if gesto == "pulgar arriba" and self._fijado is not None and (
            self._desde_pulgar is not None or cerca_del_indice
        ):
            if self._desde_pulgar is None:
                self._desde_pulgar = ahora
            elif ahora - self._desde_pulgar >= self.TIEMPO_CLIC:
                if self._entrada.clic(self._fijado):
                    print("Clic enviado.")
                else:
                    print("Clic cancelado. Vuelve a fijar el puntero para reintentarlo.")
                self.interrumpir()
            return True
        self._desde_pulgar = None
        if not cerca_del_indice:
            self.interrumpir()
        # Si una transición parece una palma o un puño, no se traslada
        # ni se agarra ninguna ventana hasta que se suelte el puntero.
        return True

    def _apuntar(self, punta, ahora):
        self._ultimo_indice = ahora
        if self._monitor is None:
            if self._desde_indice is None:
                self._desde_indice = ahora
            if ahora - self._desde_indice < self.TIEMPO_INICIO:
                return
            self._monitores, self._monitor = self._entrada.pantallas()
            if self._monitor is None:
                return

        if self._recentrar_eje is not None:
            if not 0.28 <= punta[self._recentrar_eje] <= 0.72:
                return
            self._recentrar_eje = None
            self._puntero = None

        izq, sup, der, inf = self._monitor.rect
        margen = self.MARGEN_CAMARA
        x, y = [min(1, max(0, (eje - margen) / (1 - 2 * margen))) for eje in punta]
        objetivo = (izq + x * (der - izq - 1), sup + y * (inf - sup - 1))
        if self._puntero is None:
            self._puntero = objetivo
        else:
            self._puntero = tuple(a + 0.38 * (b - a) for a, b in zip(self._puntero, objetivo))
        punto = tuple(round(eje) for eje in self._puntero)

        borde = _vecino_en_borde(self._monitor, self._monitores, punto)
        if borde != self._borde:
            self._borde, self._desde_borde = borde, ahora
        if borde is not None and ahora - self._desde_borde >= self.TIEMPO_BORDE:
            self._monitor, self._recentrar_eje = borde
            self._borde = None
            self._ancla = None
            self._fijado = None
            izq, sup, der, inf = self._monitor.rect
            self._mostrar(((izq + der) // 2, (sup + inf) // 2), "apuntando")
            return

        radio = max(14, min(34, round(0.020 * min(der - izq, inf - sup))))
        if self._ancla is None or math.dist(self._ancla, punto) > radio:
            self._ancla, self._desde_ancla = punto, ahora
            self._fijado = None
        elif self._fijado is None and ahora - self._desde_ancla >= self.TIEMPO_FIJAR:
            self._fijado = self._entrada.fijar(punto)
        if self._fijado is not None:
            self._mostrar(self._fijado.posicion, "fijado")
        else:
            self._mostrar(punto, "apuntando")

    def _mostrar(self, punto, modo):
        self._punto_visible = punto
        self._entrada.mostrar(punto, modo)

    def _desplazar(self, altura, ahora, preferido):
        if self._desde_scroll is None:
            self._desde_scroll = ahora
        if ahora - self._desde_scroll < self.TIEMPO_SCROLL:
            return
        if self._centro_scroll is None:
            self._fijado = self._entrada.fijar_scroll(preferido)
        if self._fijado is None or not self._entrada.puede_desplazar(self._fijado):
            self._scroll_bloqueado = True
            self.interrumpir()
            return

        self._ultimo_scroll = ahora
        if self._centro_scroll is None:
            self._centro_scroll = altura
            self._mostrar(self._fijado.posicion, "scroll")
        anterior = self._instante_rueda
        self._instante_rueda = ahora
        if anterior is None:
            return

        distancia = altura - self._centro_scroll
        exceso = abs(distancia) - self.ZONA_MUERTA_SCROLL
        if exceso <= 0:
            self._pasos_pendientes = 0.0
            return
        alcance = self.RECORRIDO_SCROLL_MAXIMO - self.ZONA_MUERTA_SCROLL
        proporcion = min(1.0, exceso / alcance)
        # Y crece hacia abajo en cámara; una rueda positiva sube en Windows.
        velocidad = math.copysign(self.PASOS_MAXIMOS_POR_SEGUNDO * proporcion, distancia)
        intervalo = min(ahora - anterior, self.INTERVALO_SCROLL_MAXIMO)
        if velocidad * self._pasos_pendientes < 0:
            self._pasos_pendientes = 0.0
        self._pasos_pendientes += velocidad * intervalo
        pasos = math.trunc(self._pasos_pendientes)
        if pasos:
            self._pasos_pendientes -= pasos
            if not self._entrada.rueda(self._fijado, pasos):
                self._scroll_bloqueado = True
                self.interrumpir()


class _MouseInput(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t),
    ]


class _Input(ctypes.Structure):
    # MOUSEINPUT es el miembro de mayor tamaño de la unión INPUT de Win32.
    _fields_ = [("tipo", wintypes.DWORD), ("raton", _MouseInput)]


class EntradaWindows:
    _MOVER = 0xC001  # MOVE | ABSOLUTE | VIRTUALDESK
    _PRESIONAR = 0x0002
    _SOLTAR = 0x0004
    _RUEDA = 0x0800
    _TAMANIO = 30
    _SIN_FOCO = 0x0010

    def __init__(self, usuario, monitores):
        self._u = usuario
        self._monitores = monitores
        self._raiz = None
        self._marco = None
        self._mostrado = None

        usuario.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
        usuario.GetAncestor.restype = wintypes.HWND
        usuario.WindowFromPoint.argtypes = [wintypes.POINT]
        usuario.WindowFromPoint.restype = wintypes.HWND
        usuario.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        usuario.ScreenToClient.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
        usuario.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
        usuario.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
        usuario.GetAsyncKeyState.argtypes = [ctypes.c_int]
        usuario.GetAsyncKeyState.restype = ctypes.c_short
        usuario.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(_Input), ctypes.c_int]
        usuario.SendInput.restype = wintypes.UINT
        usuario.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        usuario.PostMessageW.restype = wintypes.BOOL

    def pantallas(self):
        monitores = self._monitores()
        manejador = self._u.MonitorFromWindow(self._u.GetForegroundWindow(), 1)  # DEFAULTTOPRIMARY
        return monitores, next((monitor for monitor in monitores if monitor.manejador == manejador), None)

    def fijar(self, punto):
        destino = self._ventana_en(punto)
        return PuntoFijado(punto, destino, self._u.GetForegroundWindow()) if destino else None

    def fijar_scroll(self, preferido=None):
        """Elige un punto visible dentro del área de contenido de la ventana activa."""
        foco = self._u.GetForegroundWindow()
        if not foco:
            return None
        if preferido is not None:
            elegido = PuntoFijado(preferido, foco, foco)
            if self.puede_desplazar(elegido):
                return elegido

        cursor = wintypes.POINT()
        if self._u.GetCursorPos(ctypes.byref(cursor)):
            elegido = PuntoFijado((cursor.x, cursor.y), foco, foco)
            if self.puede_desplazar(elegido):
                return elegido

        cliente = wintypes.RECT()
        if (not self._u.GetClientRect(foco, ctypes.byref(cliente))
                or cliente.right <= cliente.left or cliente.bottom <= cliente.top):
            return None
        centro = wintypes.POINT((cliente.left + cliente.right) // 2, (cliente.top + cliente.bottom) // 2)
        if not self._u.ClientToScreen(foco, ctypes.byref(centro)):
            return None
        elegido = PuntoFijado((centro.x, centro.y), foco, foco)
        return elegido if self.puede_desplazar(elegido) else None

    def clic(self, fijado):
        if self.fijar(fijado.posicion) != fijado or self._teclas_pulsadas():
            return False
        enviados = self._enviar(fijado.posicion, [(self._PRESIONAR, 0), (self._SOLTAR, 0)])
        if enviados == 2:  # Se envió la bajada pero no la subida del botón.
            self._enviar_eventos([_Input(0, _MouseInput(0, 0, 0, self._SOLTAR, 0, 0))])
        if enviados == 0:
            receptor = self._receptor_en_cliente(fijado)
            if receptor is not None:
                manejador, punto = receptor
                coordenadas = self._coordenadas_mensaje(punto)
                if coordenadas is not None and self._u.PostMessageW(manejador, 0x0201, 1, coordenadas):
                    return bool(self._u.PostMessageW(manejador, 0x0202, 0, coordenadas))
        return enviados == 3

    def puede_desplazar(self, fijado):
        return self._receptor_en_cliente(fijado) is not None

    def _receptor_en_cliente(self, fijado):
        """Resuelve el control visible bajo el punto, dentro del foco original."""
        if not fijado.foco or fijado.destino != fijado.foco or self._u.GetForegroundWindow() != fijado.foco:
            return None
        punto = wintypes.POINT(*fijado.posicion)
        manejador = self._u.WindowFromPoint(punto)
        if not manejador or self._u.GetAncestor(manejador, 2) != fijado.foco:
            return None
        cliente = wintypes.RECT()
        if (self._u.GetClientRect(manejador, ctypes.byref(cliente))
                and self._u.ScreenToClient(manejador, ctypes.byref(punto))
                and cliente.left <= punto.x < cliente.right and cliente.top <= punto.y < cliente.bottom):
            return manejador, (punto.x, punto.y)
        return None

    @staticmethod
    def _coordenadas_mensaje(punto):
        x, y = punto
        if -32768 <= x < 32768 and -32768 <= y < 32768:
            return ((y & 0xFFFF) << 16) | (x & 0xFFFF)
        return None

    def rueda(self, fijado, pasos):
        if not self.puede_desplazar(fijado) or self._teclas_pulsadas():
            return False
        delta = pasos * 120
        enviados = self._enviar(fijado.posicion, [(self._RUEDA, delta)])
        if enviados == 2:
            return True
        if enviados == 0:
            receptor = self._receptor_en_cliente(fijado)
            coordenadas = self._coordenadas_mensaje(fijado.posicion)
            if receptor is not None and coordenadas is not None:
                if self._u.PostMessageW(receptor[0], 0x020A, (delta & 0xFFFF) << 16, coordenadas):
                    return True
        print("Windows rechazó el desplazamiento por gestos.")
        return False

    def _ventana_en(self, punto):
        manejador = self._u.WindowFromPoint(wintypes.POINT(*punto))
        return self._u.GetAncestor(manejador, 2) if manejador else None  # GA_ROOT

    def _teclas_pulsadas(self):
        return any(self._u.GetAsyncKeyState(tecla) & 0x8000
                   for tecla in (1, 2, 4, 0x10, 0x11, 0x12, 0x5B, 0x5C))

    def _enviar(self, punto, eventos):
        izq, sup, ancho, alto = (self._u.GetSystemMetrics(i) for i in (76, 77, 78, 79))
        x, y = punto
        if not (izq <= x < izq + ancho and sup <= y < sup + alto):
            return 0
        nx = ((x - izq) * 65536 + 32768) // ancho
        ny = ((y - sup) * 65536 + 32768) // alto
        entradas = [_Input(0, _MouseInput(nx, ny, 0, self._MOVER, 0, 0))]
        entradas.extend(_Input(0, _MouseInput(0, 0, dato, flags, 0, 0)) for flags, dato in eventos)
        return self._enviar_eventos(entradas)

    def _enviar_eventos(self, entradas):
        paquete = (_Input * len(entradas))(*entradas)
        return self._u.SendInput(len(paquete), paquete, ctypes.sizeof(_Input))

    def mostrar(self, punto, modo):
        if self._mostrado == (punto, modo):
            return
        if self._raiz is None:
            self._crear_superposicion()
        colores = {"apuntando": "#2563eb", "fijado": "#16a34a", "scroll": "#d97706"}
        self._circulo.itemconfigure("aro", outline=colores[modo])
        self._circulo.itemconfigure("contorno", state="hidden" if modo == "apuntando" else "normal")
        self._circulo.itemconfigure("aro", state="hidden" if modo == "apuntando" else "normal")
        self._circulo.itemconfigure("centro", fill=colores[modo])
        x, y = (eje - self._TAMANIO // 2 for eje in punto)
        self._u.SetWindowPos(self._marco, -1, x, y, self._TAMANIO, self._TAMANIO,
                             self._SIN_FOCO | 0x0040)  # SHOWWINDOW
        self._mostrado = (punto, modo)

    def ocultar(self):
        if self._mostrado is not None:
            self._u.ShowWindow(self._marco, 0)
            self._mostrado = None

    def procesar_eventos(self):
        if self._raiz is not None:
            self._raiz.update()

    def destruir(self):
        if self._raiz is not None:
            self.ocultar()
            self._raiz.destroy()
            self._raiz = None

    def _crear_superposicion(self):
        import tkinter as tk

        transparente = "#ff00ff"
        self._raiz = tk.Tk()
        self._raiz.withdraw()
        self._raiz.overrideredirect(True)
        self._raiz.attributes("-transparentcolor", transparente)
        self._circulo = tk.Canvas(self._raiz, width=self._TAMANIO, height=self._TAMANIO,
                                  bg=transparente, highlightthickness=0)
        self._circulo.pack()
        self._circulo.create_oval(3, 3, 27, 27, outline="white", width=5, tags="contorno")
        self._circulo.create_oval(3, 3, 27, 27, width=2, tags="aro")
        self._circulo.create_oval(13, 13, 17, 17, outline="white", tags="centro")
        self._raiz.update_idletasks()
        # Tk crea un marco nativo para la ventana. Se configura antes de que la
        # superposición pueda ganar foco o interceptar una pulsación.
        hijo = self._raiz.winfo_id()
        self._marco = self._u.GetAncestor(hijo, 2) or hijo
        obtener = getattr(self._u, "GetWindowLongPtrW", self._u.GetWindowLongW)
        guardar = getattr(self._u, "SetWindowLongPtrW", self._u.SetWindowLongW)
        obtener.argtypes = [wintypes.HWND, ctypes.c_int]
        obtener.restype = ctypes.c_ssize_t
        guardar.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
        guardar.restype = ctypes.c_ssize_t
        estilo = obtener(self._marco, -20)  # GWL_EXSTYLE
        # NOACTIVATE | LAYERED | TOOLWINDOW | TRANSPARENT
        guardar(self._marco, -20, estilo | 0x080800A0)
        self._raiz.deiconify()
        self._raiz.update_idletasks()
