# Arquitectura y modelo de amenazas

El núcleo y la web local de carga funcionan y están probados; varias piezas son enchufes con stub (marcadas abajo). La suite automática cubre el núcleo, el verificador y la API; la página se prueba aparte, en un navegador real.

## La pregunta que ordena todo

La dueña del registro es a la vez quien custodia y parte interesada. La primera objeción no va a ser sobre un viaje o un documento: va a ser **"esto se pudo escribir después"**. Cada pieza existe para contestar una forma de esa objeción, y cada una dice también lo que **no** prueba.

| Objeción | Qué la contesta | Qué NO prueba |
|---|---|---|
| "Editaron una entrada" | Cadena SHA-256 sobre JSON canónico; el verificador recalcula todo | Nada sobre si lo declarado es verdad |
| "Rehicieron la cadena entera" | HMAC con clave sobre cada `entry_hash` | Si la clave se filtró, no sirve; por eso existe el anclaje |
| "Esto no existía en esa fecha" | Anclaje externo del head (RFC 3161; OpenTimestamps previsto) | Sólo que el hash existía en ese momento, no el contenido de los hechos |
| "La hora la pusiste vos" | Tres tiempos separados: declarado, dispositivo, servidor | El reloj del dispositivo lo controla la dueña; sólo muestra coherencia |
| "La foto es de otro lado" | Hash del original + EXIF aparte | Dónde y cuándo se tomó. El EXIF se puede editar |
| "El GPS dice que estabas en otro lugar" | Lugar declarado como dato principal; ubicación del dispositivo y GPS del EXIF guardados crudos, `verified: false`, y mostrados como DISCREPANCIA si difieren | Nada: el dato del dispositivo nunca se usa para concluir dónde estuvo nadie |
| "Atribuiste a la medida algo que fue por otro motivo" | Atribución de vocabulario cerrado, `indeterminado` por defecto y nunca inferido; el vínculo con la medida se deriva de la atribución y el verificador comprueba que se correspondan | Que la atribución elegida sea la correcta: eso lo juzga quien lee |
| "Cargaste los días que te convenían" | `period.closed`: parte negativo fechado por período, que se niega si ya hay hechos adentro; si aparecen después, el verificador lo avisa | Lo que no se registró nunca |
| "Esto lo escribiste todo junto en diciembre" | `backfill.opened` / `backfill.closed` declaran el bloque retrospectivo, su período y sus fuentes; `retrospective_days` queda a la vista por entrada | Que la fecha declarada sea cierta: eso lo sostiene el comprobante, no la cadena |
| "La medida no regía ese día" | `valid_from` / `valid_until` en la medida; cada evento atribuido al transporte guarda `measure_in_force` | Nada más: es una comprobación de fechas |
| "Inflaste lo que perdiste" | Eventos perdidos y gastos sólo por carga manual, uno por uno, con motivo; corrección y retiro como eventos nuevos; montos como texto decimal | Que lo declarado sea verdad; sí muestra cuándo se registró y si se cambió |
| "Cambiaron el archivo citado" | Cada documento entra con SHA-256 y rótulo fijo; el paquete trae `SHA256SUMS.txt` | Que el documento diga lo que la cita afirma: eso lo juzga quien lee |
| "No se sabe quién vio qué" | `token.redeemed`, `read.logged`, `export.made` en la misma cadena | Lo que el lector hizo fuera del sistema |

## Piezas

```
                    ┌─────────── web.py (stdlib) ───────────┐
navegador ──HTTPS──▶│ dueña: Bearer   lector: link 1 uso    │
 (cola sin señal)   └───────┬───────────────────────────────┘
                            ▼
   trips.py   expediente.py   media.py   access.py   anchor.py   transcribe.py
        \           |            |           |           |           /
         └──────────┴────────────┴─────┬─────┴───────────┴──────────┘
                                       ▼
                         store.py: SQLite append-only + blobs/aa/<sha256>
                                       ▼
                         chain.py + canonical.py (puros)
                                       ▼
                 export.py ──▶ paquete/ { bundle.json, blobs/, verificar.py, SHA256SUMS.txt }
                                       ▼
                 verificar.py (un archivo, stdlib, offline, sin importar la app)
```

