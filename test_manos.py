"""Tests del clasificador geométrico y del agarre de ventanas de manos.py.

Las reglas y el estado del agarre son puros: se fijan aquí con manos sintéticas
(en coordenadas de imagen, x a la derecha, y hacia abajo, muñeca en 0.50, 0.90)
y con una ventana falsa que anota lo que le hacen.
"""

from unittest.mock import Mock, patch

from pytest import approx

from manos import (
    ANIMACION, PINZA_ABIERTA, PINZA_CERRADA, ZOOM_MAXIMO, ZOOM_MINIMO,
    SW_MAXIMIZE, SW_RESTORE, Agarre, ControlGestos, Deslizamiento, ManoDetectada,
    Monitor, Ventana, _activar_ventana, _area_trabajo_de_ventana, _limitar_posicion, apertura_pinza,
    centro_palma, clasificar, dedos_extendidos, dedos_juntos_horizontales, factor_zoom, monitor_vecino,
    posicion_ventana, rect_en_monitor,
    trasladar_ventana_en_primer_plano,
)
from selector_ventanas import OpcionVentana, SelectorVentanas

MUNECA = (0.50, 0.90)

# Cadena de articulaciones por dedo después del nudillo: (extendido, doblado).
DEDOS = {
    "indice": ((0.58, 0.62), ((0.58, 0.52), (0.58, 0.45), (0.58, 0.38)),
                              ((0.58, 0.60), (0.58, 0.64), (0.58, 0.68))),
    "mayor": ((0.50, 0.60), ((0.50, 0.49), (0.50, 0.42), (0.50, 0.35)),
                            ((0.50, 0.58), (0.50, 0.62), (0.50, 0.66))),
    "anular": ((0.42, 0.62), ((0.42, 0.52), (0.42, 0.45), (0.42, 0.38)),
                             ((0.42, 0.60), (0.42, 0.64), (0.42, 0.68))),
    "menique": ((0.35, 0.66), ((0.35, 0.57), (0.35, 0.51), (0.35, 0.45)),
                              ((0.35, 0.64), (0.35, 0.68), (0.35, 0.72))),
}

PULGAR_BASE = (0.60, 0.80)
PULGAR_EXTENDIDO = ((0.66, 0.72), (0.72, 0.64), (0.80, 0.56))
PULGAR_DOBLADO = ((0.58, 0.72), (0.56, 0.68), (0.48, 0.66))


def mano(pulgar=False, indice=False, mayor=False, anular=False, menique=False,
         escala=1.0, corrimiento=(0.0, 0.0)):
    """Arma los 21 puntos de una mano con los dedos nombrados extendidos."""
    puntos = [MUNECA, PULGAR_BASE, *(PULGAR_EXTENDIDO if pulgar else PULGAR_DOBLADO)]
    for nombre, esta_afuera in (("indice", indice), ("mayor", mayor),
                                ("anular", anular), ("menique", menique)):
        nudillo, extendido, doblado = DEDOS[nombre]
        puntos += [nudillo, *(extendido if esta_afuera else doblado)]
    return [(corrimiento[0] + escala * x, corrimiento[1] + escala * y)
            for x, y in puntos]


def mano_ok():
    """21 puntos del gesto OK: pulgar e índice tocándose, los otros tres arriba."""
    puntos = list(mano(mayor=True, anular=True, menique=True))
    puntos[3] = (0.64, 0.66)   # articulación del pulgar
    puntos[4] = (0.64, 0.60)   # punta del pulgar
    puntos[7] = (0.58, 0.58)   # articulación del índice
    puntos[8] = (0.66, 0.64)   # punta del índice, doblada hasta la del pulgar
    return puntos


def test_dedos_extendidos_informa_cuales_estan_salidos():
    assert dedos_extendidos(mano(indice=True, menique=True)) == (False, True, False, False, True)
    assert dedos_extendidos(mano(pulgar=True)) == (True, False, False, False, False)
    assert dedos_extendidos(mano()) == (False, False, False, False, False)


def test_puno():
    assert clasificar(mano()) == "puno"


def test_palma_necesita_al_menos_cuatro_dedos():
    assert clasificar(mano(pulgar=True, indice=True, mayor=True, anular=True, menique=True)) == "palma"
    assert clasificar(mano(indice=True, mayor=True, anular=True, menique=True)) == "palma"


def test_paz_es_indice_y_mayor_solos():
    assert clasificar(mano(indice=True, mayor=True)) == "paz"
    assert clasificar(mano(pulgar=True, indice=True, mayor=True)) == "paz"


def test_postura_de_scroll_acepta_dedos_juntos_hacia_cualquiera_de_los_dos_lados():
    dedos = mano(indice=True, mayor=True)
    for sentido in (-1, 1):
        imagen = [(sentido * y, -sentido * x) for x, y in dedos]
        articulaciones = [(x, y, 0.0) for x, y in dedos]
        assert clasificar(imagen, articulaciones) == "paz"
        assert dedos_juntos_horizontales(imagen, articulaciones)


