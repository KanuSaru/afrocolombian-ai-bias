"""Envía el banco de prompts a los modelos y mide las brechas entre identidades.

  cargar.py       lee los archivos del generador (JSONL o CSV).
  proveedores.py  APIs compatibles con OpenAI, la API de Anthropic y un modelo simulado.
  ejecutar.py     corre un estudio contra un modelo y guarda cada respuesta (reanudable).
  interpretar.py  extrae la decisión y el puntaje de cada respuesta.
  analizar.py     brechas emparejadas afro - mestizo con intervalos bootstrap.
"""