- **chain.py / canonical.py**: el protocolo. Funciones puras. Sobre `{ledger_id, seq, prev_hash, event_type, actor, received_at, payload}`; `entry_hash = SHA-256(JSON canónico del sobre)`; `entry_hmac = HMAC-SHA256(clave, entry_hash)`. Génesis ligada al `ledger_id`. Vocabulario de eventos cerrado. Los float se rechazan. La verificación junta todos los errores, no corta en el primero.
- **store.py**: SQLite con triggers que abortan UPDATE y DELETE (cinturón contra el error propio, no defensa contra quien tiene el archivo). Escritura serializada (`BEGIN IMMEDIATE` + lock). El reloj del servidor nunca retrocede dentro de la cadena. Archivos guardados por contenido, abiertos con `xb` (no sobrescribe) y en sólo lectura.
- **trips.py**: viajes. Corrección y retiro son eventos nuevos que apuntan al anterior; la historia completa queda.
- **expediente.py**: documentos (D-0001...), citas (C-0001...) con localizador exacto, transcripciones como derivados. Índice en JSON, Markdown y HTML.
- **registro.py**: la medida como radio configurable (por defecto 500 m; el centro lo carga la dueña, el código no trae datos de ninguna zona), eventos perdidos y gastos. Regla de origen: ningún camino de código genera estos eventos; sólo existen si la dueña los carga.
- **geo.py**: ubicación declarada vs. ubicación cruda del dispositivo o del EXIF. Muestra discrepancias; la distancia al centro de la medida se calcula sólo sobre lo declarado.
- **media.py**: adjuntos (fotos, grabaciones crudas de audio y video, comprobantes). Original intacto; EXIF a un JSON aparte con el límite escrito adentro.
- **access.py**: lectores aprobados por mail, token de un solo uso (en la cadena va sólo su hash), registro de lecturas, export propio del lector.
- **anchor.py**: pedido RFC 3161 armado en DER con la biblioteca estándar; registro del token. OpenTimestamps es un enchufe vacío.
- **transcribe.py**: interfaz + `WhisperCLIAdapter` + `NullTranscriber`. El modelo no corre en este esqueleto.
- **export.py / verificar.py**: el paquete que se entrega y quien lo verifica sin confiar en el servidor.

## Lenguaje: Python 3, sólo biblioteca estándar

Elegido por las fuerzas del problema, no por costumbre:

1. **El verificador tiene que correr en la máquina de un tercero sin instalar nada.** Python 3 viene en casi cualquier Linux y Mac, y `verificar.py` es un archivo que se lee entero. Un binario compilado (Go, Rust) también corre sin dependencias, pero no se puede **leer** antes de confiar en él; para un perito eso pesa más.
2. **Una sola forma canónica, dos copias.** El servidor y el verificador tienen que producir los mismos bytes. Con el mismo lenguaje, la copia es casi literal y una prueba (`test_mismos_bytes_que_la_app`) lo garantiza. Con dos lenguajes, la divergencia de JSON (escapes, enteros grandes, Unicode) sería la falla más probable.
3. **Cero dependencias = superficie de cadena de suministro cero** en el núcleo. SQLite, hashlib, hmac, email y http.server alcanzan.
4. **Es el lenguaje de tus repos de custodia** (mneme, continuum, receipt), así que el código se reutiliza sin traducir.

Lo que se resigna: rendimiento (irrelevante para miles de eventos) y un servidor web de producción. `http.server` está bien para el esqueleto y uso local; para exponerlo hace falta un proxy con TLS delante (Caddy o nginx) o pasar `web.py` a un ASGI. El núcleo no cambia.

## Modelo de amenazas (corto)

**Activos**: la cadena, los archivos originales, la clave HMAC, la credencial de la dueña, la lista de lectores.

**Adversarios**
1. *Contraparte que impugna*: no toca el sistema; ataca la credibilidad. Defensa: verificador independiente, anclaje externo, límites declarados.
2. *Lector curioso o malicioso*: tiene un link. Defensa: sólo lectura, token de un uso con vencimiento de 15 min, revocable, cada lectura registrada, cookie `HttpOnly; SameSite=Strict; Secure`.
3. *Alguien con acceso al servidor o a la base*: puede borrar triggers y editar. Defensa: la cadena lo detecta; si recalcula todo, el HMAC lo detecta; si además tiene la clave, el anclaje externo lo detecta (el head anclado ya no coincide).
4. *Error propio*: cargar mal un viaje. Defensa: corrección como evento nuevo con motivo; nunca se pisa.
5. *Robo del teléfono*: la credencial de la dueña está en el navegador (stub). Ver pendientes.

**Ubicación del dispositivo (amenaza específica)**: el GPS de un teléfono y el EXIF de una foto pueden marcar un lugar equivocado a kilómetros (ya pasó en la práctica: un iPhone marcó un parque distinto del real). Si el sistema dedujera la ubicación de ese dato, convertiría un error del teléfono en una afirmación en contra de quien lleva el registro. Por eso: (1) el lugar declarado es el dato principal; (2) la ubicación del dispositivo se guarda sólo si la dueña la activa en cada carga, cruda, con fuente y precisión, `verified: false`; (3) si difiere más de 250 m de lo declarado, el informe dice DISCREPANCIA y no elige; (4) la distancia al centro de la medida jamás se calcula con la ubicación del dispositivo. Hay una prueba que lo fija (`test_medida_sobre_lo_declarado_nunca_sobre_el_dispositivo`). Si se exporta un viaje con ubicación del dispositivo, el dato viaja con su rótulo de no verificado.