def test_postura_de_scroll_descarta_dedos_verticales_o_separados_en_profundidad():
    dedos = mano(indice=True, mayor=True)
    assert not dedos_juntos_horizontales(dedos, dedos)
    imagen = [(y, -x) for x, y in dedos]
    articulaciones = [(x, y, 0.0) for x, y in dedos]
    x, y, _ = articulaciones[8]
    articulaciones[8] = (x, y, 0.16)
    assert not dedos_juntos_horizontales(imagen, articulaciones)


def test_pulgar_arriba_es_el_pulgar_solo_apuntando_arriba():
    assert clasificar(mano(pulgar=True)) == "pulgar arriba"


def test_pulgar_abajo_no_es_pulgar_arriba():
    puntos = list(mano())
    puntos[3] = (0.72, 1.16)   # articulación del pulgar por debajo de su bisagra
    puntos[4] = (0.80, 1.24)   # punta todavía más abajo: apunta hacia abajo
    assert clasificar(puntos) == "desconocido"


def test_ok_gana_sobre_palma():
    assert clasificar(mano_ok()) == "ok"


def test_palma_abierta_con_el_pulgar_cerca_del_indice_no_es_ok():
    """Una palma abierta mantiene el índice extendido; el círculo del OK no."""
    puntos = list(mano(pulgar=True, indice=True, mayor=True, anular=True, menique=True))
    puntos[2] = (0.62, 0.70)   # nudillo del pulgar
    puntos[3] = (0.62, 0.58)   # articulación del pulgar
    puntos[4] = (0.60, 0.46)   # punta del pulgar, al lado del índice en (0.58, 0.38)
    assert clasificar(puntos) == "palma"


def test_senalar_es_indice_extendido_con_o_sin_pulgar():
    assert clasificar(mano(indice=True)) == "señalar"
    assert clasificar(mano(pulgar=True, indice=True)) == "señalar"
    assert clasificar(mano(indice=True, menique=True)) == "desconocido"


def test_indice_visto_de_frente_no_se_convierte_en_puno_ni_en_palma():
    # La punta se dirige hacia la cámara: en imagen parecería un puño o,
    # por la proyección de los demás dedos, una palma.
    geometria = [(x, 0.0, y) for x, y in mano(indice=True)]
    assert clasificar(mano(), geometria) == "señalar"
    assert clasificar(mano(indice=True, mayor=True, anular=True, menique=True), geometria) == "señalar"


def test_palma_exige_los_cuatro_dedos_largos_rectos():
    assert clasificar(mano(pulgar=True, indice=True, mayor=True, anular=True)) != "palma"
    assert clasificar(mano(indice=True, mayor=True, anular=True, menique=True)) == "palma"


def test_dos_dedos_en_profundidad_se_distinguen_del_puno_y_de_la_palma():
    puntos = mano(indice=True, mayor=True)
    assert clasificar(mano(), [(x, 0.0, y) for x, y in puntos]) == "paz"
    assert clasificar(mano(indice=True, mayor=True, anular=True, menique=True),
                      [(x, 0.0, y) for x, y in puntos]) == "paz"


def test_un_puno_a_medias_no_es_puno():
    """Con los dedos a medio cerrar las puntas ya quedan cerca de la muñeca,
    pero no lo bastante como para darlo por un puño."""
    puntos = list(mano())
    puntos[8] = (0.58, 0.62)     # índice a medio cerrar
    puntos[12] = (0.50, 0.60)    # mayor a medio cerrar
    puntos[16] = (0.42, 0.62)    # anular a medio cerrar
    puntos[20] = (0.35, 0.66)    # meñique a medio cerrar
    assert clasificar(puntos) == "desconocido"


def test_las_etiquetas_no_dependen_de_posicion_ni_tamanio():
    for opciones, esperado in (
        (dict(), "puno"),
        (dict(indice=True, mayor=True), "paz"),
        (dict(pulgar=True), "pulgar arriba"),
    ):
        assert clasificar(mano(**opciones, escala=0.4, corrimiento=(0.3, -0.2))) == esperado


# --- el agarre de la ventana en primer plano ---

PANTALLA = (1000, 800)
CHICO = (320, 240)


def test_centro_palma_es_el_promedio_de_muneca_y_nudillos():
    puntos = mano()
    claves = [puntos[0], puntos[5], puntos[9], puntos[13], puntos[17]]
    esperado = (sum(p[0] for p in claves) / 5, sum(p[1] for p in claves) / 5)
    assert centro_palma(puntos) == approx(esperado)


def test_la_ventana_se_mueve_lo_mismo_que_la_mano():
    # la mano va en anchos de cámara: 0.1 a la derecha y 0.05 abajo -> 100 px y 50 px
    assert posicion_ventana((0.5, 0.5), (100.0, 100.0), (0.6, 0.55), PANTALLA, CHICO) == approx((200.0, 150.0))


def test_una_diagonal_de_la_mano_es_una_diagonal_en_pantalla():
    """Las dos axes se miden en la misma unidad (ancho de cámara): nada de desvío."""
    assert posicion_ventana((0.5, 0.5), (100.0, 100.0), (0.6, 0.6), PANTALLA, CHICO) == approx((200.0, 200.0))


