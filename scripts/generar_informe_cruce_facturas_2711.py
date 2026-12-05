# -*- coding: utf-8 -*-
"""Cruce cargas manuales del 27/11 vs facturas Avicola A00120-00004741/4747 (26/11) - Acro Activo."""
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.units import mm
from reportlab.lib.colors import HexColor, white
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import (SimpleDocTemplate, Paragraph, Spacer, Table,
                                TableStyle, HRFlowable)

ACCENT = HexColor('#1a5276'); GREY = HexColor('#f2f4f6')
OK = HexColor('#e8f6ec'); WARN = HexColor('#fdf2e9'); MISS = HexColor('#fadbd8')
CELL = ParagraphStyle('cell', fontName='Helvetica', fontSize=8.5, leading=10)
CELLB = ParagraphStyle('cellb', fontName='Helvetica-Bold', fontSize=8.5, leading=10)
OUT = 'videos_tutoriales/cruce_cargas_27-11_vs_facturas.pdf'
TITLE = ParagraphStyle('t', fontName='Helvetica-Bold', fontSize=15, textColor=ACCENT, spaceAfter=2*mm)
SUB = ParagraphStyle('s', fontName='Helvetica', fontSize=9.5, textColor=HexColor('#555555'), spaceAfter=4*mm)
H2 = ParagraphStyle('h2', fontName='Helvetica-Bold', fontSize=11, textColor=ACCENT, spaceBefore=5*mm, spaceAfter=2*mm)
BODY = ParagraphStyle('b', fontName='Helvetica', fontSize=10, leading=14)
BODYB = ParagraphStyle('bb', fontName='Helvetica-Bold', fontSize=10, leading=14)

# (descripcion factura, cant. factura, cargado, ficha/producto sistema, estado, nota)
# estado: 'ok' | 'dif' | 'miss' | 'war'
F4741 = [
 ('SOY PATA MUSLO CAD. 14.5KG', 150, '+150', '90348 CAJA SOY PATA MUSLO X15KG', 'ok', 'Carga exacta - la factura respalda las 150 cajas.'),
 ('SOY ALAS CONG. 15KG', 80, '+80', '90351 CAJA SOY ALAS X15KG', 'ok', ''),
 ('OPT CARCASA CONG. 15KG', 12, '+12', '90338 CAJA CARCASA OPT X15KG', 'ok', ''),
 ('SOY CARNE MECANICA 20KG', 8, '+8', '90297 MOLIDA X20KG', 'ok', ''),
 ('NOE MILANESA DE POLLO 6KG', 25, '+25', '90216 MILANESAS NOELMA X6KG', 'ok', ''),
 ('CAL MILANESA CLASICA 5KG', 6, '+3', '90275 MILANESA CLASICA X5KG', 'dif', 'Facturadas 6, cargadas 3. Posible reempaque: se cargaron +15 al producto "MILANESA CLASICA X 1KG" (90276) - 3 cajas de 5kg = 15kg.'),
 ('CAL PATITAS REB. CRUNCH 6KG', 9, '+8', '90327 PATITAS CRUNCH X6KG', 'dif', 'Facturadas 9, cargadas 8 - falta 1.'),
 ('CAL MEDALLON JAMON Y QUESO 5KG', 9, '+8', '90289 MEDALLON JAMON Y QUESO X5KG', 'dif', 'Facturados 9, cargados 8 - falta 1.'),
 ('CAL MEDALLON ESPIN Y QUESO 5KG', 1, '-', '-', 'miss', 'Facturado 1, no se cargo nada.'),
 ('CAL CHICKEN FINGER 5KG', 1, '+5', '90220 Bastones CHICHEN FINGER x1kg', 'war', 'La factura trae 1 caja de 5kg; se cargaron 5 unidades en la ficha de bastones de 1kg. Verificar producto fisico recibido.'),
]
F4747 = [
 ('AVE SUPREMA IQF 15KG', 20, '+20', '90377 SUPREMA AVEGUAY X15KG', 'ok', 'Ficha correcta (AVEGUAY, no el duplicado NOELMA).'),
 ('ENERCOP C/M NRO 9 CONG. 20KG', 10, '+10', '90314 ENERCOP Nº 9', 'ok', ''),
 ('ENERCOP C/M NRO 10 CONG. 20KG', 5, '+5', '90378 ENERCOP Nº 10', 'ok', ''),
]
SINFACT = [
 ('+15', '90276 MILANESA CLASICA X 1KG', 'Sin linea en factura - ¿reempaque de la caja de 5kg?'),
 ('+12', '90223 Bifecitos de pollo x2kg', 'Sin linea en factura - verificar remito fisico de entrega.'),
 ('-4', '90345 ENERCOP Nº 8', 'Ajuste de baja 20:22 (4->0) - no es carga; verificar motivo.'),
]
ESTADO = {'ok': 'OK', 'dif': 'DIFERENCIA', 'miss': 'NO CARGADO', 'war': 'REVISAR'}
BG = {'ok': OK, 'dif': WARN, 'miss': MISS, 'war': WARN}

