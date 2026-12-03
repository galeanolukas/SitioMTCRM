# -*- coding: utf-8 -*-
"""Informe Nro 7 - cargas manuales de stock 27/11 a 03/12, Acro Activo (emp10)."""
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib.colors import HexColor, white
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import (SimpleDocTemplate, Paragraph, Spacer, Table,
                                TableStyle, HRFlowable)

ACCENT = HexColor('#1a5276')
GREY = HexColor('#f2f4f6')
RED = HexColor('#a93226')
OUT = 'videos_tutoriales/informe_cargas_manuales_acroactivo.pdf'

TITLE = ParagraphStyle('t', fontName='Helvetica-Bold', fontSize=15, textColor=ACCENT, spaceAfter=2*mm)
SUB = ParagraphStyle('s', fontName='Helvetica', fontSize=9.5, textColor=HexColor('#555555'), spaceAfter=4*mm)
H2 = ParagraphStyle('h2', fontName='Helvetica-Bold', fontSize=11, textColor=ACCENT, spaceBefore=5*mm, spaceAfter=2*mm)
BODY = ParagraphStyle('b', fontName='Helvetica', fontSize=9.5, leading=13)
NOTE = ParagraphStyle('n', fontName='Helvetica-Oblique', fontSize=8.5, leading=11, textColor=HexColor('#555555'))

MOVIMIENTOS = [
    # (fecha, hora, producto, cant, stock_final, origen, usuario)
    ('27/11', '19:51', 'CAJA MILANESA CLASICA X5KG', '+3', '3', 'Edicion de producto'),
    ('27/11', '19:51', 'MILANESA CLASICA X 1KG', '+15', '16', 'Edicion de producto'),
    ('27/11', '19:52', 'MILANESAS DE POLLO NOELMA X 6KG', '+25', '25', 'Edicion de producto'),
    ('27/11', '19:53', 'Bastones CHICHEN FINGER x 1kg', '+5', '5', 'Edicion de producto'),
    ('27/11', '19:53', 'PATITAS REBOZADAS CRUNCH X 6KG CALISA', '+8', '9', 'Edicion de producto'),
    ('27/11', '19:55', 'MEDALLON JAMON Y QUESO CALISA X5KG', '+8', '9', 'Edicion de producto'),
    ('27/11', '19:56', 'CAJA SOY ALAS X15KG', '+80', '80', 'Edicion de producto'),
    ('27/11', '19:56', 'CAJA CARCASA OPT X15KG', '+12', '14', 'Edicion de producto'),
    ('27/11', '19:57', 'MOLIDA X20KG', '+8', '12', 'Edicion de producto'),
    ('27/11', '19:57', 'CAJA SOY DE PATA MUSLO IQF X 15KG', '+150', '150', 'Edicion de producto'),
    ('27/11', '19:58', 'CAJA SUPREMA AVEGUAY IQF X15KG', '+20', '20', 'Alta de producto'),
    ('27/11', '20:22', 'CAJA DE POLLO ENERCOP N8', '-4', '0', 'Edicion de producto'),
    ('27/11', '20:25', 'CAJA DE POLLO ENERCOP N9', '+10', '10', 'Edicion de producto'),
    ('27/11', '20:26', 'CAJA DE POLLO ENERCOP N10', '+5', '5', 'Alta de producto'),
    ('27/11', '20:52', 'Bifecitos de pollo x 2kg', '+12', '16', 'Edicion de producto'),
    ('01/12', '19:03', 'MEDALLON ESPINACA Y QUESO X1KG', '+5', '5', 'Alta de producto'),
    ('03/12', '08:36', 'CAJA SUPREMA AVEGUAY IQF X15KG', '-1', '7', 'Edicion de producto'),
    ('03/12', '08:36', 'SUPREMA NOELMA IQF X15KG', '+1', '6', 'Edicion de producto'),
    ('03/12', '08:55', 'CAJA SOY ALAS X15KG', '-10', '8', 'AJUSTE AUDITADO (conteo Yasmin)'),
    ('03/12', '09:21', 'MILANESA CLASICA X 1KG', '+1', '1', 'Edicion de producto'),
    ('03/12', '09:45', 'CAJA MILANESA CLASICA X5KG', '-1', '0', 'Edicion de producto'),
    ('03/12', '10:57', 'Bifecitos de pollo x 2kg', '+9', '13', 'Edicion de producto'),
]