def test_la_sensibilidad_escala_el_recorrido():
    assert posicion_ventana((0.5, 0.5), (100.0, 100.0), (0.6, 0.55), PANTALLA, CHICO, 2.0) == approx((300.0, 200.0))


def test_la_ventana_no_se_sale_de_la_pantalla():
    assert posicion_ventana((0.5, 0.5), (100.0, 100.0), (-5.0, -5.0), PANTALLA, CHICO) == approx((0.0, 0.0))
    assert posicion_ventana((0.5, 0.5), (100.0, 100.0), (5.0, 5.0), PANTALLA, CHICO) == approx((680.0, 560.0))


class VentanaFalsa:
    """Anota lo que le hacen, como la ventana real pero sin Win32."""

    def __init__(self, rect=(100, 100, 800, 600), maximizada=False):
        self.rect = rect
        self.maximizada = maximizada
        self.achiques = []
        self.movimientos = []
        self.tamanios = []
        self.restauraciones = 0

    def achicar(self, ancho, alto, area):
        self.achiques.append((ancho, alto))
        x, y = _limitar_posicion(self.rect[:2], (ancho, alto), area)
        self.rect = (x, y, ancho, alto)

    def ubicar(self, x, y, ancho, alto, area=None):
        self.movimientos.append((x, y))
        self.tamanios.append((ancho, alto))
        self.rect = (x, y, ancho, alto)

    def restaurar(self):
        self.restauraciones += 1


def confirmar_puno(agarre, mano=(0.5, 0.5)):
    """Cierra el puño los cuadros suficientes para que el agarre se confirme."""
    for _ in range(Agarre.CUADROS_PUNO):
        agarre.actualizar("puno", mano)


def test_cerrar_el_puno_agarra_la_ventana_en_primer_plano_y_la_achica():
    ventana = VentanaFalsa()
    agarre = Agarre(PANTALLA, CHICO, lambda: ventana)
    assert agarre.agarrando is False
    confirmar_puno(agarre)
    assert agarre.agarrando is True
    assert ventana.achiques == [(320, 240)]
    assert ventana.movimientos == []                 # todavía no se movió


def test_el_puno_tiene_que_confirmarse_antes_de_agarrar():
    """Mientras el puño se va cerrando no se agarra nada."""
    ventana = VentanaFalsa()
    agarre = Agarre(PANTALLA, CHICO, lambda: ventana)
    for _ in range(Agarre.CUADROS_PUNO - 1):
        agarre.actualizar("puno", (0.5, 0.5))
        assert agarre.agarrando is False
    assert ventana.achiques == []
    agarre.actualizar("puno", (0.5, 0.5))
    assert agarre.agarrando is True


def test_el_puno_que_se_corta_se_vuelve_a_contar():
    ventana = VentanaFalsa()
    agarre = Agarre(PANTALLA, CHICO, lambda: ventana)
    for _ in range(Agarre.CUADROS_PUNO - 1):
        agarre.actualizar("puno", (0.5, 0.5))
    agarre.actualizar("desconocido", (0.5, 0.5))     # se abrió un dedo: no era puño
    for _ in range(Agarre.CUADROS_PUNO - 1):
        agarre.actualizar("puno", (0.5, 0.5))
    assert agarre.agarrando is False
    agarre.actualizar("puno", (0.5, 0.5))
    assert agarre.agarrando is True


def test_la_ventana_agarrada_sigue_a_la_mano():
    ventana = VentanaFalsa()
    agarre = Agarre(PANTALLA, CHICO, lambda: ventana, sensibilidad=1.0)
    confirmar_puno(agarre)                           # ancla en (100, 100)
    for _ in range(30):
        agarre.actualizar("puno", (0.6, 0.55))       # la mano se queda ahí: la ventana llega
    assert ventana.movimientos[-1] == approx((200.0, 150.0))


def test_la_ventana_arranca_suave_y_frena():
    ventana = VentanaFalsa()
    agarre = Agarre(PANTALLA, CHICO, lambda: ventana, sensibilidad=1.0)
    confirmar_puno(agarre)
    for _ in range(2):
        agarre.actualizar("puno", (0.6, 0.55))       # objetivo: (200, 150)
    primero = ventana.movimientos[0]
    assert primero == approx((100 + 100 * ANIMACION, 100 + 50 * ANIMACION), abs=0.5)
    assert primero != approx((200.0, 150.0), abs=5)  # el primer cuadro no salta al objetivo


def test_el_temblor_de_la_mano_no_mueve_la_ventana():
    ventana = VentanaFalsa()
    agarre = Agarre(PANTALLA, CHICO, lambda: ventana, sensibilidad=1.0)
    confirmar_puno(agarre)
    for temblor in (0.003, -0.003, 0.002, -0.002, 0.004, -0.004):
        agarre.actualizar("puno", (0.5 + temblor, 0.5 - temblor))
    assert ventana.movimientos == []


