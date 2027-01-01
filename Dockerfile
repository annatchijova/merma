# MERMA — Copyright (c) 2026 Anna Tchijova. Todos los derechos reservados.
# Código visible para auditar y verificar; no licenciado para uso. Ver LICENSE.
#
# Solo el verificador independiente (LICENSE, 1.c). La app no va en la imagen.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1
COPY verificar.py LICENSE /app/

USER 65532:65532
WORKDIR /paquete
ENTRYPOINT ["python3", "/app/verificar.py"]
CMD ["--help"]
