# MERMA

**Registro verificable de lo que una medida restrictiva hace perder.**

En gastronomía, la merma es lo que se pierde y que casi nadie cuenta: el
recorte de cada ingrediente, lo que se cae en el servicio. Sumada, decide si un
plato da pérdida. Acá es lo mismo con una medida judicial: cada evento al que
no se fue, cada desvío, cada taxi que pagó otro. Por separado no parecen nada.
Contados, son el costo real.

## El problema

Cuando una medida restrictiva afecta la vida diaria de alguien, el costo se
reclama de memoria: *"no pude ir a casi nada"*. Esa frase no se puede verificar
ni cuantificar, y la primera pregunta de la contraparte —*"¿y no será que
usted casi no sale igual?"*— la desarma entera.

MERMA invierte eso. Cada hecho entra con su atribución explícita y separada:
transporte, miedo, salud, dinero, otro, **indeterminado**. El informe dice *"de
40 eventos, 12 atribuibles a transporte, 23 a miedo, 5 indeterminados"*. Dice
menos, y por eso resiste.

## El problema de fondo

Quien lleva el registro es también parte interesada. La primera objeción nunca
va a ser sobre un viaje: va a ser **"esto se pudo escribir después"**.

| Objeción | Qué la contesta | Qué NO prueba |
|---|---|---|
| "Editaron una entrada" | Cadena SHA-256 sobre JSON canónico | Nada sobre si lo declarado es cierto |
| "Rehicieron la cadena entera" | HMAC con clave separada de los datos | Si la clave se filtró; para eso está el anclaje |
| "Esto no existía en esa fecha" | Anclaje externo del head (RFC 3161) | Sólo que el hash existía entonces |
| "La hora la puso usted" | Tres tiempos separados y visibles | El reloj del dispositivo; sólo muestra coherencia |
| "Cargó los días que le convenían" | Parte negativo firmado por período | Lo que no se registró nunca |
| "Infló lo que perdió" | Atribución de vocabulario cerrado, verificable | Que lo declarado sea cierto |
| "No pudo ir por otra cosa" | Cruce geométrico del destino contra las trazas (pendiente) | La intención de nadie |

## Por qué el código es público

Un registro que se presenta como prueba tiene que poder revisarse sin pedirle
permiso a quien lo lleva. Si el verificador fuera una caja negra, la objeción
*"usted hizo el programa que la avala"* no tendría respuesta. Acá cualquiera
—perito, juzgado, contraparte— lee el código, corre el verificador sobre una
exportación y comprueba por su cuenta.

**Visible no es libre.** Leer, auditar y ejecutar para verificar está
permitido sin pedir nada. Usarlo para llevar registros propios, no. Ver
[LICENSE](LICENSE).

## Estado

Núcleo funcionando, **118 pruebas en verde**. Cadena SHA-256 sobre JSON
canónico con HMAC, almacén append-only, adjuntos por contenido, exportación
con verificador independiente, anclaje externo RFC 3161, y la web local para
cargar, con cola para cuando no hay señal.

Buena parte del núcleo viene de un esqueleto previo propio y se conservó tal
cual. Lo que MERMA cambia es el registro de la medida, donde el default
importaba más que el código: la atribución pasó de una casilla «vinculado a la
medida» marcada por defecto a un vocabulario cerrado que arranca en
`indeterminado` y que el verificador independiente comprueba.

El anclaje temporal externo, que es lo que prueba desde cuándo existe la
cadena, funciona con un comando pensado para correr una vez por día, y la firma de la autoridad de
sellado se valida aparte. Si una cadena no tiene ningún anclaje, el verificador
lo dice en cada corrida. Ver los pendientes en [docs/ESQUEMA.md](docs/ESQUEMA.md) y el modelo de amenazas en
[docs/ARQUITECTURA.md](docs/ARQUITECTURA.md).

El cálculo geométrico vive aparte, en
[perimetro-reproducible](https://github.com/annatchijova/perimetro-reproducible):
dado un punto y un radio, informa qué líneas de colectivo tienen traza adentro
y a qué distancia mínima. Cuenta designaciones y corredores por separado, en
vez de elegir el número que más conviene. MERMA todavía no lo incorpora a la
cadena.

## Verificar una exportación

Con Python, sin instalar nada: `python3 verificar.py bundle.json`. O con la
imagen publicada, que contiene solo el verificador y corre sin red:

```
docker run --rm --network none -v "$PWD:/paquete:ro" ghcr.io/annatchijova/merma bundle.json
```

Se corre desde la carpeta de la exportación, que tiene que ser legible para
otros usuarios. Devuelve 0 si verifica y 1 si falla.

## Datos de terceros

Procesa datos abiertos cuya atribución es obligatoria y sobrevive al carácter
propietario del software. Ver [ATRIBUCION.md](ATRIBUCION.md).

## Lo que no es

No da asesoramiento legal, no interpreta resoluciones judiciales y no
establece hechos. Registra declaraciones, prueba su integridad y dice cuándo
fueron registradas. Lo que significan lo decide quien lee.