def tabla(rows):
    data = [[Paragraph('<b>Renglon de factura</b>', CELLB), Paragraph('<b>Factura</b>', CELLB),
             Paragraph('<b>Cargado</b>', CELLB), Paragraph('<b>Ficha del sistema</b>', CELLB),
             Paragraph('<b>Estado</b>', CELLB), Paragraph('<b>Observacion</b>', CELLB)]]
    bgs = []
    for i, (desc, fac, car, ficha, est, nota) in enumerate(rows):
        data.append([Paragraph(desc, CELL), Paragraph(str(fac), CELLB),
                     Paragraph(car, CELLB), Paragraph(ficha, CELL),
                     Paragraph(ESTADO[est], CELLB), Paragraph(nota, CELL)])
        bgs.append((i + 1, BG[est]))
    t = Table(data, colWidths=[52*mm, 15*mm, 15*mm, 52*mm, 22*mm, 118*mm], repeatRows=1)
    st = [('GRID', (0,0), (-1,-1), 0.5, HexColor('#cccccc')),
          ('BACKGROUND', (0,0), (-1,0), ACCENT),
          ('VALIGN', (0,0), (-1,-1), 'MIDDLE'),
          ('LEFTPADDING', (0,0), (-1,-1), 4), ('RIGHTPADDING', (0,0), (-1,-1), 4),
          ('TOPPADDING', (0,0), (-1,-1), 3), ('BOTTOMPADDING', (0,0), (-1,-1), 3)]
    for i, c in bgs:
        st.append(('BACKGROUND', (4,i), (4,i), c))
        st.append(('BACKGROUND', (0,i), (3,i), GREY if i % 2 else white))
        st.append(('BACKGROUND', (5,i), (5,i), GREY if i % 2 else white))
    t.setStyle(TableStyle(st))
    return t

doc = SimpleDocTemplate(OUT, pagesize=landscape(A4), topMargin=15*mm, bottomMargin=15*mm,
                        leftMargin=12*mm, rightMargin=12*mm, title='Cruce cargas 27/11 vs facturas')
E = []
E.append(Paragraph('Verificacion de cargas de mercaderia - Acro Activo', TITLE))
E.append(Paragraph('Cargas manuales del jueves 27/11/2026 (19:51-20:52, usuario AcroActivo) cruzadas contra las facturas Avicola Santa Ana A00120-00004741 y A00120-00004747 del 26/11/2026.', SUB))
E.append(HRFlowable(width='100%', color=ACCENT, thickness=1.5)); E.append(Spacer(1, 4*mm))

E.append(Paragraph('Resultado general: 8 de 13 renglones cargados exactos. <b>Pata muslo +150 CONFIRMADO por factura</b> - la carga no se infló.', BODY))
E.append(Spacer(1, 3*mm))
E.append(Paragraph('Factura A00120-00004741', H2)); E.append(tabla(F4741))
E.append(Paragraph('Factura A00120-00004747', H2)); E.append(tabla(F4747))

E.append(Paragraph('Cargas sin respaldo en estas facturas', H2))
data = [[Paragraph('<b>Movimiento</b>', CELLB), Paragraph('<b>Ficha</b>', CELLB), Paragraph('<b>Observacion</b>', CELLB)]]
for mov, ficha, nota in SINFACT:
    data.append([Paragraph(mov, CELLB), Paragraph(ficha, CELL), Paragraph(nota, CELL)])
t = Table(data, colWidths=[18*mm, 60*mm, 196*mm])
t.setStyle(TableStyle([('GRID', (0,0), (-1,-1), 0.5, HexColor('#cccccc')),
                       ('BACKGROUND', (0,0), (-1,0), ACCENT),
                       ('VALIGN', (0,0), (-1,-1), 'MIDDLE'),
                       ('LEFTPADDING', (0,0), (-1,-1), 4), ('RIGHTPADDING', (0,0), (-1,-1), 4),
                       ('TOPPADDING', (0,0), (-1,-1), 3), ('BOTTOMPADDING', (0,0), (-1,-1), 3)]))
E.append(t)

E.append(Paragraph('Para revisar con el remito fisico de entrega', H2))
E.append(Paragraph('Las diferencias son de 1 a 3 unidades por producto. Verificar contra el remito de '
                   'entrega (no la factura): puede ser faltante en la entrega fisica o lineas cargadas '
                   'en otra ficha. La carga de pata muslo esta confirmada: <b>el sistema recibio y cargo '
                   '150 cajas correctas</b>.', BODY))
doc.build(E)
print('OK ->', OUT)