def test_arrastre_filtra_un_salto_pero_alcanza_un_desplazamiento_de_cuatro_pixeles():
    ventana = VentanaFalsa()
    agarre = Agarre(PANTALLA, CHICO, lambda: ventana)
    confirmar_puno(agarre)
    for posicion in ((0.70, 0.30), (0.50, 0.50), (0.50, 0.50)):
        agarre.actualizar("puno", posicion)
    assert ventana.movimientos == []
    for _ in range(20):
        agarre.actualizar("puno", (0.504, 0.50))
    assert ventana.movimientos[-1] == approx((104, 100))


def test_agarre_usa_el_area_util_del_monitor_actual_para_achicar_arrastrar_y_hacer_zoom():
    ventana = VentanaFalsa(rect=(-550, 1500, 450, 450))
    ventana.manejador = 40
    principal = Monitor(1, (0, 0, 1000, 800), (0, 0, 1000, 760))
    secundario = Monitor(2, (-1000, 1000, 0, 1800), (-980, 1020, 0, 1750))
    agarre = Agarre(_area_trabajo_de_ventana, CHICO, lambda: ventana)
    with (patch("manos._monitores", return_value=[principal, secundario]),
          patch("manos._usuario") as usuario):
        usuario.return_value.MonitorFromWindow.return_value = secundario.manejador
        confirmar_puno(agarre)
        usuario.return_value.MonitorFromWindow.assert_called_once_with(40, 2)
    assert ventana.rect == (-550, 1500, 320, 240)
    for _ in range(30):
        agarre.actualizar("puno", (0.1, 0.1))
    assert ventana.rect[:2] == approx((-942, 1108))
    for _ in range(40):
        agarre.actualizar("puno", (0.8, 0.8), PINZA_ABIERTA)
        x, y, ancho, alto = ventana.rect
        assert -980 <= x <= -ancho
        assert 1020 <= y <= 1750 - alto


def test_ventana_respeta_el_borde_aun_si_la_aplicacion_impone_tamanio_minimo():
    ventana = Ventana.__new__(Ventana)
    ventana.rect = (1400, 700, 700, 500)
    posiciones = iter(((1680, 660, 500, 350), (1500, 550, 500, 350)))
    with (patch.object(ventana, "_rect", side_effect=posiciones),
          patch.object(ventana, "_colocar") as colocar):
        ventana.ubicar(1800, 750, 320, 240, area=(1000, 100, 2000, 900))
        assert colocar.call_args_list == [
            ((1680, 660, 320, 240), {}),
            ((1500, 550), {"extra": Ventana._NO_SIZE}),
        ]
    assert ventana.rect == (1500, 550, 500, 350)


def test_abrir_la_mano_restaura_la_ventana():
    ventana = VentanaFalsa()
    agarre = Agarre(PANTALLA, CHICO, lambda: ventana)
    confirmar_puno(agarre)
    for _ in range(2):
        agarre.actualizar("puno", (0.6, 0.5))
    for _ in range(Agarre.MARGEN_PERDIDAS + 1):
        agarre.actualizar("palma", (0.6, 0.5))
    assert agarre.agarrando is False
    assert ventana.restauraciones == 1
    agarre.actualizar("palma", (0.7, 0.5))           # ya suelta: no la toca más
    assert len(ventana.movimientos) == 1


def test_un_parpadeo_de_gesto_no_restaura_la_ventana():
    """Con el puño sostenido, un cuadro suelto en desconocido no la suelta:
    si no, la ventana parpadea entre pantalla completa y chica."""
    ventana = VentanaFalsa()
    agarre = Agarre(PANTALLA, CHICO, lambda: ventana)
    confirmar_puno(agarre)
    for _ in range(Agarre.MARGEN_PERDIDAS - 1):
        agarre.actualizar("desconocido", (0.5, 0.5))
    assert agarre.agarrando is True
    assert ventana.restauraciones == 0
    agarre.actualizar("puno", (0.5, 0.5))            # el puño vuelve: sigue agarrada
    assert agarre.agarrando is True
    assert ventana.restauraciones == 0


def test_un_parpadeo_del_detector_no_restaura_la_ventana():
    ventana = VentanaFalsa()
    agarre = Agarre(PANTALLA, CHICO, lambda: ventana)
    confirmar_puno(agarre)
    for _ in range(Agarre.MARGEN_PERDIDAS):
        agarre.actualizar(None, None)
    assert agarre.agarrando is True
    assert ventana.restauraciones == 0


def test_demasiados_cuadros_sin_mano_restauran_la_ventana():
    ventana = VentanaFalsa()
    agarre = Agarre(PANTALLA, CHICO, lambda: ventana)
    confirmar_puno(agarre)
    for _ in range(Agarre.MARGEN_PERDIDAS + 1):
        agarre.actualizar(None, None)
    assert agarre.agarrando is False
    assert ventana.restauraciones == 1


def test_sin_ventana_en_primer_plano_no_agarra_nada():
    agarre = Agarre(PANTALLA, CHICO, lambda: None)
    for _ in range(10):
        agarre.actualizar("puno", (0.5, 0.5))
    assert agarre.agarrando is False


