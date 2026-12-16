import ctypes
from ctypes import wintypes
from unittest.mock import Mock, patch

from manos import ControlGestos, ManoDetectada, Monitor
from puntero_escritorio import EntradaWindows, PuntoFijado, PunteroEscritorio


MONITOR = Monitor(1, (0, 0, 1000, 800), (0, 0, 1000, 760))
VECINO = Monitor(2, (1001, 0, 1801, 800), (1001, 0, 1801, 760))
INDICE = ManoDetectada("señalar", (0.50, 0.50), 1.0, (0.50, 0.50))
PULGAR = ManoDetectada("pulgar arriba", (0.50, 0.50), 1.0)


class EntradaFalsa:
    def __init__(self):
        self.preview = None
        self.clics = []
        self.pasos = []
        self.activo = 20
        self.destino = 20
        self.cursor = (230, 160)

    def pantallas(self):
        return [MONITOR, VECINO], MONITOR

    def mostrar(self, punto, modo):
        self.preview = (punto, modo)

    def ocultar(self):
        self.preview = None

    def fijar(self, punto):
        return PuntoFijado(punto, self.destino, self.activo)

    def fijar_scroll(self, preferido=None):
        elegido = self.fijar(preferido if preferido is not None else self.cursor)
        return elegido if self.puede_desplazar(elegido) else None

    def clic(self, fijado):
        self.clics.append(fijado.posicion)
        return True

    def puede_desplazar(self, fijado):
        return fijado.destino == fijado.foco == self.activo

    def rueda(self, fijado, pasos):
        self.pasos.append((fijado.posicion, pasos))
        return True


def sostener_indice(puntero, inicio=0.0, mano=INDICE):
    for cuadro in range(10):
        puntero.actualizar(mano, inicio + cuadro / 10)


def dos_dedos(altura=0.50, x=0.50, *, horizontal=True):
    return ManoDetectada("paz", (x, altura), 0.8, dedos_horizontales=horizontal)


def iniciar_scroll(puntero, inicio=1.0):
    for intervalo in (0.0, 0.18, 0.38):
        puntero.actualizar(dos_dedos(), inicio + intervalo)


def test_pulgar_solo_no_hace_clic_y_mantenerlo_despues_de_fijar_dispara_una_sola_vez():
    entrada = EntradaFalsa()
    puntero = PunteroEscritorio(entrada)
    for cuadro in range(9):
        puntero.actualizar(PULGAR, cuadro / 10)
    assert entrada.clics == []
    sostener_indice(puntero, 1.0)
    posicion, modo = entrada.preview
    assert modo == "fijado"
    puntero.actualizar(None, 2.0)
    for cuadro in range(21, 34):
        puntero.actualizar(PULGAR, cuadro / 10)
    assert entrada.clics == [posicion]
    assert entrada.preview is None


def test_perder_la_postura_reinicia_la_confirmacion_y_la_transicion_caduca():
    entrada = EntradaFalsa()
    puntero = PunteroEscritorio(entrada)
    sostener_indice(puntero)
    puntero.actualizar(PULGAR, 1.0)
    puntero.actualizar(PULGAR, 1.15)
    puntero.actualizar(None, 1.2)
    puntero.actualizar(PULGAR, 1.3)
    puntero.actualizar(PULGAR, 1.5)
    assert entrada.clics == []
    puntero.actualizar(PULGAR, 1.65)
    assert len(entrada.clics) == 1

    sostener_indice(puntero, 2.0)
    puntero.actualizar(None, 3.7)
    puntero.actualizar(PULGAR, 3.85)
    puntero.actualizar(PULGAR, 4.2)
    assert len(entrada.clics) == 1


def test_dedos_horizontales_inician_scroll_invertido_con_velocidad_variable():
    entrada = EntradaFalsa()
    puntero = PunteroEscritorio(entrada)
    punto = entrada.cursor
    puntero.actualizar(dos_dedos(), 1.0)
    puntero.actualizar(dos_dedos(), 1.34)
    assert entrada.preview is None
    puntero.actualizar(dos_dedos(), 1.38)
    assert entrada.preview == (punto, "scroll")
    assert not entrada.pasos

    for cuadro in range(1, 11):
        puntero.actualizar(dos_dedos(0.54), 1.38 + cuadro / 10)
    lento = sum(pasos for _, pasos in entrada.pasos)
    assert lento > 0
    assert len(entrada.pasos) > 1  # Mantener la altura sigue desplazando.

    for cuadro in range(1, 11):
        puntero.actualizar(dos_dedos(0.62), 2.38 + cuadro / 10)
    rapido = sum(pasos for _, pasos in entrada.pasos) - lento
    assert rapido > lento
    ultimo = len(entrada.pasos)
    for cuadro in range(1, 8):
        puntero.actualizar(dos_dedos(0.51), 3.38 + cuadro / 10)
    assert len(entrada.pasos) == ultimo

    for cuadro in range(1, 5):
        puntero.actualizar(dos_dedos(0.40), 4.08 + cuadro / 10)
    assert len(entrada.pasos) > ultimo
    assert all(pasos < 0 for _, pasos in entrada.pasos[ultimo:])
    assert all(destino == punto for destino, _ in entrada.pasos)
    ultimo = len(entrada.pasos)
    puntero.actualizar(None, 4.51)
    puntero.actualizar(None, 4.92)
    assert entrada.preview is None
    assert len(entrada.pasos) == ultimo and entrada.clics == []


