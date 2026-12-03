# -*- coding: utf-8 -*-
"""Planilla de conteo fisico por familia - Distribuidora Acro Activo (emp10).
Suma todas las fichas duplicadas del mismo producto fisico para que el
conteo de deposito se compare con UN solo numero del sistema.
"""
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib.colors import HexColor, white
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import (SimpleDocTemplate, Paragraph, Spacer, Table,
                                TableStyle, HRFlowable)

ACCENT = HexColor('#1a5276')
GREY = HexColor('#f2f4f6')
OUT = 'videos_tutoriales/planilla_conteo_fisico_acroactivo.pdf'

TITLE = ParagraphStyle('t', fontName='Helvetica-Bold', fontSize=15, textColor=ACCENT, spaceAfter=2*mm)
SUB = ParagraphStyle('s', fontName='Helvetica', fontSize=9.5, textColor=HexColor('#555555'), spaceAfter=4*mm)
H2 = ParagraphStyle('h2', fontName='Helvetica-Bold', fontSize=11, textColor=ACCENT, spaceBefore=5*mm, spaceAfter=2*mm)
BODY = ParagraphStyle('b', fontName='Helvetica', fontSize=9.5, leading=13)
SMALL = ParagraphStyle('sm', fontName='Helvetica', fontSize=8, textColor=HexColor('#666666'), leading=10)