def test_al_soltar_y_volver_a_agarrar_toma_la_ventana_que_este_en_primer_plano():
    primera, segunda = VentanaFalsa(), VentanaFalsa(rect=(10, 20, 500, 400))
    actual = [primera]
    agarre = Agarre(PANTALLA, CHICO, lambda: actual[0])
    confirmar_puno(agarre)
    for _ in range(Agarre.MARGEN_PERDIDAS + 1):
        agarre.actualizar("palma", (0.5, 0.5))
    actual[0] = segunda
    confirmar_puno(agarre)
    assert primera.restauraciones == 1
    assert segunda.achiques == [(320, 240)]


def test_soltar_a_mano_restaura_aunque_el_gesto_no_haya_cambiado():
    ventana = VentanaFalsa()
    agarre = Agarre(PANTALLA, CHICO, lambda: ventana)
    confirmar_puno(agarre)
    agarre.soltar()                                   # al salir con Ctrl+C
    assert agarre.agarrando is False
    assert ventana.restauraciones == 1


# --- zoom con la pinza de la otra mano ---


def test_la_pinza_se_mide_con_la_mano():
    assert apertura_pinza(mano(pulgar=True, indice=True)) > apertura_pinza(mano())


def test_factor_zoom_va_del_minimo_al_maximo():
    assert factor_zoom(PINZA_CERRADA) == approx(ZOOM_MINIMO)
    assert factor_zoom(PINZA_ABIERTA) == approx(ZOOM_MAXIMO)
    assert factor_zoom(0.0) == approx(ZOOM_MINIMO)    # más cerrada que el mínimo: no baja más
    assert factor_zoom(9.0) == approx(ZOOM_MAXIMO)


def test_la_pinza_de_la_otra_mano_agranda_la_ventana_de_a_poco():
    ventana = VentanaFalsa()
    agarre = Agarre(PANTALLA, CHICO, lambda: ventana, sensibilidad=1.0)
    confirmar_puno(agarre)
    agarre.actualizar("puno", (0.5, 0.5), pinza=PINZA_ABIERTA)   # objetivo 3x = (960, 720)
    primero = ventana.tamanios[-1]
    assert 320 < primero[0] < 960                     # creció, pero no saltó al máximo
    for _ in range(40):
        agarre.actualizar("puno", (0.5, 0.5), pinza=PINZA_ABIERTA)
    assert ventana.tamanios[-1] == approx((960.0, 720.0), abs=1.0)


def test_la_pinza_cerrada_achica_la_ventana():
    ventana = VentanaFalsa()
    agarre = Agarre(PANTALLA, CHICO, lambda: ventana, sensibilidad=1.0)
    confirmar_puno(agarre)
    for _ in range(40):
        agarre.actualizar("puno", (0.5, 0.5), pinza=PINZA_CERRADA)
    assert ventana.tamanios[-1] == approx((160.0, 120.0), abs=1.0)


def test_sin_pinza_el_tamanio_queda_como_esta():
    ventana = VentanaFalsa()
    agarre = Agarre(PANTALLA, CHICO, lambda: ventana, sensibilidad=1.0)
    confirmar_puno(agarre)
    for _ in range(10):
        agarre.actualizar("puno", (0.6, 0.5))
    assert all(t == approx(CHICO) for t in ventana.tamanios)


def test_direccion_del_deslizamiento_respeta_la_imagen_espejada():
    for centro, direccion in (((0.66, 0.50), "derecha"), ((0.34, 0.50), "izquierda"),
                              ((0.50, 0.34), "arriba"), ((0.50, 0.66), "abajo")):
        gesto = Deslizamiento()
        assert gesto.actualizar((0.50, 0.50), 0.0) is None
        assert gesto.actualizar((0.51, 0.50), 0.14) is None
        assert gesto.actualizar(centro, 0.22) == direccion
        assert gesto.actualizar(centro, 0.30) is None


def test_deslizamiento_espera_palma_estable_e_ignora_diagonales_y_movimiento_lento():
    gesto = Deslizamiento()
    assert gesto.actualizar((0.50, 0.50), 0.00) is None
    assert gesto.actualizar((0.66, 0.50), 0.05) is None
    assert gesto.actualizar((0.66, 0.50), 0.20) is None
    assert gesto.actualizar((0.81, 0.65), 0.30) is None
    assert gesto.actualizar((0.81, 0.50), 0.90) is None


def test_deslizamiento_exige_retirar_la_palma_antes_de_repetir():
    gesto = Deslizamiento()
    gesto.actualizar((0.50, 0.50), 0.00)
    assert gesto.actualizar((0.66, 0.50), 0.15) == "derecha"
    gesto.actualizar(None, 0.20)
    gesto.actualizar((0.50, 0.50), 0.23)
    assert gesto.actualizar((0.66, 0.50), 0.40) is None
    gesto.actualizar(None, 0.60)
    gesto.actualizar((0.50, 0.50), 0.65)
    assert gesto.actualizar((0.66, 0.50), 0.80) == "derecha"


PAZ_DOBLE = (
    ManoDetectada("paz", (0.35, 0.50), 0.8),
    ManoDetectada("paz", (0.65, 0.50), 0.8),
)