def test_una_mano_con_dedos_verticales_no_inicia_scroll():
    entrada = EntradaFalsa()
    puntero = PunteroEscritorio(entrada)
    for cuadro in range(10):
        puntero.actualizar(dos_dedos(0.50 + cuadro * 0.025, horizontal=False), cuadro / 10)
    assert entrada.preview is None and entrada.pasos == []


def test_dos_dedos_pueden_fijar_el_punto_visible_sin_el_aro_verde():
    entrada = EntradaFalsa()
    puntero = PunteroEscritorio(entrada)
    for cuadro in range(7):
        puntero.actualizar(INDICE, cuadro / 10)
    punto, modo = entrada.preview
    assert modo == "apuntando"
    puntero.actualizar(dos_dedos(), 0.70)
    puntero.actualizar(dos_dedos(), 0.90)
    assert entrada.preview == (punto, "apuntando")
    puntero.actualizar(dos_dedos(), 1.08)
    assert entrada.preview == (punto, "scroll")
    assert entrada.pasos == []


def test_el_scroll_integra_el_tiempo_y_limita_la_velocidad_maxima():
    resultados = []
    for cuadros in (10, 30):
        entrada = EntradaFalsa()
        puntero = PunteroEscritorio(entrada)
        sostener_indice(puntero)
        iniciar_scroll(puntero)
        for cuadro in range(1, cuadros + 1):
            puntero.actualizar(dos_dedos(0.9), 1.38 + cuadro / cuadros)
        resultados.append(sum(pasos for _, pasos in entrada.pasos))
    assert all(17 <= pasos <= 18 for pasos in resultados)


def test_perder_los_dos_dedos_detiene_la_rueda_y_retomar_conserva_el_centro():
    entrada = EntradaFalsa()
    puntero = PunteroEscritorio(entrada)
    sostener_indice(puntero)
    iniciar_scroll(puntero)
    puntero.actualizar(dos_dedos(0.64), 1.48)
    pasos_antes = list(entrada.pasos)
    assert pasos_antes
    assert puntero.actualizar(INDICE, 1.53)  # El detector perdió momentáneamente el dedo medio.
    puntero.actualizar(None, 1.57)
    puntero.actualizar(dos_dedos(0.64), 1.63)
    assert entrada.pasos == pasos_antes
    puntero.actualizar(dos_dedos(0.64), 1.73)
    assert len(entrada.pasos) > len(pasos_antes)
    assert all(pasos > 0 for _, pasos in entrada.pasos)
    puntero.actualizar(None, 1.80)
    ultimo = list(entrada.pasos)
    puntero.actualizar(dos_dedos(0.64), 2.02)
    assert entrada.preview is None and entrada.pasos == ultimo


def test_puntero_impide_que_una_palma_o_un_puno_durante_el_scroll_muevan_la_ventana():
    entrada = EntradaFalsa()
    puntero = PunteroEscritorio(entrada)
    traslados = []
    agarre = Mock(agarrando=False)
    selector = Mock(abierto=False)
    control = ControlGestos(agarre, traslados.append, selector, puntero)
    palma = ManoDetectada("palma", (0.50, 0.50), 1.0)
    barrido = ManoDetectada("palma", (0.50, 0.69), 1.0)
    puno = ManoDetectada("puno", (0.50, 0.50), 0.1)
    ok = ManoDetectada("ok", (0.50, 0.50), 0.1)

    for cuadro in range(10):
        control.actualizar([INDICE], cuadro / 10)
    for t, gesto in ((1.0, dos_dedos()), (1.18, dos_dedos()), (1.38, dos_dedos()),
                    (1.43, palma), (1.5, palma), (1.56, barrido)):
        control.actualizar([gesto], t)
    for cuadro in range(16, 23):
        control.actualizar([puno], cuadro / 10)
    for cuadro in range(23, 30):
        control.actualizar([ok], cuadro / 10)
    assert traslados == []
    selector.alternar.assert_not_called()
    assert all(llamada.args == (None, None) for llamada in agarre.actualizar.call_args_list)

    for cuadro in range(30, 35):
        control.actualizar([], cuadro / 10)
    control.actualizar([palma], 3.5)
    control.actualizar([palma], 3.65)
    control.actualizar([barrido], 3.75)
    assert traslados == ["abajo"]


