"""Tests del clasificador geométrico y del agarre de ventanas de manos.py.

Las reglas y el estado del agarre son puros: se fijan aquí con manos sintéticas
(en coordenadas de imagen, x a la derecha, y hacia abajo, muñeca en 0.50, 0.90)
y con una ventana falsa que anota lo que le hacen.
"""

from pytest import approx

from manos import (
    ANIMACION, PINZA_ABIERTA, PINZA_CERRADA, ZONA_MUERTA, ZOOM_MAXIMO, ZOOM_MINIMO,
    Agarre, apertura_pinza, centro_palma, clasificar, dedos_extendidos, factor_zoom,
    posicion_ventana,
)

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


def test_senalar_es_desconocido():
    assert clasificar(mano(indice=True)) == "desconocido"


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

    def achicar(self, ancho, alto):
        self.achiques.append((ancho, alto))
        self.rect = (self.rect[0], self.rect[1], ancho, alto)

    def ubicar(self, x, y, ancho, alto):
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
    assert ventana.movimientos[-1] == approx((200.0, 150.0), abs=ZONA_MUERTA)


def test_la_ventana_arranca_suave_y_frena():
    ventana = VentanaFalsa()
    agarre = Agarre(PANTALLA, CHICO, lambda: ventana, sensibilidad=1.0)
    confirmar_puno(agarre)
    agarre.actualizar("puno", (0.6, 0.55))           # objetivo: (200, 150)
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


def test_abrir_la_mano_restaura_la_ventana():
    ventana = VentanaFalsa()
    agarre = Agarre(PANTALLA, CHICO, lambda: ventana)
    confirmar_puno(agarre)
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