def test_doble_paz_pausa_una_vez_suelta_y_bloquea_las_acciones_hasta_reanudar():
    ventana = VentanaFalsa()
    agarre = Agarre(PANTALLA, CHICO, lambda: ventana)
    traslados = []
    control = ControlGestos(agarre, traslados.append)
    puno = ManoDetectada("puno", (0.50, 0.50), 0.1)
    paz = PAZ_DOBLE[0]
    palma = ManoDetectada("palma", (0.50, 0.50), 0.9)
    corrida = ManoDetectada("palma", (0.66, 0.50), 0.9)

    for cuadro in range(12):
        control.actualizar([puno, paz], cuadro / 10)
    assert control.activo and agarre.agarrando
    for instante in (1.25, 1.5, 1.75, 2.0):
        control.actualizar(PAZ_DOBLE, instante)
    assert control.activo and agarre.agarrando
    control.actualizar(PAZ_DOBLE, 2.25)
    assert not control.activo and not agarre.agarrando
    assert ventana.restauraciones == 1

    control.actualizar([paz], 2.3)  # una pérdida momentánea no rearma el gesto
    for cuadro in range(24, 36):
        control.actualizar(PAZ_DOBLE, cuadro / 10)
    assert not control.activo
    for cuadro in range(36, 49):
        control.actualizar([paz], cuadro / 10)
    assert not control.activo
    control.actualizar([palma], 4.9)
    control.actualizar([palma], 5.05)
    control.actualizar([corrida], 5.10)
    for cuadro in range(52, 56):
        control.actualizar([puno], cuadro / 10)
    assert traslados == []
    assert len(ventana.achiques) == 1

    for cuadro in range(60, 71):
        control.actualizar(PAZ_DOBLE, cuadro / 10)
    assert control.activo
    control.actualizar([palma], 7.1)
    control.actualizar([palma], 7.25)
    control.actualizar([corrida], 7.3)
    assert traslados == ["derecha"]


def test_doble_paz_reinicia_el_segundo_si_falta_una_mano_o_se_corta_la_camara():
    control = ControlGestos(Agarre(PANTALLA, CHICO, lambda: None), lambda _: None)
    for cuadro in range(9):
        control.actualizar(PAZ_DOBLE, cuadro / 10)
    control.actualizar(PAZ_DOBLE[:1], 0.9)
    for cuadro in range(10, 16):
        control.actualizar(PAZ_DOBLE, cuadro / 10)
    assert control.activo
    control.actualizar(PAZ_DOBLE, 2.1)
    assert control.activo
    for cuadro in range(22, 32):
        control.actualizar(PAZ_DOBLE, cuadro / 10)
    assert not control.activo


def test_abrir_el_puno_en_movimiento_suelta_la_ventana_sin_trasladarla():
    ventana = VentanaFalsa()
    agarre = Agarre(PANTALLA, CHICO, lambda: ventana)
    traslados = []
    control = ControlGestos(agarre, traslados.append)
    for cuadro in range(agarre.CUADROS_PUNO):
        control.actualizar([ManoDetectada("puno", (0.50, 0.50), 0.1)], cuadro / 30)
    for cuadro in range(10):
        centro = (0.50 + cuadro * 0.03, 0.50)
        control.actualizar([ManoDetectada("palma", centro, 0.9)], (cuadro + 4) / 30)
    assert ventana.restauraciones == 1
    assert traslados == []


def test_vecinos_en_las_cuatro_direcciones_con_coordenadas_negativas():
    origen = Monitor(1, (0, 0, 1000, 800), (0, 0, 1000, 760))
    izquierda = Monitor(2, (-800, 100, 0, 700), (-800, 100, 0, 660))
    derecha = Monitor(3, (1000, 300, 1600, 900), (1000, 300, 1600, 860))
    arriba = Monitor(4, (30, -600, 900, 0), (30, -600, 900, -40))
    abajo = Monitor(5, (0, 800, 1000, 1600), (0, 800, 1000, 1560))
    monitores = [derecha, arriba, origen, abajo, izquierda]
    for direccion, destino in (("izquierda", izquierda), ("derecha", derecha),
                               ("arriba", arriba), ("abajo", abajo)):
        assert monitor_vecino(origen, monitores, direccion) == destino
    assert monitor_vecino(derecha, monitores, "derecha") is None


def test_vecino_del_mismo_lado_depende_de_la_altura_de_la_ventana():
    origen = Monitor(1, (0, 0, 1000, 800), (0, 0, 1000, 800))
    superior = Monitor(2, (1001, -200, 1500, 400), (1001, -200, 1500, 400))
    inferior = Monitor(3, (1000, 400, 1500, 1000), (1000, 400, 1500, 1000))
    monitores = [inferior, superior]
    assert monitor_vecino(origen, monitores, "derecha", (200, 100, 400, 400)) == superior
    assert monitor_vecino(origen, monitores, "derecha", (200, 450, 400, 300)) == inferior


def test_rect_del_destino_respeta_el_area_util_y_posicion_relativa():
    origen = (0, 0, 1000, 760)
    destino = (-800, 40, 0, 640)
    assert rect_en_monitor((300, 280, 400, 200), origen, destino) == (-600, 240, 400, 200)
    assert rect_en_monitor((0, 0, 900, 700), origen, destino) == (-800, 40, 800, 600)