def test_scroll_no_se_inicia_sobre_otra_ventana_y_se_cancela_si_cambia_el_foco():
    entrada = EntradaFalsa()
    puntero = PunteroEscritorio(entrada)
    entrada.destino = 30
    iniciar_scroll(puntero)
    assert entrada.preview is None

    entrada.destino = 20
    for cuadro in range(14, 21):
        puntero.actualizar(dos_dedos(), cuadro / 10)
    assert entrada.preview is None
    puntero.actualizar(None, 2.1)
    iniciar_scroll(puntero, 3.0)
    assert entrada.preview[1] == "scroll"
    entrada.activo = 30
    puntero.actualizar(dos_dedos(), 3.45)
    assert entrada.preview is None and entrada.pasos == []
    entrada.destino = 30
    for cuadro in range(35, 43):
        puntero.actualizar(dos_dedos(0.65), cuadro / 10)
    assert entrada.preview is None and entrada.pasos == []


def test_una_mano_desplaza_y_dos_manos_detienen_la_rueda_antes_de_pausar():
    entrada = EntradaFalsa()
    puntero = PunteroEscritorio(entrada)
    control = ControlGestos(Mock(agarrando=False), lambda _: None, puntero=puntero)
    for instante, altura in ((1.0, 0.5), (1.18, 0.5), (1.38, 0.5), (1.49, 0.62)):
        control.actualizar([dos_dedos(altura)], instante)
    assert control.activo and entrada.pasos
    ultimo = list(entrada.pasos)
    doble_paz = [dos_dedos(0.62, horizontal=False), dos_dedos(x=0.7, horizontal=False)]
    control.actualizar(doble_paz, 1.5)
    assert control.activo and entrada.pasos == ultimo and entrada.preview is None
    for cuadro in range(16, 27):
        control.actualizar(doble_paz, cuadro / 10)
    assert not control.activo and entrada.pasos == ultimo

    control.actualizar([], 2.7)
    control.actualizar([], 2.85)
    for cuadro in range(29, 41):
        control.actualizar(doble_paz, cuadro / 10)
    assert control.activo and entrada.pasos == ultimo
    for cuadro in range(41, 46):
        control.actualizar([dos_dedos(0.62)], cuadro / 10)
    assert entrada.pasos == ultimo


def test_entrada_windows_da_prioridad_al_panel_apuntado_y_luego_al_cursor():
    usuario = Mock()
    usuario.GetForegroundWindow.return_value = 20
    entrada = EntradaWindows(usuario, lambda: [])

    def leer_cursor(punto):
        posicion = ctypes.cast(punto, ctypes.POINTER(wintypes.POINT)).contents
        posicion.x, posicion.y = -100, 170
        return True

    usuario.GetCursorPos.side_effect = leer_cursor
    cursor = PuntoFijado((-100, 170), 20, 20)
    apuntado = PuntoFijado((-40, 210), 20, 20)
    with patch.object(entrada, "puede_desplazar", side_effect=lambda punto: punto in (cursor, apuntado)):
        assert entrada.fijar_scroll(apuntado.posicion) == apuntado
        usuario.GetCursorPos.assert_not_called()
        assert entrada.fijar_scroll((400, 300)) == cursor
        usuario.GetClientRect.assert_not_called()


def test_entrada_windows_usa_el_centro_del_contenido_y_valida_que_sea_del_foco():
    usuario = Mock()
    usuario.GetForegroundWindow.return_value = 20
    entrada = EntradaWindows(usuario, lambda: [])

    def cursor_fuera(referencia):
        punto = ctypes.cast(referencia, ctypes.POINTER(wintypes.POINT)).contents
        punto.x, punto.y = 360, 220
        return True

    def area_cliente(_, referencia):
        rect = ctypes.cast(referencia, ctypes.POINTER(wintypes.RECT)).contents
        rect.right, rect.bottom = 400, 180
        return True

    def pantalla(_, referencia):
        punto = ctypes.cast(referencia, ctypes.POINTER(wintypes.POINT)).contents
        punto.x -= 1200
        punto.y += 300
        return True

    usuario.GetCursorPos.side_effect = cursor_fuera
    usuario.GetClientRect.side_effect = area_cliente
    usuario.ClientToScreen.side_effect = pantalla
    centro = PuntoFijado((-1000, 390), 20, 20)
    with patch.object(entrada, "puede_desplazar", side_effect=lambda punto: punto == centro):
        assert entrada.fijar_scroll() == centro
    with patch.object(entrada, "puede_desplazar", return_value=False):
        assert entrada.fijar_scroll() is None

