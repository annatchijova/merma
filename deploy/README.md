# Instalación en un servidor

Un Ubuntu 24.04 con Caddy adelante (HTTPS) y la app escuchando solo en
`127.0.0.1`. La dirección real y las claves no están en este repositorio.

| Archivo | Qué hace |
|---|---|
| `instalar.sh HOST COMMIT` | Instala o actualiza, siempre desde un commit de este repositorio público |
| `merma.service` | La app, con usuario propio y escritura permitida solo en sus datos |
| `merma-ancla.timer` | Anclaje RFC 3161, una vez por día |
| `Caddyfile` | HTTPS; no guarda registro de visitas, porque el link de acceso va en la URL |
| `instantanea.py` | En el servidor: copia coherente de base, archivos y clave HMAC |
| `respaldo.sh`, `comprobar.py` | En la PC de la dueña: bajan la copia, la verifican y la guardan cifrada |

## Qué detecta la copia diaria

La PC recuerda la última entrada que vio. Si el registro del servidor se
rehace, la copia nueva se rechaza aunque su cadena sea coherente.

## Qué no cubre

- Quien controle el servidor puede leer los datos: todavía no hay cifrado en
  reposo, y la clave HMAC está en la misma máquina. Contra una cadena rehecha
  quedan el anclaje externo y la comparación de la PC.
- Lo cargado después de la última copia depende del servidor y de las
  instantáneas del proveedor.
- La frase que cifra las copias está en la PC. Si se pierden las dos, las
  copias no se abren: hace falta guardar la frase también en otro lado.
