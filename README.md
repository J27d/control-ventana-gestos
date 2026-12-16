# Gestos con la mano

Corre en la consola, sin ventana de cámara. Reconoce cinco gestos frente a la
cámara y actúa sobre la ventana que esté en primer plano. Con el puño puedes
arrastrarla y con la palma puedes enviarla a otro monitor. El gesto de paz con
ambas manos pausa o reanuda el control.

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
| `palma` | los cuatro dedos largos extendidos. Úsala para cambiar de monitor |
| `paz` | índice y medio extendidos, anular y meñique doblados. Con una mano y los dedos juntos en horizontal desplaza la ventana activa. Con ambas manos durante un segundo pausa o reanuda |
| `pulgar arriba` | solo el pulgar extendido, apuntando hacia arriba. Confirma la ventana elegida |
| `ok` | pulgar e índice tocándose, índice doblado, los otros tres arriba. Sostenlo medio segundo para abrir o cerrar el selector |
| `señalar` | índice extendido, medio, anular y meñique doblados. Mueve el cursor del selector o del escritorio |
| `desconocido` | cualquier otra postura |

El estado de los dedos se calcula con los ángulos y las distancias entre sus
articulaciones 3D. El puntero y el arrastre usan la proyección de la mano en
la imagen de la cámara.

## Elegir otra ventana

Con el control activo y la ventana suelta, muestra solo la mano haciendo **OK**
durante medio segundo. El selector muestra tarjetas con los títulos de las
ventanas agrupadas por monitor.

1. Extiende el **índice** y muévelo delante de la cámara para guiar el cursor
   del selector. Mantén el cursor sobre una tarjeta un cuarto de segundo para
   seleccionarla. Si hay más páginas, apunta un instante a **Anterior** o
   **Siguiente**.
2. Cambia al **pulgar arriba** para darle el foco a la ventana resaltada.
   La tarjeta conserva la selección cuando dejas de señalar. También puedes
   elegir una tarjeta con el ratón y hacer clic en **Activar**.
3. Para cerrar el selector sin cambiar de ventana, vuelve a mantener **OK**
   medio segundo o pulsa **Esc**.

Al confirmar, el selector se cierra cuando Windows da el foco a la ventana.
Si Windows impide el cambio, la opción queda visible y puedes pulsar
**Activar**. Una vez enfocada, la ventana queda disponible para el puño y
para el traslado entre pantallas.

## Apuntar y hacer clic

1. Fuera del selector, muestra una sola mano con el **índice extendido**
   durante medio segundo. El puntero flotante aparece en el monitor de la
   ventana activa. Mueve el índice para apuntar y espera el **aro verde**,
   que indica que la posición quedó fijada.
2. Para hacer clic, cambia a **pulgar arriba** y mantenlo unos 300 ms. Se
   hace un solo clic en la posición fijada. Para otro clic, vuelve a apuntar.
   El pulgar arriba del selector activa la ventana elegida. El clic de
   escritorio requiere una nueva posición fijada.
Para pasar a un monitor vecino, mantén el puntero un instante sobre el tramo
de borde compartido y lleva el índice hacia el centro al entrar en la nueva
pantalla. Para volver al selector, al puño o a la palma que traslada ventanas,
saca la mano del encuadre un instante.

## Desplazarse en la ventana activa

Fuera del selector y con la ventana suelta, junta el **índice y el medio**
de una mano y oriéntalos hacia un lado, en horizontal. Mantén la postura
unos 350 ms. El aro naranja aparece en la posición del ratón si está dentro
del contenido de la ventana activa. Si está fuera, aparece en el centro del
contenido cuando ese punto está visible. También puedes apuntar primero con
el índice si quieres desplazar un panel concreto de esa ventana.

La altura de la mano cuando aparece el aro se toma como centro. Mantén los
dedos en horizontal y baja la mano para subir en la página, o súbela para
bajar, como al arrastrar el contenido en una pantalla táctil. Cuanto más te
alejes del centro, mayor será la velocidad. Vuelve al centro o dobla los dedos
para detenerte. Si aparece una segunda mano, el scroll se detiene de inmediato.
Si la cámara pierde la postura brevemente, puedes retomarla desde el mismo
centro.

## Pasar la ventana a otro monitor

Pon la ventana en primer plano, muestra la palma abierta y mantenla quieta un
instante. Después, deslízala con un movimiento corto hacia la derecha, la
izquierda, arriba o abajo. Se usa la disposición de pantallas configurada en
Windows, tomando como punto de partida el monitor de esa ventana. Si hay dos
monitores en la misma dirección, se prioriza el que está alineado con la
ventana. Si en esa dirección no hay destino, la ventana se queda donde está.

La ventana conserva una posición relativa dentro del área útil del monitor
de destino y, si estaba maximizada, vuelve a maximizarse allí. Baja o cierra
la palma antes de hacer otro traslado.

## Pausar y reanudar

Mantén el gesto de paz con ambas manos a la vez durante un segundo. El tiempo
empieza a contar cuando se detectan los dos gestos en el mismo cuadro. Si uno
desaparece antes de completar el segundo, el conteo vuelve a empezar.

La consola muestra si el control está activo o pausado. Al pausar, la ventana
que estuvieras agarrando se restaura. La cámara sigue disponible para detectar
el gesto de reanudación. Baja al menos una mano brevemente antes de repetirlo.

## Agarrar la ventana en primer plano

Para mover una ventana, se la pone en primer plano y se cierra el puño:

- el puño tiene que estar cerrado de verdad —cada punta bien cerca de la
  muñeca— y sostenerse `CUADROS_PUNO` = 4 cuadros (~130 ms) antes de agarrar:
  mientras la mano se va cerrando no pasa nada;
- la ventana se achica a 320×240 dentro del monitor donde estaba al cerrar
  el puño;
- mover la mano por el cuadro de la cámara la arrastra por el área útil de
  ese monitor, respetando sus bordes y la barra de tareas;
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
diagonal en pantalla. Se usa la mediana de los últimos tres cuadros para
descartar un salto aislado. La ventana termina en la posición calculada una
vez que se estabiliza la mano.

| Constante | Valor | Qué hace |
| --- | --- | --- |
| `SENSIBILIDAD` | 1.0 | recorrido de ventana por recorrido de mano. Un valor mayor recorre más pantalla |
| `ANIMACION` | 0.35 | fracción del camino que falta por cuadro: arranca rápido y frena solo |
| `ZONA_MUERTA` | 0.0035 | desplazamiento de la mano por debajo del cual se conserva el último objetivo, medido en anchos de cámara |

## Tests

    .venv/Scripts/python -m pip install pytest
    .venv/Scripts/python -m pytest -q

Los tests cubren el clasificador, la pausa, el deslizamiento, el selector y el
puntero con manos sintéticas. También prueban el agarre, el traslado, la
confirmación del foco y los eventos de ratón con ventanas simuladas.

## Lo que esto no hace

- No identifica personas ni biometría.
- No detecta los dedos cruzados ni la orientación salvo en `pulgar arriba`.
- No agarra ventanas elevadas (las de administrador) ni la consola propia.
- No hay ventana de previsualización de la cámara: la consola dice el gesto.