def test_apuntar_al_borde_cruza_al_vecino_y_exige_recentrar_el_indice():
    entrada = EntradaFalsa()
    puntero = PunteroEscritorio(entrada)
    borde = ManoDetectada("señalar", (0.8, 0.5), 1.0, (0.87, 0.50))
    for cuadro in range(14):
        puntero.actualizar(borde, cuadro / 10)
    assert entrada.preview == ((1401, 400), "apuntando")
    for cuadro in range(14, 23):
        puntero.actualizar(INDICE, cuadro / 10)
    assert entrada.preview == ((1400, 400), "fijado")


def test_pulgar_del_selector_solo_entrega_el_foco_y_no_el_clic():
    entrada = EntradaFalsa()
    puntero = PunteroEscritorio(entrada)
    selector = Mock()
    selector.abierto = True
    selector.confirmar.side_effect = lambda: setattr(selector, "abierto", False)
    agarre = Mock(agarrando=False)
    control = ControlGestos(agarre, lambda _: None, selector, puntero)
    for cuadro in range(10):
        control.actualizar([INDICE], cuadro / 10)
    assert entrada.preview is None
    for cuadro in range(10, 23):
        control.actualizar([PULGAR], cuadro / 10)
    selector.confirmar.assert_called_once_with()
    assert entrada.clics == []


def test_entrada_windows_revalida_destino_y_empaqueta_un_movimiento_y_un_solo_clic():
    usuario = Mock()
    entrada = EntradaWindows(usuario, lambda: [])
    foco = PuntoFijado((-100, 100), 20, 30)
    usuario.GetSystemMetrics.side_effect = {76: -1000, 77: 0, 78: 2000, 79: 800}.__getitem__
    usuario.GetAsyncKeyState.return_value = 0
    usuario.SendInput.return_value = 3
    with patch.object(entrada, "fijar", return_value=PuntoFijado(foco.posicion, 40, 30)):
        assert not entrada.clic(foco)
        usuario.SendInput.assert_not_called()
    with patch.object(entrada, "fijar", return_value=foco):
        assert entrada.clic(foco)
    cantidad, paquete, _ = usuario.SendInput.call_args.args
    assert cantidad == 3
    assert [evento.raton.dwFlags for evento in paquete] == [0xC001, 0x0002, 0x0004]
    assert (paquete[0].raton.dx, paquete[0].raton.dy) == (29507, 8232)


def test_entrada_windows_suelta_el_boton_si_solo_entra_parte_del_paquete():
    usuario = Mock()
    entrada = EntradaWindows(usuario, lambda: [])
    foco = PuntoFijado((200, 100), 20, 30)
    usuario.GetSystemMetrics.side_effect = {76: 0, 77: 0, 78: 1000, 79: 800}.__getitem__
    usuario.GetAsyncKeyState.return_value = 0
    usuario.SendInput.side_effect = [2, 1]
    with patch.object(entrada, "fijar", return_value=foco):
        assert not entrada.clic(foco)
    assert usuario.SendInput.call_count == 2
    cantidad, paquete, _ = usuario.SendInput.call_args.args
    assert cantidad == 1 and paquete[0].raton.dwFlags == 0x0004
    usuario.PostMessageW.assert_not_called()


def test_entrada_windows_entrega_clic_y_rueda_directamente_al_control_activo_si_falla_sendinput():
    usuario = Mock()
    entrada = EntradaWindows(usuario, lambda: [])
    foco = PuntoFijado((-200, 140), 20, 20)
    usuario.GetAsyncKeyState.return_value = 0
    with (patch.object(entrada, "fijar", return_value=foco),
          patch.object(entrada, "_receptor_en_cliente", return_value=(21, (100, 25))),
          patch.object(entrada, "_enviar", return_value=0)):
        assert entrada.clic(foco)
        assert entrada.rueda(foco, -2)
    assert [llamada.args for llamada in usuario.PostMessageW.call_args_list] == [
        (21, 0x0201, 1, (25 << 16) | 100),
        (21, 0x0202, 0, (25 << 16) | 100),
        (21, 0x020A, (0xFFFF & -240) << 16, (140 << 16) | (0xFFFF & -200)),
    ]


def test_entrada_windows_no_envia_mensajes_si_el_destino_no_es_el_foco_original():
    usuario = Mock()
    entrada = EntradaWindows(usuario, lambda: [])
    foco = PuntoFijado((100, 50), 20, 30)
    usuario.GetAsyncKeyState.return_value = 0
    with (patch.object(entrada, "fijar", return_value=foco),
          patch.object(entrada, "_enviar", return_value=0)):
        assert not entrada.clic(foco)
        assert not entrada.rueda(foco, 1)
    usuario.PostMessageW.assert_not_called()