# (familia, [(ficha, stock_sistema), ...])  -- stock al 03/12/2026
FAMILIAS = [
    ('ALAS DE POLLO - CAJA 15 KG', [('CAJA SOY ALAS X15KG', 5), ('CAJA ALAS AVEGUAY A X15KG', 0)]),
    ('ALAS / ALITAS - ENVASES CHICOS (1/5/10 kg)', [('ALAS SAB. BARBACOA X1KG NOELMA', 1), ('ALAS X10KG', 0),
        ('ALAS X5KG', 0), ('ALITAS AL OREGANO Y LIMON', 0), ('ALITAS AL PIMENTON IQF X1KG', 0),
        ('CAJA SANTA ANA ALAS X10KG', 0)]),
    ('PATA MUSLO - CAJA 15 KG', [('CAJA SOY DE PATA MUSLO IQF X15KG', 12), ('CAJA SSEBA PATA MUSLO X15KG', 0),
        ('CAJA PATA MUSLO SSEBA X15KG', 0), ('CAJA PATA MUSLO AVEGUAY X15KG', 0),
        ('PATA MUSLO AVEGUAY X15KG', 0), ('CAJA PATA MUSLO CADERA IQF X15KG 3A', 0),
        ('CAJA PATA MUSLO NOELMA X15KG', 0), ('CAJA PATA MUSLO X15KG', 0), ('ZZ PATA MUSLO X10KG', 0)]),
    ('PATA MUSLO - ENVASES CHICOS (3/4/5/12 kg y media cadera)',
        [('PATA MUSLO MEDIA CADERA X3KG', 1), ('PATA MUSLO DE POLLO X3KG', 0), ('PATA MUSLO X3KG', 0),
         ('PATA MUSLO MEDIA CADERA X12KG', 0), ('PATA MUSLO X5KG', 0), ('PATA MUSLO X4KG', 0),
         ('PATA MUSLO DE POLLO X12KG', 0), ('PATA MUSLO X12KG', 0)]),
    ('MUSLO (solo muslo)', [('MUSLO DE POLLO X3KG', 1), ('MUSLO DE POLLO X12KG', 0), ('CAJA MUSLO DE POLLO X12KG', 0)]),
    ('MILANESAS DE POLLO (todas las presentaciones)',
        [('MILANESAS DE POLLO NOELMA X6KG', 7), ('SOY MILANESA X10KG', 4), ('MILANESA CLASICA X1KG', 0),
         ('CAJA DE SOY MILANESA X10KG', 0), ('CAJA MILANESA CLASICA X5KG', 0), ('SOY MILANESA X2KG', 0)]),
    ('SUPREMA / PECHUGA EN CAJA (15/20 kg y bloque)',
        [('CAJA SUPREMA AVEGUAY IQF X15KG', 7), ('SUPREMA NOELMA IQF X15KG', 6),
         ('CAJA DE SUPREMA CALIBRADA AVEGUAY X15KG', 0), ('CAJA SUPREMA NOELMA IQF X15KG', 0),
         ('CAJA OPT SUPREMA X20KG', 0), ('OPT SUPREMA BLOQUE 4Bx5KG', 0), ('SUPREMA PECHUGA X20KG', 0),
         ('SUPREMA X5KG OPT', 0)]),
    ('FILET DE PECHUGA', [('FILET PECHUGA NOELMA X12KG', 0), ('CAJA FILET DE PECHUGA X15KG AVEGUAY', 0),
        ('FILET PECHUGA X5KG', 0), ('FILET DE PECHUGA X3KG', 0)]),
    ('MEDALLON JAMON Y QUESO (todas las presentaciones)',
        [('MEDALLON JAMON Y QUESO CALISA X5KG', 5), ('MEDALLON DE JAMON Y QUESO CALISA X1KG', 3),
         ('MEDALLONES IQF X1KG', 3), ('CAJA DE MEDALLON JYQ CALISA X5KG', 0),
         ('CAJA DE MEDALLON TIER JYQ X5KG', 0), ('MEDALLON TIER JYQ X1KG', 0),
         ('MEDALLON ROBOZADO DE POLLO CALISA X1KG', 0), ('MEDALLON X5KG', 0)]),
    ('MEDALLON DE POLLO / ESPINACA (cajas y kg)',
        [('MEDALLON ESPINACA Y QUESO X1KG', 1), ('CAJA MEDALLON DE POLLO CALISA X6KG', 0),
         ('CAJA MEDALLON DE POLLO NOELMA X6KG', 0), ('MEDALLON DE POLLO NOELMA X6KG', 0),
         ('CAJA DE MEDALLON ESPINACA Y QUESO X5KG', 0), ('ZZ MEDALLON DE POLLO CALISA X6KG', 0)]),
    ('PATITAS (todas las presentaciones)',
        [('PATITAS REBOZADAS CRUNCH X6KG CALISA', 5), ('PATITAS CRUNCH REBOZADAS X1KG', 9),
         ('PATITAS DE POLLO X3KG', 0), ('PATITAS DE POLLO X12KG', 0), ('PATITAS NOELMA X6KG', 0)]),
    ('BIFECITOS DE POLLO', [('BIFECITOS DE POLLO X2KG', 13), ('BIFECITOS DE POLLO X12KG', 3),
        ('BIFES DE PECHUGA LAS CAMELIAS X1KG', 0), ('ZZ BIFECITOS X10KG', 0)]),
    ('NUGGETS / BASTONES / BOCADITOS',
        [('BASTONES CHICHEN FINGER X1KG', 5), ('BASTONES CHICHEN FINGER X5KG', 0),
         ('NUGGETS CALISA X1KG', 0), ('NUGGETS X1KG', 0), ('BOCADITO RICASAORIO X1KG', 0),
         ('CAJA BOCADITO RICOSAURIO X8KG 3A', 0), ('ZZ BASTONCITOS', 0)]),
    ('CARCASA', [('CAJA CARCASA OPT X15KG', 4), ('CARCASA NOELMA X15KG', 0), ('CARCASA X20KG', 0)]),
    ('COGOTE', [('CAJA DE COGOTE AVEGUAY X15KG', 0), ('COGOTE AVEGUAY X15KG', 0)]),
    ('HIGADO', [('CAJA HIGADO X15KG AVEGUAY', 0), ('CAJA DE HIGADO NOELMA X20KG', 0),
        ('HIGADO LAS CAMELIAS X15KG', 0), ('HIGADO X1KG', 0), ('ZZ HIGADO NOELMA X20KG', 0)]),
    ('MENUDOS', [('CAJA DE MENUDOS X20KG', 0), ('MENUDOS NOELMA X20KG', 0), ('MENUDOS X2KG', 0), ('MENUDOS X2KG (2)', 0)]),
    ('CARNE MOLIDA / PICADA', [('MOLIDA X20KG', 4), ('MOLIDA COMUN NOELMA X20KG', 0), ('CARNE PICADA DE POLLO X500G', 0)]),
    ('POLLO ENTERO Nro 8', [('CAJA DE POLLO AVEGUAY N8', 0), ('CAJA DE POLLO ENERCOP N8', 0),
        ('CAJA DE POLLO ENTERO N8 PIUGUSTO (caja)', 0), ('CAJA POLLO ENTERO N8 PIUGUSTO', 0),
        ('CAJA DE POLLO ENTERO N8 NOELMA', 0), ('CAJA DE POLLO SSEBA N8', 0), ('POLLO AVEGUAY NRO 8', 0),
        ('POLLO NUMERO 8', 0), ('POLLO SOY CHU NUMERO 8', 0), ('POLLO SSEBA NRO 8', 0), ('POLLO N8 NOELMA X20KG', 0)]),
    ('POLLO ENTERO Nro 9', [('CAJA DE POLLO AVEGUAY N9', 0), ('CAJA DE POLLO ENERCOP N9', 0),
        ('CAJA DE POLLO ENTERO N9 PIUGUSTO', 0), ('CAJA POLLO ENTERO N9 PIUGUSTO', 0),
        ('POLLO AVEGUAY NRO 9', 0), ('POLLO ENTERO N9 NOELMA X20KG', 0)]),
    ('POLLO ENTERO Nro 10 / suelto', [('CAJA DE POLLO ENERCOP N10', 0), ('POLLO N10 NOELMA X20KG', 0),
        ('POLLO SUELTO UNIDAD', 2), ('POLLO NOELMA UNIDAD', 0)]),
    ('TROZADO', [('CAJA TROZADO CALIDAD C X20KG NOELMA', 0), ('TROZADO X10KG', 0), ('TROZADO X2,5KG', 0),
        ('ZZ POLLO ENTERO PIUGUSTO', 0)]),
    ('EMBUTIDOS Y OTROS POLLO', [('CHORIZO DE POLLO IQF X1KG', 9), ('HAMBURGUESAS IQF X1KG', 0),
        ('ALBONDIGAS DE POLLO X1KG', 0), ('TULIPAS IQF X1KG NOELMA', 1)]),
    ('ALMACEN - ALIMENTOS', [('YERBA RELUMBRON X1KG', 150), ('BIFECITOS DE POLLO X12KG (ver arriba)', None),
        ('CHORIZO (ver arriba)', None), ('FIDEO SPAGHETTI X500G', 4), ('VINAGRE DE ALCOL MAROLIO X500G', 3),
        ('ARROZ 0000 X1KG', 0), ('AZUCAR LOS 4 X1KG', 0), ('AZUCAR SYL X1KG', 0),
        ('CHOCLO AMARILLO X300G', 0), ('DULCE DE BATATA X500G', 0), ('FIDEO CODITO X500G', 0),
        ('FIDEO MOSTACHOL RAYADO X500G', 0), ('FIDEO TIRABUZON', 0), ('POLENTA X1KG LA MOROCHA', 0),
        ('PURE DE TOMATE X520G', 0), ('YERBA CACHAMATE HIERBAS X500G', 0), ('YERBA CACHAMATE ROSA X500G', 0),
        ('YERBA ROSAMONTE X1KG', 0)]),
]

