# -*- coding: utf-8 -*-
"""Detalle de tickets del 28/11 que vendieron CAJA PATA MUSLO SOY X15KG - Acro Activo."""
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib.colors import HexColor, white
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import (SimpleDocTemplate, Paragraph, Spacer, Table,
                                TableStyle, HRFlowable)

ACCENT = HexColor('#1a5276'); GREY = HexColor('#f2f4f6')
OUT = 'videos_tutoriales/tickets_patamuslo_28-11.pdf'
TITLE = ParagraphStyle('t', fontName='Helvetica-Bold', fontSize=15, textColor=ACCENT, spaceAfter=2*mm)
SUB = ParagraphStyle('s', fontName='Helvetica', fontSize=9.5, textColor=HexColor('#555555'), spaceAfter=4*mm)
H2 = ParagraphStyle('h2', fontName='Helvetica-Bold', fontSize=11, textColor=ACCENT, spaceBefore=5*mm, spaceAfter=2*mm)
BODY = ParagraphStyle('b', fontName='Helvetica', fontSize=10, leading=14)

def tabla(data, widths, last_bold=True):
    t = Table(data, colWidths=widths)
    st = [('BACKGROUND',(0,0),(-1,0),ACCENT),('TEXTCOLOR',(0,0),(-1,0),white),
          ('FONTNAME',(0,0),(-1,0),'Helvetica-Bold'),('FONTSIZE',(0,0),(-1,-1),9),
          ('GRID',(0,0),(-1,-1),0.4,HexColor('#bbbbbb')),
          ('ALIGN',(2,1),(-1,-1),'RIGHT'),
          ('TOPPADDING',(0,0),(-1,-1),3),('BOTTOMPADDING',(0,0),(-1,-1),3)]
    for i in range(1,len(data)):
        if i%2==0: st.append(('BACKGROUND',(0,i),(-1,i),GREY))
    if last_bold:
        st += [('BACKGROUND',(0,-1),(-1,-1),HexColor('#dce9f5')),('FONTNAME',(0,-1),(-1,-1),'Helvetica-Bold')]
    t.setStyle(TableStyle(st)); return t

doc = SimpleDocTemplate(OUT, pagesize=A4, leftMargin=18*mm, rightMargin=18*mm,
    topMargin=15*mm, bottomMargin=15*mm, title='Tickets pata muslo 28/11 - Acro Activo')
story = [
    Paragraph('DISTRIBUIDORA ACRO ACTIVO', SUB),
    Paragraph('Detalle de tickets - Pata Muslo SOY X15KG', TITLE),
    Paragraph('Sabado 28/11/2026 - $43.000 la caja - Solo lineas de pata muslo de cada ticket', SUB),
    HRFlowable(width='100%', thickness=1, color=ACCENT, spaceAfter=4*mm),

    Paragraph('Tickets de venta (cobrados)', H2),
    tabla([
        ['Ticket','Hora','Cajas','Precio','Subtotal','Medio de pago','Total del ticket'],
        ['#7179','08:19','4','$43.000','$172.000','Efectivo','$172.000'],
        ['#7186','11:08','1','$43.000','$43.000','Mercado Pago','$43.000'],
        ['#7197','11:51','2','$43.000','$86.000','Efectivo','$86.000'],
        ['#7202','17:56','1','$43.000','$43.000','Efectivo','$43.000'],
        ['#7205','19:21','1','$43.000','$43.000','Mercado Pago','$43.000'],
        ['#7207','19:22','2','$43.000','$86.000','Efectivo','$86.000'],
        ['#7208','19:42','1','$43.000','$43.000','Mercado Pago','$93.000'],
        ['#7212','21:02','1','$43.000','$43.000','Combinado','$85.000'],
        ['#7213','21:03','2','$43.000','$86.000','Combinado','$86.000'],
        ['#7215','21:04','2','$43.000','$86.000','Combinado','$128.000'],
        ['#7216','21:04','2','$43.000','$86.000','Combinado','$86.000'],
        ['#7217','21:07','7','$43.000','$301.000','Efectivo','$1.083.000'],
        ['#7220','21:09','1','$43.000','$43.000','Mercado Pago','$43.000'],
        ['#7221','21:09','2','$43.000','$86.000','Mercado Pago','$128.000'],
        ['#7222','21:10','1','$43.000','$43.000','Mercado Pago','$85.000'],
        ['#7223','21:11','1','$43.000','$43.000','Mercado Pago','$85.000'],
        ['#7224','21:11','1','$43.000','$43.000','Mercado Pago','$43.000'],
        ['#7225','21:12','5','$43.000','$215.000','Mercado Pago','$803.000'],
        ['#7226','21:12','1','$43.000','$43.000','Mercado Pago','$85.000'],
        ['TOTAL','19 tickets','38 cajas','','$1.634.000','',''],
    ], [20*mm, 16*mm, 16*mm, 22*mm, 26*mm, 34*mm, 30*mm]),
    Spacer(1,2*mm),
    Paragraph('La columna "Subtotal" es lo que el ticket cobro por pata muslo. "Total del ticket" es '
              'el comprobante completo (cuando es mayor, el cliente se llevo otras cosas ademas de '
              'pata muslo — por ejemplo el #7217, $1.083.000 en total, llevaba otros productos).', BODY),

    Paragraph('Fiados del dia (se llevaron sin pagar - cuenta corriente)', H2),
    tabla([
        ['Cuenta','Hora','Cliente','Cajas','Subtotal','Estado'],
        ['Cta 378','08:22','Ariadna Arias','1','$43.000','Pagada despues'],
        ['Cta 379','09:04','Polleria Aguila','7','$301.000','Pagada el 02/12'],
        ['TOTAL','','','8 cajas','$344.000',''],
    ], [22*mm, 18*mm, 50*mm, 20*mm, 28*mm, 30*mm]),

    Paragraph('Cierre del dia', H2),
    tabla([
        ['Concepto','Cajas','Plata'],
        ['Vendidas con ticket (cobradas ahi)','38','$1.634.000'],
        ['Fiadas (a cobrar despues)','8','$344.000'],
        ['Mercaderia que salio del deposito','46','$1.978.000'],
    ], [80*mm, 30*mm, 40*mm]),
    Spacer(1,2*mm),
    Paragraph('Todas las cajas salieron a $43.000 — ninguna a precio raro. Las 19 ventas son tickets '
              'reales del sistema y las 2 cuentas corrientes tienen titular y ya estan pagas.', BODY),
]
doc.build(story)
print('OK ->', OUT)