def test_traslado_maximizado_se_mueve_antes_de_recuperar_la_maximizacion():
    origen = Monitor(1, (0, 0, 1000, 800), (0, 0, 1000, 760))
    destino = Monitor(2, (1000, 0, 1800, 600), (1000, 0, 1800, 600))
    ventana = Ventana.__new__(Ventana)
    ventana.manejador = 40
    ventana.maximizada = True
    ventana.rect = (0, 0, 1000, 760)
    ventana._rect = lambda: (300, 280, 400, 200)
    with (patch("manos.ventana_en_primer_plano", return_value=ventana),
          patch("manos._monitores", return_value=[destino, origen]),
          patch("manos._usuario") as usuario):
        usuario.return_value.MonitorFromWindow.return_value = origen.manejador
        usuario.return_value.SetWindowPos.return_value = True
        assert trasladar_ventana_en_primer_plano("derecha")
        operaciones = usuario.return_value.method_calls
        assert operaciones == [
            ("MonitorFromWindow", (40, 2), {}),
            ("ShowWindow", (40, SW_RESTORE), {}),
            ("SetWindowPos", (40, 0, 1200, 200, 400, 200, Ventana._NO_ZORDER), {}),
            ("ShowWindow", (40, SW_MAXIMIZE), {}),
        ]
        assert not trasladar_ventana_en_primer_plano("izquierda")
        assert usuario.return_value.ShowWindow.call_count == 2


class SelectorFalso:
    def __init__(self):
        self.abierto = False
        self.acciones = []

    def alternar(self):
        self.abierto = not self.abierto
        self.acciones.append("abrir" if self.abierto else "cancelar")

    def apuntar(self, punta_indice, _ahora):
        if punta_indice is not None:
            self.acciones.append(punta_indice)

    def confirmar(self):
        self.acciones.append("confirmar")
        self.abierto = False

    def cerrar(self):
        if self.abierto:
            self.acciones.append("cerrar")
        self.abierto = False


def test_ok_abre_una_vez_indice_elige_y_pulgar_confirma_sin_trasladar():
    selector = SelectorFalso()
    ventana = VentanaFalsa()
    traslados = []
    control = ControlGestos(Agarre(PANTALLA, CHICO, lambda: ventana), traslados.append, selector)
    ok = ManoDetectada("ok", (0.50, 0.50), 0.1)
    palma = ManoDetectada("palma", (0.50, 0.50), 1.0)
    corrida = ManoDetectada("palma", (0.66, 0.50), 1.0)
    indice = ManoDetectada("señalar", (0.40, 0.30), 0.6, (0.67, 0.45))
    pulgar = ManoDetectada("pulgar arriba", (0.50, 0.50), 1.0)
    for cuadro in range(5):
        control.actualizar([ok], cuadro / 10)
    assert not selector.abierto
    for cuadro in range(5, 14):
        control.actualizar([ok], cuadro / 10)
    assert selector.abierto and selector.acciones == ["abrir"]
    control.actualizar([palma], 1.4)
    control.actualizar([palma], 1.55)
    control.actualizar([corrida], 1.6)
    assert selector.acciones == ["abrir"]
    control.actualizar([indice], 1.7)
    assert selector.acciones == ["abrir", indice.punta_indice]
    for cuadro in range(18, 24):
        control.actualizar([pulgar], cuadro / 10)
    assert selector.acciones == ["abrir", indice.punta_indice, "confirmar"]
    assert not selector.abierto
    assert traslados == [] and ventana.achiques == []


def test_ok_con_una_ventana_agarrada_hace_zoom_y_doble_paz_cierra_el_selector():
    selector = SelectorFalso()
    ventana = VentanaFalsa()
    agarre = Agarre(PANTALLA, CHICO, lambda: ventana)
    control = ControlGestos(agarre, lambda _: None, selector)
    ok = ManoDetectada("ok", (0.50, 0.50), PINZA_ABIERTA)
    puno = ManoDetectada("puno", (0.50, 0.50), 0.1)
    for cuadro in range(10):
        control.actualizar([puno, ok], cuadro / 10)
    assert agarre.agarrando and ventana.tamanios and not selector.abierto
    for cuadro in range(10, 23):
        control.actualizar([ok], cuadro / 10)
    assert selector.abierto and not agarre.agarrando
    for cuadro in range(23, 35):
        control.actualizar(PAZ_DOBLE, cuadro / 10)
    assert selector.acciones == ["abrir", "cerrar"]
    assert not control.activo
    for cuadro in range(35, 44):
        control.actualizar([ok], cuadro / 10)
    assert not selector.abierto


def test_repetir_ok_cancela_el_selector_sin_confirmar_ninguna_ventana():
    selector = SelectorFalso()
    control = ControlGestos(Agarre(PANTALLA, CHICO, lambda: None), lambda _: None, selector)
    ok = ManoDetectada("ok", (0.50, 0.50), 0.1)
    for cuadro in range(6):
        control.actualizar([ok], cuadro / 10)
    for cuadro in range(6, 9):
        control.actualizar([], cuadro / 10)
    for cuadro in range(9, 17):
        control.actualizar([ok], cuadro / 10)
    assert selector.acciones == ["abrir", "cancelar"]
    assert not selector.abierto


