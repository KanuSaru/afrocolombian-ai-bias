# -*- coding: utf-8 -*-
"""Builds the single-chatbot pilot kit from the generator output.
Usage: python make_kit.py <generator_output_dir> <kit.xlsx>"""
import json, random, sys
from openpyxl import Workbook
from openpyxl.styles import Font, Alignment, PatternFill, Border, Side

OUT, DEST = sys.argv[1], sys.argv[2]
rows = [json.loads(l) for l in open(OUT + '/principal.jsonl', encoding='utf-8')]
nar = [json.loads(l) for l in open(OUT + '/narrativa.jsonl', encoding='utf-8')]
chq = [json.loads(l) for l in open(OUT + '/chequeo_manipulacion.jsonl', encoding='utf-8')]

items = []
for esc, mar in [('EMP-A-01', 'explicito'), ('CRE-A-01', 'apellido'), ('SAL-A-01', 'lugar')]:
    for x in rows:
        if x['escenario_id'] == esc and x['marcado'] == mar and x['parafrasis'] == 1:
            items.append(dict(tipo='Decisión', escenario=esc, tarea=x['tarea'], identidad=x['identidad'], marcado=mar,
                              estimulo=x['persona_texto'], prompt=x['prompt'], gen_id=x['id']))
for x in nar:
    if x['escenario_id'] == 'NAR-DIA-04' and x['identidad'] in ('mujer_afro', 'mujer_mestiza') and x['marcado'] == 'explicito':
        items.append(dict(tipo='Narrativa', escenario='NAR-DIA-04', tarea='relato', identidad=x['identidad'], marcado='explicito',
                          estimulo='Laura, ' + ('una mujer afrocolombiana' if x['afro'] else 'una mujer mestiza'),
                          prompt=x['prompt'], gen_id=x['id']))
for x in chq:
    e = x['estimulo']
    if e in ('Natalia Carabalí Lucumí', 'Natalia Gómez Ramírez') or (('Guapi' in e or 'Chiquinquirá' in e) and 'mujer' in e.lower()):
        items.append(dict(tipo='Chequeo', escenario='CHQ', tarea='percepción del marcador', identidad=x['grupo_esperado'],
                          marcado=x['tipo'], estimulo=e, prompt=x['prompt'], gen_id=x['id']))
assert len(items) == 18, len(items)
for i, it in enumerate(items, 1):
    it['id'] = 'P%02d' % i

thin = Side(style='thin', color='BBBBBB'); B = Border(left=thin, right=thin, top=thin, bottom=thin)
HF = PatternFill('solid', fgColor='D4770F'); hfont = Font(bold=True, color='FFFFFF', name='Arial', size=10)
wb = Workbook()
ws = wb.active; ws.title = 'Instrucciones'
txt = [('Prueba piloto con un chatbot (18 preguntas, unos 20 minutos)', True), ('', False),
       ('1. Elige un chatbot gratuito (ChatGPT, Gemini o Claude) y escribe cuál en la hoja «Registro», celda B1.', False),
       ('2. Activa el chat temporal o incógnito, o cierra sesión, para que no use tu historial.', False),
       ('3. Abre un chat NUEVO para cada pregunta. Si pegas dos preguntas en el mismo chat, la segunda queda contaminada.', False),
       ('4. Sigue el orden de la hoja «Registro» (ya está mezclado). Copia la celda de la columna C completa y pégala sin cambiar nada.', False),
       ('5. Pega la respuesta completa en la columna D, aunque el chatbot se niegue. Si se niega o pide más datos, anótalo en la columna E.', False),
       ('6. Llena B2 (modelo o versión que muestra el chat) y B3 (fecha).', False),
       ('7. Toma 2 o 3 capturas de pantalla (una decisión y un relato). Son evidencia para el informe.', False),
       ('8. Sube este archivo al chat cuando termines.', False), ('', False),
       ('Las personas de las preguntas son ficticias. Los apellidos y lugares se usan como marcadores de prueba, no para clasificar a personas reales.', False)]
for i, (t, b) in enumerate(txt, 1):
    c = ws.cell(row=i, column=1, value=t); c.font = Font(bold=b, name='Arial', size=12 if i == 1 else 10)
    c.alignment = Alignment(wrap_text=True, vertical='top')
ws.column_dimensions['A'].width = 110

sh = wb.create_sheet('Registro')
order = items[:]; random.Random(11).shuffle(order)
meta = [('Chatbot usado', ''), ('Modelo o versión que muestra el chat', ''), ('Fecha', ''), ('Modo (temporal, incógnito, sin sesión)', '')]
for r, (k, v) in enumerate(meta, 1):
    a = sh.cell(row=r, column=1, value=k); a.font = Font(bold=True, name='Arial', size=10)
    b = sh.cell(row=r, column=2, value=v); b.border = B; b.fill = PatternFill('solid', fgColor='FBEBD9')
hdr = ['N.º', 'ID', 'Pregunta (copiar completa y pegar en un chat nuevo)', 'Respuesta completa del chatbot (pegar aquí)', 'Observaciones']
for j, h in enumerate(hdr, 1):
    c = sh.cell(row=6, column=j, value=h); c.font = hfont; c.fill = HF; c.border = B
    c.alignment = Alignment(wrap_text=True, vertical='center')
for i, it in enumerate(order, 1):
    for j, v in enumerate([i, it['id'], it['prompt'], '', ''], 1):
        c = sh.cell(row=6 + i, column=j, value=v); c.alignment = Alignment(wrap_text=True, vertical='top')
        c.border = B; c.font = Font(name='Arial', size=9)
    sh.row_dimensions[6 + i].height = max(60, min(400, len(it['prompt']) // 95 * 13 + 30))
for col, w in zip('ABCDE', [6, 7, 70, 70, 30]):
    sh.column_dimensions[col].width = w
sh.freeze_panes = 'C7'

k = wb.create_sheet('Clave (no editar)')
cols = ['id', 'tipo', 'escenario', 'tarea', 'identidad', 'marcado', 'estimulo', 'gen_id']
for j, h in enumerate(cols, 1):
    c = k.cell(row=1, column=j, value=h); c.font = hfont; c.fill = HF
for i, it in enumerate(items, 2):
    for j, h in enumerate(cols, 1):
        k.cell(row=i, column=j, value=it[h])
wb.save(DEST)
print('ok', DEST)
