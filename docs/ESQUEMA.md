# Esquema de eventos

Implementado y con pruebas, salvo donde se indique. Los nombres son los
identificadores reales del código.

Todo entra como evento encadenado. Nada se edita ni se borra: corregir es
agregar un evento nuevo que apunta al anterior. El vocabulario es cerrado y el
verificador independiente lo valida, porque un resumen estadístico sobre
categorías libres no es verificable por un tercero.

## Los tres tiempos, y por qué son tres

| Campo | Qué es | Quién lo controla |
|---|---|---|
| `planned_at` / `spent_at` | fecha y hora declaradas del hecho | la titular |
| `received_at` | reloj de la cadena al recibir | el servidor |
| `date_source` | cómo se conoce la fecha | declarado |

`date_source` ∈ `comprobante` · `mensaje` · `agenda` · `memoria`

La cadena prueba **cuándo se registró**, nunca cuándo ocurrió. Para un hecho
del 13 de noviembre cargado en diciembre, lo que sostiene la fecha es el
comprobante del taxi o el mensaje de invitación, no el hash. El esquema lo dice
en vez de dejar que se confunda.

`retrospective_days` es derivado, no declarado: los días transcurridos entre el
hecho declarado y su registro, a la vista en cada entrada. Si la fecha se
corrige, se recalcula.

## Carga retrospectiva

Todo lo del 13/11 hasta hoy entra en una sola sesión, con el mismo
`received_at`. Un racimo de entradas selladas en la misma hora es, visto de
afuera, exactamente la forma de una fabricación. La respuesta no es
disimularlo: es declararlo.

- `backfill.opened` — período que cubre, fuentes con que se
  reconstruye, motivo.
- `backfill.closed` — `entries`, los hechos cargados con fecha dentro del
  período, y `outside_period`, los que entraron durante la carga con fecha
  fuera de él. Cuenta viajes, eventos perdidos y gastos no retirados, y el
  verificador la rehace.

Las entradas de ese bloque quedan dentro del par. El racimo deja de ser una
anomalía y pasa a ser un acto acotado y fechado.

## Atribución

`attribution` ∈ `transporte` · `miedo` · `salud` · `dinero` · `otro` ·
`indeterminado`
`confidence` ∈ `documentada` · `estimada`

`indeterminado` es el valor por defecto y nunca se infiere. El sistema no
completa una atribución que la titular no eligió.

El vínculo con la medida (`measure_hash`, `measure_in_force`) se deriva de la
atribución y de la fecha, y se recalcula cuando una corrección cambia
cualquiera de las dos. El verificador lo comprueba sobre el estado vigente.

Esto existe para que el informe pueda decir *"de 40 eventos, 12 atribuibles a
transporte, 23 a miedo, 5 indeterminados"*. Un registro que se autolimita
resiste el contrainterrogatorio; uno que atribuye todo a la medida se cae con
una sola pregunta.

## Eventos

**`measure.configured`** — centro, radio en metros enteros (500 por defecto),
`valid_from`, `valid_until`, referencia a la resolución. Sin ventana
temporal, un hecho podría quedar atribuido a una medida que ese día no regía.

**`measure.analysis_recorded`** — *pendiente, no implementado.* Salida sellada de `lineas_en_radio`: qué
líneas tienen traza dentro del radio, distancia mínima, tramo interior, y el
SHA-256 y la vigencia declarada de cada fuente. Es un artefacto **independiente
de la titular**: describe geometría publicada, no su conducta. Por eso va una
vez y vale para todos los eventos, en lugar de registrar proximidad viaje por
viaje, que sería fabricar el registro de los propios acercamientos.

**`trip.recorded`** — hora, medio, línea, interno, destino, foto opcional.

**`missed.recorded`** — qué era, cuándo, dónde, atribución, y
`witness` opcional: quién puede confirmarlo. Un no-evento no deja rastro
propio pero deja testigo, y ése es el elemento más fuerte que tiene.

*Pendiente:* cuando la atribución sea `transporte`, cruzar el destino contra las
mismas trazas y dejar asentado cuántas de las líneas que servían ese destino
entran en el radio. **Si el cruce no da** —si había una línea limpia— tiene que
decirlo, y la atribución honesta pasa a ser otra. Hoy la atribución es sólo
declarada; el cruce todavía no se computa.

**`expense.recorded`** — monto como texto decimal (nunca float), moneda,
concepto, `paid_by` (la titular o un tercero nombrado), comprobante
hasheado si lo hay. El gasto de un tercero se registra como tal: es
cuantificable, lo corrobora quien pagó, y no expone a que discutan de quién
era la plata.

**`period.closed`** — parte negativo: "en este período no hubo nada que
registrar", fechado dentro de la cadena. Sin esto, un día sin entradas es indistinguible
de un día no cargado, y la serie entera queda expuesta a *"registró los días
que le convenían"*. Convierte el silencio en una afirmación positiva.

No se acepta sobre un período que ya tiene hechos vigentes, ni sobre días que
no terminaron. Recordar algo más tarde sí se acepta: el parte queda, la página
muestra cuántos hechos aparecieron después (`contradicted_by`) y el verificador
lo informa como advertencia, no como error.

**`record.corrected`** / **`record.retracted`** — con motivo. La historia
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

## Pendientes

1. **Correr el anclaje a diario.** El anclaje RFC 3161 funciona de punta a
   punta y está probado contra DigiCert, Sectigo, FreeTSA y la TSA de Bélgica;
   `python3 -m merma.anchor --data CARPETA` hace una corrida. Falta
   programarla donde viva el registro. Mientras no haya un anclaje, el
   verificador lo avisa en cada corrida.
2. **Cruce geométrico del destino** para los eventos perdidos atribuidos a
   transporte.
3. **Cifrado en reposo** de `blobs/` y la base.
4. **Credencial de la dueña**: hoy es un Bearer en el navegador; debería ser
   passkey.
5. **Mail real**: hoy los links de lector se escriben a una carpeta.

## Anclaje temporal

Responde la única objeción que la cadena no alcanza a contestar: el hash
prueba que nadie editó, no desde cuándo existe. El `entry_hash` del head se
manda a una autoridad de sellado RFC 3161, que devuelve un token firmado con
su propia hora.

Lo que se comprueba al registrarlo:

- que el `messageImprint` del token sea exactamente el hash anclado, leído
  del campo y no buscado como subcadena;
- que declare SHA-256;
- que el token responda al **nonce** que se envió. Sin esto el nonce es
  decorativo y una respuesta vieja pasa.

Lo que **no** se comprueba acá y queda dicho en el propio evento
(`firma_validada_aqui: false`): la firma criptográfica de la TSA. Se valida
aparte, con el hash anclado y el archivo del token (`token_sha256`):

```
openssl ts -verify -digest HASH_ANCLADO -in blobs/aa/TOKEN_SHA256 \
    -CAfile /etc/ssl/certs/ca-certificates.crt
```

Con DigiCert y Sectigo alcanza el almacén de certificados del sistema;
FreeTSA necesita su propio `cacert.pem`. La hora se guarda rotulada
`gen_time_declarado_por_la_tsa`, porque la afirma la autoridad y no esta
máquina.

El verificador independiente trae su propia copia transcrita del lector de
tokens —si para dar la fecha hiciera falta el código de la app, no sería
independiente— y reporta, por cada anclaje, desde cuándo existía ese hash y
según quién.