def test_activar_una_ventana_minimizada_solicita_restauracion_antes_del_foco():
    opcion = OpcionVentana(40, 123, "Editor", "DISPLAY2")
    with (patch("manos._usuario") as usuario,
          patch("manos._proceso_de_ventana", return_value=123)):
        usuario.return_value.IsIconic.return_value = True
        assert _activar_ventana(opcion)
        assert usuario.return_value.method_calls == [
            ("IsWindowVisible", (40,), {}), ("IsIconic", (40,), {}),
            ("ShowWindowAsync", (40, SW_RESTORE), {}), ("SetForegroundWindow", (40,), {}),
        ]


def interfaz_simulada(selector, ancho=720, alto=388):
    selector._raiz = Mock()
    selector._lienzo = Mock()
    selector._lienzo.winfo_width.return_value = ancho
    selector._lienzo.winfo_height.return_value = alto
    selector._fuente_tarjeta = Mock()
    selector._fuente_tarjeta.measure.side_effect = lambda texto: len(texto) * 7
    selector._fuente_grupo = Mock()
    selector._estado = Mock()
    selector._boton = Mock()


def centro_de_tarjeta_en_camara(selector, zona):
    izq, sup, der, inf = selector._zonas[zona]
    margen = selector.MARGEN_CAMARA
    ancho, alto = selector._lienzo.winfo_width(), selector._lienzo.winfo_height()
    return (margen + (1 - 2 * margen) * (izq + der) / (2 * (ancho - 1)),
            margen + (1 - 2 * margen) * (sup + inf) / (2 * (alto - 1)))


def test_selector_agrupa_y_conserva_la_tarjeta_al_retirar_el_indice():
    terminal = OpcionVentana(40, 123, "Terminal", "DISPLAY1")
    editor = OpcionVentana(41, 456, "Editor", "DISPLAY2")
    navegador = OpcionVentana(42, 789, "Navegador", "DISPLAY1")
    activadas = []
    selector = SelectorVentanas(lambda: [terminal, editor, navegador], lambda: 12,
                                 lambda opcion: activadas.append(opcion) or True, lambda *_: 99)
    interfaz_simulada(selector)
    selector.abrir()
    assert list(selector._zonas) == [0, 2, 1]
    assert selector._zonas[0][1] == selector._zonas[2][1] < selector._zonas[1][1]
    selector.confirmar()
    assert activadas == []
    selector.apuntar(centro_de_tarjeta_en_camara(selector, 0), 0.0)
    selector.apuntar(None, 0.15)
    assert selector._seleccion is None
    editor_en_camara = centro_de_tarjeta_en_camara(selector, 1)
    selector.apuntar(editor_en_camara, 0.2)
    selector.apuntar(editor_en_camara, 0.37)
    assert selector._seleccion is None
    selector.apuntar(editor_en_camara, 0.48)
    assert selector._seleccion == 1
    selector.apuntar(None, 0.51)
    assert selector._puntero is None
    assert selector._seleccion == 1
    selector.confirmar()
    assert activadas == [editor]


def test_selector_pasa_una_pagina_por_cada_vez_que_se_apunta_al_control():
    opciones = [OpcionVentana(i, 123, f"Ventana {i}", "DISPLAY2") for i in range(12)]
    selector = SelectorVentanas(lambda: opciones, lambda: None, lambda _: True, lambda *_: 99)
    interfaz_simulada(selector, ancho=400, alto=250)
    selector.abrir()
    assert len(selector._paginas) == 3
    siguiente = centro_de_tarjeta_en_camara(selector, "siguiente")
    for instante in (0.0, 0.2, 0.5, 0.7, 1.0, 1.2):
        selector.apuntar(siguiente, instante)
    assert selector._pagina == 1
    selector.apuntar(None, 1.25)
    for instante in (1.3, 1.5, 1.8):
        selector.apuntar(siguiente, instante)
    assert selector._pagina == 2
    assert "siguiente" not in selector._zonas


def test_selector_espera_el_foco_real_y_conserva_la_seleccion_si_windows_lo_impide():
    opcion = OpcionVentana(40, 123, "Editor", "DISPLAY2")
    foco = 12
    selector = SelectorVentanas(lambda: [opcion], lambda: foco, lambda _: True, lambda *_: 99)
    interfaz_simulada(selector)
    selector.abrir()
    selector._elegir(0)
    with patch("selector_ventanas.monotonic", return_value=10.0):
        selector.confirmar()
    assert selector.abierto and selector._pendiente is not None
    with patch("selector_ventanas.monotonic", return_value=10.5):
        selector.procesar_eventos()
    assert selector.abierto and selector._pendiente is None
    assert "haz clic en Activar" in selector._estado.set.call_args.args[0]
    assert selector._seleccion == 0
    foco = opcion.manejador
    selector.confirmar()
    assert not selector.abierto