def familia_table(nombre, fichas):
    data = [['Fichas del sistema que son esta misma mercaderia', 'Sistema', '', '']]
    total = 0
    for f, s in fichas:
        if s is None:
            continue
        total += s
        data.append(['   ' + f, str(int(s)), '', ''])
    data.append(['TOTAL SISTEMA (suma de las fichas)', str(total), 'CONTEO FISICO:', '        '])
    t = Table(data, colWidths=[95*mm, 20*mm, 30*mm, 25*mm])
    style = [
        ('BACKGROUND', (0,0), (-1,0), ACCENT), ('TEXTCOLOR', (0,0), (-1,0), white),
        ('FONTNAME', (0,0), (-1,0), 'Helvetica-Bold'), ('FONTSIZE', (0,0), (-1,-1), 8),
        ('FONTNAME', (0,-1), (1,-1), 'Helvetica-Bold'),
        ('BACKGROUND', (0,-1), (-1,-1), GREY),
        ('FONTNAME', (2,-1), (3,-1), 'Helvetica-Bold'),
        ('GRID', (0,0), (-1,-1), 0.4, HexColor('#bbbbbb')),
        ('ALIGN', (1,0), (1,-1), 'CENTER'),
        ('TOPPADDING', (0,0), (-1,-1), 2), ('BOTTOMPADDING', (0,0), (-1,-1), 2),
        ('SPAN', (0,0), (1,0)),
    ]
    for i in range(1, len(data)-1):
        if i % 2 == 0:
            style.append(('BACKGROUND', (0,i), (-1,i), GREY))
    t.setStyle(TableStyle(style))
    return t

doc = SimpleDocTemplate(OUT, pagesize=A4, leftMargin=18*mm, rightMargin=18*mm,
                        topMargin=15*mm, bottomMargin=15*mm, title='Planilla conteo fisico - Acro Activo')
story = [
    Paragraph('DISTRIBUIDORA ACRO ACTIVO', SUB),
    Paragraph('Planilla de conteo fisico por producto', TITLE),
    Paragraph('Fecha de la planilla: 03/12/2026 &nbsp;&nbsp;|&nbsp;&nbsp; Conteo realizado por: ________________ &nbsp;&nbsp; Fecha conteo: ____/____/____', SUB),
    HRFlowable(width='100%', thickness=1, color=ACCENT, spaceAfter=4*mm),
    Paragraph('Como contar', H2),
    Paragraph('El sistema tiene varias fichas para la misma mercaderia (SOY, AVEGUAY, SSEBA, CAJA...). '
              'Cuente el <b>producto fisico una sola vez por familia</b> — no importa la etiqueta de la ficha. '
              'Escriba el total contado en la columna CONTEO FISICO de la fila gris. '
              'La diferencia entre el total del sistema y su conteo es el desfase real.', BODY),
    Spacer(1, 2*mm),
]
for nombre, fichas in FAMILIAS:
    story.append(Paragraph(nombre, H2))
    story.append(familia_table(nombre, fichas))
    story.append(Spacer(1, 2*mm))
story.append(Spacer(1, 4*mm))
story.append(HRFlowable(width='100%', thickness=1, color=ACCENT, spaceAfter=3*mm))
story.append(Paragraph('Notas del conteo (roturas, mercaderia sin registrar, dudas):', BODY))
for _ in range(3):
    story.append(Spacer(1, 6*mm))
    story.append(HRFlowable(width='100%', thickness=0.5, color=HexColor('#999999')))
story.append(Spacer(1, 4*mm))
story.append(Paragraph('Al terminar: pase los conteos y se ajusta cada familia con movimiento auditado '
                       '(queda registrado quien ajusto y por que).', SMALL))
doc.build(story)
print('OK ->', OUT)
