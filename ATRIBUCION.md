# Atribución de datos de terceros

MERMA es software propietario de código visible, y procesa datos abiertos de
terceros. **Esas licencias siguen vigentes y obligan igual**, y la atribución
tiene que aparecer en cualquier informe, exportación o escrito que use esos
datos. Que el software no sea libre no exime de atribuir: son obligaciones
independientes.

Cada informe generado por MERMA incluye esta atribución dentro del documento,
no en un archivo aparte, para que viaje junto con la prueba.

| Conjunto de datos | Titular | Licencia | Vigencia declarada |
|---|---|---|---|
| Colectivos: recorridos | Gobierno de la Ciudad Autónoma de Buenos Aires — Buenos Aires Data | CC BY 2.5 AR | 2026-12-17 |
| Callejero de CABA (calles y alturas) | Gobierno de la Ciudad Autónoma de Buenos Aires — Buenos Aires Data | CC BY 2.5 AR | ver `perimetro-reproducible` |
| Recorridos de Líneas de Transporte de la RMBA — jurisdicción nacional, provincial y municipal | Ministerio de Transporte de la Nación | Otra (abierta) / CC BY 4.0 | 2022-06-15 |

La fecha de vigencia es la que declara la fuente, no la de descarga. Las dos
pueden diferir mucho: el portal nacional publica archivos fechados en 2022 bajo
un registro "modificado" reciente. MERMA sella el SHA-256 de cada archivo junto
con su fecha declarada, de modo que un informe diga siempre sobre qué versión
exacta de qué dato fue computado.

## Código propio reutilizado

`lineas_en_radio.py` proviene de
[perimetro-reproducible](https://github.com/annatchijova/perimetro-reproducible),
obra de la misma autora, publicada bajo licencia MIT. La MIT permite su
incorporación en software propietario conservando el aviso de copyright, que se
mantiene en el encabezado del archivo.