def mov_table():
    data = [['Fecha', 'Hora', 'Producto', 'Cant.', 'Stock final', 'Como se cargo']]
    for f, h, p, c, s, o in MOVIMIENTOS:
        data.append([f, h, p, c, s, o])
    t = Table(data, colWidths=[14*mm, 12*mm, 82*mm, 14*mm, 18*mm, 34*mm])
    style = [
        ('BACKGROUND', (0,0), (-1,0), ACCENT), ('TEXTCOLOR', (0,0), (-1,0), white),
        ('FONTNAME', (0,0), (-1,0), 'Helvetica-Bold'), ('FONTSIZE', (0,0), (-1,-1), 8),
        ('GRID', (0,0), (-1,-1), 0.4, HexColor('#bbbbbb')),
        ('ALIGN', (3,0), (4,-1), 'CENTER'),
        ('TOPPADDING', (0,0), (-1,-1), 2.5), ('BOTTOMPADDING', (0,0), (-1,-1), 2.5),
    ]
    for i, row in enumerate(MOVIMIENTOS, start=1):
        if 'AJUSTE' in row[5]:
            style += [('BACKGROUND', (0,i), (-1,i), HexColor('#fdf3e7')),
                      ('FONTNAME', (0,i), (-1,i), 'Helvetica-Bold')]
        elif row[0] != MOVIMIENTOS[i-2][0] if i > 1 else False:
            pass
        elif i % 2 == 0:
            style.append(('BACKGROUND', (0,i), (-1,i), GREY))
    t.setStyle(TableStyle(style))
    return t

doc = SimpleDocTemplate(OUT, pagesize=A4, leftMargin=18*mm, rightMargin=18*mm,
                        topMargin=15*mm, bottomMargin=15*mm,
                        title='Cargas manuales de stock 27/11-03/12 - Acro Activo')
story = [
    Paragraph('DISTRIBUIDORA ACRO ACTIVO - Informe Nro 7', SUB),
    Paragraph('Cargas manuales de stock: 27/11 al 03/12/2026', TITLE),
    Paragraph('Fuente: registro auditado de movimientos (StockMovement) - empresa 10', SUB),
    HRFlowable(width='100%', thickness=1, color=ACCENT, spaceAfter=4*mm),
    Paragraph('Quien las hizo', H2),
    Paragraph('Los 22 movimientos figuran bajo el usuario <b>AcroActivo</b> (usuario unico del local - '
              'no permite distinguir si fue Yasmin o Cintia). Todos se hicieron <b>editando el campo '
              'stock del formulario de producto</b> ("Edicion de producto") o al dar de alta una ficha '
              '("Alta de producto"). Ninguna entrada se cargo por remito ni por el boton '
              '"Ajustar stock" (que exige motivo).', BODY),
    Paragraph('Detalle de movimientos', H2),
    mov_table(),
    Spacer(1, 2*mm),
    Paragraph('El ajuste resaltado (−10 SOY ALAS, 03/12 08:55) fue realizado desde el soporte con motivo '
              'auditado "Conteo fisico Yasmin": sistema decia 18, conteo fisico 8.', NOTE),
    Paragraph('Lo que muestra el registro', H2),
    Paragraph('La carga del <b>27/11 fue un ingreso grande de mercaderia (+338 unidades)</b>: alas +80, '
              'pata muslo +150, milanesas, supremas y bifecitos. Como se tipeo a mano por el formulario '
              'y no por remito, <b>no hay factura ni proveedor que documente las cantidades</b>: si el '
              'conteo de entrada fue incorrecto, ese error quedo dentro del stock. Es lo que se observo '
              'con las alas (sistema 80, fisico 8 en la semana) y la milanesa 1kg (agotada en sistema '
              'habiendo bolsas).', BODY),
    Paragraph('Recomendacion: cargar las entradas por <b>Remito de entrada</b> (queda factura, proveedor '
              'y fecha) o al menos por "Ajustar stock" con motivo obligatorio.', BODY),
]
doc.build(story)
print('OK ->', OUT)
