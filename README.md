# Gestos con la mano

Corre en la consola, sin ventana de cámara. Reconoce cinco gestos frente a la
cámara y actúa sobre la ventana que esté en primer plano: cerrar el puño la
agarra, la achica y la mueve con la mano; abrir la mano la restaura.

    mediapipe -> 21 puntos -> ~5 reglas -> etiqueta -> ventana del escritorio

No entrena nada, no tiene dataset propio, no necesita GPU.

## Puesta en marcha

    python -m venv .venv
    .venv/Scripts/python -m pip install -r requirements.txt
    .venv/Scripts/python manos.py

La primera vez baja `hand_landmarker.task` (el único recurso externo, ~8 MB)
junto a `manos.py`. Se cierra con `Ctrl+C`.

## Gestos

| Etiqueta | Regla |
| --- | --- |
| `puno` | ningún dedo extendido; además agarra la ventana |
| `palma` | 4 o 5 dedos extendidos |
| `paz` | índice y mayor extendidos, anular y meñique no |
| `pulgar arriba` | solo el pulgar extendido, apuntando hacia arriba |
| `ok` | pulgar e índice tocándose, índice doblado, los otros tres arriba |
| `desconocido` | cualquier otra cosa (por ejemplo, señalar) |

Un dedo está extendido cuando su punta queda más lejos de la muñeca que su
articulación media. El pulgar se mide contra el nudillo del meñique. Todo se
mide en píxeles: las coordenadas normalizadas de mediapipe deforman las
distancias en cuadros que no son cuadrados.

## Agarrar la ventana en primer plano

Para mover una ventana, se la pone en primer plano y se cierra el puño:

- el puño tiene que estar cerrado de verdad —cada punta bien cerca de la
  muñeca— y sostenerse `CUADROS_PUNO` = 4 cuadros (~130 ms) antes de agarrar:
  mientras la mano se va cerrando no pasa nada;
- la ventana se achica a 320×240 y queda agarrada donde estaba;
- mover la mano por el cuadro de la cámara la lleva por la pantalla, sin
  saltarse los bordes;
- al abrir la mano vuelve a su tamaño y posición originales (o maximizada, si lo
  estaba).

Un parpadeo no la suelta: cualquier cuadro sin puño —un gesto que parpadea a
`desconocido`, la mano que se abre o que sale del cuadro— se cuenta, y sólo
se suelta si falta el puño más de 5 cuadros seguidos (`MARGEN_PERDIDAS`).
La consola no se agarra, ni el escritorio ni la barra de tareas. La etiqueta
del gesto activo se imprime en la consola cuando cambia.

### Zoom con la otra mano

Con la ventana agarrada, la otra mano hace de pinza:

- pulgar e índice bien separados → la ventana crece hasta 3 veces (960×720);
- pulgar e índice juntos → se achica hasta la mitad (160×120);
- sin la otra mano a la vista → queda del tamaño que tiene.

El tamaño sigue la apertura de la pinza, pero animado con la misma
`ANIMACION` del movimiento: cambia gradualmente en vez de saltar. La abertura se
mide en unidades de la propia mano (distancia pulgar-índice / muñeca-nudillo):
`PINZA_CERRADA` = 0.3 y `PINZA_ABIERTA` = 1.5 marcan el mínimo y el máximo.

### Tacto del movimiento

La mano se mide en anchos de cámara — (x/ancho, y/ancho), no (x/ancho, y/alto) —
así los dos ejes comparten unidad y una diagonal de la mano sigue siendo
diagonal en pantalla. Además:

| Constante | Valor | Qué hace |
| --- | --- | --- |
| `SENSIBILIDAD` | 1.4 | recorrido de ventana por recorrido de mano; más grande, más sensible |
| `ANIMACION` | 0.35 | fracción del camino que falta por cuadro: arranca rápido y frena solo |
| `ZONA_MUERTA` | 6 px | por debajo de eso es temblor de la mano y la ventana no se mueve |

## Tests

    .venv/Scripts/python -m pip install pytest
    .venv/Scripts/python -m pytest -q test_manos.py

Los tests fijan las reglas geométricas con manos sintéticas y el ciclo de
agarre con una ventana falsa.

## Lo que esto no hace

- No identifica personas ni biometría.
- No detecta los dedos cruzados ni la orientación salvo en `pulgar arriba`.
- No agarra ventanas elevadas (las de administrador) ni la consola propia.
- No hay ventana de previsualización de la cámara: la consola dice el gesto.
