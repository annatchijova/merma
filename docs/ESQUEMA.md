# Esquema de eventos

Borrador para revisar. Nada de esto está implementado todavía.

Todo entra como evento encadenado. Nada se edita ni se borra: corregir es
agregar un evento nuevo que apunta al anterior. El vocabulario es cerrado y el
verificador independiente lo valida, porque un resumen estadístico sobre
categorías libres no es verificable por un tercero.

## Los tres tiempos, y por qué son tres

| Campo | Qué es | Quién lo controla |
|---|---|---|
| `ocurrido_el` | fecha y hora declaradas del hecho | la titular |
| `registrado_el` | reloj de la cadena al recibir | el servidor |
| `fuente_del_dato` | cómo se conoce la fecha | declarado |

`fuente_del_dato` ∈ `comprobante` · `mensaje` · `agenda` · `memoria`

La cadena prueba **cuándo se registró**, nunca cuándo ocurrió. Para un hecho
del 13 de noviembre cargado en diciembre, lo que sostiene la fecha es el
comprobante del taxi o el mensaje de invitación, no el hash. El esquema lo dice
en vez de dejar que se confunda.

`retrospectivo` es derivado, no declarado: verdadero cuando hay distancia
material entre `ocurrido_el` y `registrado_el`, con los días a la vista.

## Carga retrospectiva

Todo lo del 13/11 hasta hoy entra en una sola sesión, con el mismo
`registrado_el`. Un racimo de entradas selladas en la misma hora es, visto de
afuera, exactamente la forma de una fabricación. La respuesta no es
disimularlo: es declararlo.

- `carga_retrospectiva.abierta` — período que cubre, fuentes con que se
  reconstruye, motivo.
- `carga_retrospectiva.cerrada` — cantidad de eventos cargados.

Las entradas de ese bloque quedan dentro del par. El racimo deja de ser una
anomalía y pasa a ser un acto acotado y fechado.

## Atribución

`atribucion` ∈ `transporte` · `miedo` · `salud` · `dinero` · `otro` ·
`indeterminado`
`confianza` ∈ `documentada` · `estimada`

`indeterminado` es el valor por defecto y nunca se infiere. El sistema no
completa una atribución que la titular no eligió.

Esto existe para que el informe pueda decir *"de 40 eventos, 12 atribuibles a
transporte, 23 a miedo, 5 indeterminados"*. Un registro que se autolimita
resiste el contrainterrogatorio; uno que atribuye todo a la medida se cae con
una sola pregunta.

## Eventos

**`medida.configurada`** — centro, radio en metros enteros (500 por defecto),
`vigencia_desde`, `vigencia_hasta`, referencia a la resolución. Sin ventana
temporal, un hecho podría quedar atribuido a una medida que ese día no regía.

**`medida.analisis_registrado`** — salida sellada de `lineas_en_radio`: qué
líneas tienen traza dentro del radio, distancia mínima, tramo interior, y el
SHA-256 y la vigencia declarada de cada fuente. Es un artefacto **independiente
de la titular**: describe geometría publicada, no su conducta. Por eso va una
vez y vale para todos los eventos, en lugar de registrar proximidad viaje por
viaje, que sería fabricar el registro de los propios acercamientos.

**`viaje.registrado`** — hora, medio, línea, interno, destino, foto opcional.

**`evento_perdido.registrado`** — qué era, cuándo, dónde, atribución, y
`testigo` opcional: quién puede confirmarlo. Un no-evento no deja rastro
propio pero deja testigo, y ése es el elemento más fuerte que tiene.

Cuando la atribución es `transporte`, el sistema cruza el destino contra las
mismas trazas y deja asentado cuántas de las líneas que servían ese destino
entran en el radio. **Si el cruce no da** —si había una línea limpia— lo dice,
y la atribución honesta pasa a ser otra. El dato se computa, no se declara.

**`gasto.registrado`** — monto como texto decimal (nunca float), moneda,
concepto, `pagado_por` (la titular o un tercero nombrado), comprobante
hasheado si lo hay. El gasto de un tercero se registra como tal: es
cuantificable, lo corrobora quien pagó, y no expone a que discutan de quién
era la plata.

**`periodo.cerrado`** — parte negativo: "en este período no hubo nada que
registrar", firmado y fechado. Sin esto, un día sin entradas es indistinguible
de un día no cargado, y la serie entera queda expuesta a *"registró los días
que le convenían"*. Convierte el silencio en una afirmación positiva.

**`registro.corregido`** / **`registro.retirado`** — con motivo. La historia
completa queda.

## Lo que el sistema no hace

- No decide si lo declarado es verdad. Prueba integridad y momento de
  registro; los hechos los juzga quien lee.
- No deduce ubicación del GPS ni del EXIF. El lugar declarado es el dato
  principal; lo del dispositivo se guarda crudo, marcado no verificado, y si
  difiere se muestra como discrepancia sin elegir.
- No convierte metros en segundos: eso exige una velocidad comercial, que es
  un supuesto.
- No genera ningún evento por su cuenta. Eventos perdidos y gastos existen
  solo si la titular los carga, uno por uno.
