"""Selector de ventanas para manejar con gestos o con el ratón."""

from collections import deque
from dataclasses import dataclass
from time import monotonic


@dataclass(frozen=True)
class OpcionVentana:
    manejador: int
    proceso: int
    titulo: str
    pantalla: str


def _agrupar_en_paginas(opciones, columnas, filas):
    """Forma filas de tarjetas sin mezclar monitores en una misma fila."""
    grupos = {}
    for indice, opcion in enumerate(opciones):
        grupos.setdefault(opcion.pantalla, []).append(indice)
    renglones = [
        (pantalla, indices[inicio:inicio + columnas])
        for pantalla, indices in grupos.items()
        for inicio in range(0, len(indices), columnas)
    ]
    return [renglones[inicio:inicio + filas] for inicio in range(0, len(renglones), filas)]


class SelectorVentanas:
    TIEMPO_TARJETA = 0.25
    TIEMPO_PAGINA = 0.45
    MARGEN_CAMARA = 0.16

    def __init__(self, listar, foco, activar, posicionar):
        self.abierto = False
        self._listar = listar
        self._foco = foco
        self._activar = activar
        self._posicionar = posicionar
        self._recientes = deque(maxlen=64)
        self._raiz = None
        self._opciones = []
        self._anterior = None
        self._marco = None
        self._pendiente = None
        self._seleccion = None
        self._pagina = 0
        self._paginas = []
        self._zonas = {}
        self._puntero = None
        self._objetivo = None
        self._desde = None
        self._alcanzado = False

    def alternar(self):
        if self.abierto:
            self.cerrar()
        else:
            self.abrir()

    def abrir(self):
        if self.abierto:
            return
        anterior = self._foco()
        self._registrar_foco(anterior)
        orden = {manejador: i for i, manejador in enumerate(self._recientes)}
        self._opciones = sorted(self._listar(), key=lambda v: orden.get(v.manejador, len(orden)))
        self._anterior = next((v for v in self._opciones if v.manejador == anterior), None)
        if self._raiz is None:
            self._crear_interfaz()
        self._seleccion = None
        self._pagina = 0
        self._borrar_puntero()
        self._estado.set("" if self._opciones else "No hay ventanas disponibles.")
        self._boton.state(["disabled"])
        self.abierto = True
        self._raiz.deiconify()
        self._raiz.update_idletasks()
        self._marco = self._posicionar(self._raiz.winfo_id(), anterior)
        self._dibujar()
        self._lienzo.focus_set()

    def cerrar(self, devolver_foco=True):
        if not self.abierto:
            return
        self.abierto = False
        self._pendiente = None
        self._borrar_puntero()
        if devolver_foco and self._anterior is not None and self._foco() == self._marco:
            self._activar(self._anterior)
        self._raiz.withdraw()

    def apuntar(self, punta_indice, ahora):
        """Actualiza el cursor local. Retirar el índice conserva la tarjeta elegida."""
        if not self.abierto:
            return
        if punta_indice is None or self._pendiente is not None:
            if self._puntero is not None:
                self._borrar_puntero()
                self._dibujar()
            return

        ancho, alto = self._lienzo.winfo_width(), self._lienzo.winfo_height()
        margen = self.MARGEN_CAMARA
        x, y = (min(1.0, max(0.0, (eje - margen) / (1 - 2 * margen))) for eje in punta_indice)
        punto = (x * max(0, ancho - 1), y * max(0, alto - 1))
        if self._puntero is not None:
            punto = tuple(a + 0.55 * (b - a) for a, b in zip(self._puntero, punto))
        self._puntero = punto

        objetivo = self._zona_en(*punto)
        if objetivo != self._objetivo:
            self._objetivo = objetivo
            self._desde = ahora
            self._alcanzado = False
            self._dibujar()
        elif objetivo is not None and not self._alcanzado:
            espera = self.TIEMPO_TARJETA if isinstance(objetivo, int) else self.TIEMPO_PAGINA
            if ahora - self._desde >= espera:
                self._alcanzado = True
                self._elegir(objetivo)
        self._dibujar_puntero()

    def confirmar(self):
        if not self.abierto or self._pendiente is not None:
            return
        if self._seleccion is None:
            return
        opcion = self._opciones[self._seleccion]
        if self._activar(opcion):
            self._estado.set("")
            self._pendiente = (opcion, monotonic() + 0.4)
            self._verificar_foco()
        else:
            self._estado.set("Esa ventana ya no está disponible. Elige otra.")

    def procesar_eventos(self):
        if self._raiz is not None:
            self._raiz.update()
        if self.abierto:
            self._verificar_foco()
        else:
            self._registrar_foco(self._foco())

    def destruir(self):
        if self._raiz is not None:
            self.cerrar()
            self._raiz.destroy()
            self._raiz = None

    def _registrar_foco(self, manejador):
        if not manejador or (self._recientes and self._recientes[0] == manejador):
            return
        if manejador in self._recientes:
            self._recientes.remove(manejador)
        self._recientes.appendleft(manejador)

    def _verificar_foco(self):
        if self._pendiente is None:
            return
        opcion, limite = self._pendiente
        if self._foco() == opcion.manejador:
            self.cerrar(devolver_foco=False)
        elif monotonic() >= limite:
            self._pendiente = None
            self._estado.set("Windows no cambió el foco. Elige la ventana y haz clic en Activar.")

    def _borrar_puntero(self):
        self._puntero = None
        self._objetivo = None
        self._desde = None
        self._alcanzado = False

    def _zona_en(self, x, y):
        return next((zona for zona, (izq, sup, der, inf) in self._zonas.items()
                     if izq <= x < der and sup <= y < inf), None)

    def _elegir(self, objetivo):
        if not self.abierto or self._pendiente is not None or objetivo is None:
            return
        if isinstance(objetivo, int):
            self._seleccion = objetivo
            self._boton.state(["!disabled"])
            self._estado.set(self._opciones[objetivo].titulo)
            self._dibujar()
        else:
            self._cambiar_pagina(-1 if objetivo == "anterior" else 1)

    def _cambiar_pagina(self, paso):
        if self.abierto and self._pendiente is None and 0 <= self._pagina + paso < len(self._paginas):
            self._pagina += paso
            self._dibujar()

    def _clic(self, evento, confirmar=False):
        objetivo = self._zona_en(evento.x, evento.y)
        if confirmar:
            if isinstance(objetivo, int):
                self._elegir(objetivo)
                self.confirmar()
        else:
            self._elegir(objetivo)

    def _mover_teclado(self, paso):
        visibles = [zona for zona in self._zonas if isinstance(zona, int)]
        if visibles:
            origen = -1 if paso > 0 else 0
            if self._seleccion in visibles:
                origen = visibles.index(self._seleccion)
            self._elegir(visibles[(origen + paso) % len(visibles)])

    def _titulo_ajustado(self, titulo, ancho):
        medir = self._fuente_tarjeta.measure
        if medir(titulo) <= ancho:
            return titulo
        inicio, fin = 0, len(titulo)
        while inicio < fin:
            medio = (inicio + fin + 1) // 2
            if medir(titulo[:medio] + "…") <= ancho:
                inicio = medio
            else:
                fin = medio - 1
        return titulo[:inicio].rstrip() + "…"

    def _dibujar(self, _evento=None):
        if not self.abierto:
            return
        lienzo = self._lienzo
        lienzo.delete("all")
        self._zonas.clear()
        ancho, alto = lienzo.winfo_width(), lienzo.winfo_height()
        if ancho < 32 or alto < 100:
            return
        margen, separacion, alto_tarjeta, alto_grupo = 12, 8, 53, 23
        columnas = max(1, min(4, (ancho - 2 * margen + separacion) // 168))
        filas = max(1, (alto - 2 * margen - 30) // (alto_tarjeta + alto_grupo + separacion))
        self._paginas = _agrupar_en_paginas(self._opciones, columnas, filas)
        if not self._paginas:
            return
        self._pagina = min(self._pagina, len(self._paginas) - 1)
        ancho_tarjeta = (ancho - 2 * margen - (columnas - 1) * separacion) // columnas
        pantalla_anterior, y = None, margen
        for pantalla, indices in self._paginas[self._pagina]:
            if pantalla != pantalla_anterior:
                lienzo.create_text(margen, y, text=pantalla, anchor="nw", fill="#475569",
                                    font=self._fuente_grupo)
                y += alto_grupo
            pantalla_anterior = pantalla
            for columna, indice in enumerate(indices):
                x = margen + columna * (ancho_tarjeta + separacion)
                caja = (x, y, x + ancho_tarjeta, y + alto_tarjeta)
                self._zonas[indice] = caja
                elegido, apuntado = indice == self._seleccion, indice == self._objetivo
                borde = "#1d4ed8" if elegido or apuntado else "#cbd5e1"
                lienzo.create_rectangle(*caja, fill="#dbeafe" if elegido else "#ffffff",
                                         outline=borde, width=2 if elegido or apuntado else 1)
                titulo = self._titulo_ajustado(self._opciones[indice].titulo, ancho_tarjeta - 22)
                lienzo.create_text(x + 11, y + alto_tarjeta // 2, text=titulo, anchor="w",
                                    fill="#0f172a", font=self._fuente_tarjeta)
            y += alto_tarjeta + separacion

        if len(self._paginas) > 1:
            inferior = alto - 5
            superior = inferior - 29
            lienzo.create_text(ancho // 2, superior + 14, text=f"{self._pagina + 1} / {len(self._paginas)}",
                                fill="#475569", font=self._fuente_grupo)
            for clave, texto, visible, x in (
                ("anterior", "‹  Anterior", self._pagina > 0, margen),
                ("siguiente", "Siguiente  ›", self._pagina < len(self._paginas) - 1, ancho - margen - 104),
            ):
                if visible:
                    caja = (x, superior, x + 104, inferior)
                    self._zonas[clave] = caja
                    lienzo.create_rectangle(*caja, fill="#dbeafe" if clave == self._objetivo else "#ffffff",
                                             outline="#94a3b8")
                    lienzo.create_text(x + 52, superior + 14, text=texto, fill="#1e3a8a",
                                        font=self._fuente_grupo)
        self._dibujar_puntero()

    def _dibujar_puntero(self):
        self._lienzo.delete("puntero")
        if self._puntero is not None:
            x, y = self._puntero
            self._lienzo.create_oval(x - 6, y - 6, x + 6, y + 6, fill="#1d4ed8",
                                     outline="white", width=2, tags="puntero")

    def _crear_interfaz(self):
        import tkinter as tk
        from tkinter import font, ttk

        self._raiz = tk.Tk()
        self._raiz.withdraw()
        self._raiz.title("Cambiar de ventana")
        self._raiz.attributes("-topmost", True)
        self._raiz.minsize(510, 320)
        self._raiz.protocol("WM_DELETE_WINDOW", self.cerrar)
        self._raiz.bind("<Escape>", lambda _: self.cerrar())
        self._raiz.bind("<Return>", lambda _: self.confirmar())
        self._raiz.bind("<Up>", lambda _: self._mover_teclado(-1))
        self._raiz.bind("<Down>", lambda _: self._mover_teclado(1))
        self._raiz.bind("<Prior>", lambda _: self._cambiar_pagina(-1))
        self._raiz.bind("<Next>", lambda _: self._cambiar_pagina(1))

        panel = ttk.Frame(self._raiz, padding=16)
        panel.pack(fill="both", expand=True)
        ttk.Label(panel, text="Apunta con el índice. Mantén un instante y confirma con el pulgar arriba.").pack(anchor="w")

        self._fuente_tarjeta = font.Font(root=self._raiz, family="Segoe UI", size=11, weight="bold")
        self._fuente_grupo = font.Font(root=self._raiz, family="Segoe UI", size=10)
        self._lienzo = tk.Canvas(panel, width=720, height=388, bg="#f1f5f9", highlightthickness=0)
        self._lienzo.pack(fill="both", expand=True, pady=10)
        self._lienzo.bind("<Configure>", self._dibujar)
        self._lienzo.bind("<Button-1>", self._clic)
        self._lienzo.bind("<Double-Button-1>", lambda evento: self._clic(evento, confirmar=True))

        self._estado = tk.StringVar(master=self._raiz)
        ttk.Label(panel, textvariable=self._estado, width=52).pack(side="left", fill="x", expand=True)
        self._boton = ttk.Button(panel, text="Activar", command=self.confirmar)
        self._boton.pack(side="right")