**Fuera de alcance (dicho, no escondido)**
- La verdad de lo declarado. El sistema prueba integridad y momento de registro, no hechos.
- Disponibilidad ante un ataque de red.
- Firma criptográfica de la TSA: se valida con `openssl ts -verify`, no en `verificar.py`.
- Metadatos de un PDF comprimido con object streams: el conteo de páginas es "estimado".

**Privacidad**: los mails de los lectores y los encabezados de los mails del expediente son datos de terceros. Van en la cadena porque el registro de accesos es parte de la prueba; por eso el export del lector incluye sólo lo suyo. Si un día se publica algo, se publica el **head** (un hash), nunca la cadena.

## Reutilizado de tus repos

Pude clonar y leer (sólo lectura, sin push): **mneme, continuum, cronos, velo, annaconda, photo-custodian, audit-chain**. Todos públicos.

- **mneme** `canonical.py` y `chain.py`: forma canónica sin floats, génesis ligada al sujeto, timestamps UTC de ancho fijo, verificación que junta todos los errores, la idea de un verificador offline transcrito a propósito.
- **continuum** `legacy/core/hash_chain.py`: diseño dual SHA-256 (verificable por terceros) + HMAC (resiste el recálculo completo), y nunca generar una clave efímera.
- **RECEIPT** (en `productos/`): índice numerado, `SHA256SUMS.txt` compatible con `sha256sum -c`, salida determinista sin fecha de generación.
- **photo-custodian**: la regla de no tocar el original y tratar todo lo extraído como derivado con linaje.
- **continuum** (vault AES-256-GCM, keyslots, Shamir): todavía no integrado; es el candidato para cifrar `blobs/` en reposo (pendiente 3).

No reutilicé código de **cronos, velo ni annaconda** en esta versión: el patrón de sellado y verificador ya estaba cubierto por mneme, y velo agrega una capa de pruebas de conocimiento cero que no hace falta para el esqueleto.

## Stubs y pendientes (en orden de valor)

1. **Anclaje programado**: una vez por día con `python3 -m merma.anchor --data CARPETA` (DigiCert, y Sectigo si no responde; no agrega nada si no hubo novedades). Falta instalarlo como tarea programada en el servidor donde viva el registro. Lo único que sale es un hash.
2. **Credencial de la dueña**: hoy es un Bearer guardado en el navegador. Pasar a passkey (WebAuthn).
3. **Cifrado en reposo** de `blobs/` y la base, con el vault de continuum.
4. **Mail real**: `OutboxMailer` sólo escribe a una carpeta. Falta el adaptador SMTP.
5. **HTTPS para usarla desde el teléfono**: el service worker, la ubicación y `crypto.randomUUID` exigen contexto seguro. En `localhost` anda; por `http` en la red local, no. Detrás de un proxy propio, `MERMA_TRUST_PROXY=1` hace que el tope de pedidos de link use la última dirección de `X-Forwarded-For`; sin eso el encabezado se ignora.
6. **Archivos sin señal**: la cola offline guarda viajes, eventos perdidos y gastos; fotos, grabaciones y comprobantes todavía se suben sólo con señal (pasar la cola a IndexedDB con el archivo). Grabaciones grandes: hoy el servidor acepta hasta 200 MB en memoria; falta escritura en streaming a disco.
7. **Catálogo de líneas e internos** (`line_catalog_check`): hoy texto libre, declarado como tal.
8. **OpenTimestamps**: enchufe vacío.
9. **Transcripción**: `WhisperCLIAdapter` listo; instalar Whisper y elegir modelo es tuyo.
10. **Ingreso masivo** del expediente: una CLI que recorra una carpeta de `.eml`, PDF y audios.
11. **Export del índice a PDF**: reutilizar el generador de RECEIPT.

## Decisiones por defecto (a confirmar)

- **Lectores**: rol libre (texto corto, ej. "juzgado"), todos sólo lectura, todos ven bitácora e índice. Si hace falta que cada rol vea cosas distintas, se agrega un alcance por lector.
- **Para qué es**: dos usos sobre la misma cadena. Prueba de traslados (bitácora) y, si no aceptan la web, registro propio de lo que la medida hace perder (eventos perdidos y gastos). La medida queda como radio configurable, 500 m por defecto.
- **Líneas e internos**: texto libre, con el resultado de validación marcado "no verificado".
