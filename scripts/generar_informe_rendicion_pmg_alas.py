# -*- coding: utf-8 -*-
"""Informe Nro 8 - rendicion de ventas pata muslo y alas (carga 27/11), Acro Activo."""
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib.colors import HexColor, white
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import (SimpleDocTemplate, Paragraph, Spacer, Table,
                                TableStyle, HRFlowable)

ACCENT = HexColor('#1a5276'); GREY = HexColor('#f2f4f6'); WARN = HexColor('#fdf3e7')
OUT = 'videos_tutoriales/informe_rendicion_patamuslo_alas.pdf'
TITLE = ParagraphStyle('t', fontName='Helvetica-Bold', fontSize=15, textColor=ACCENT, spaceAfter=2*mm)
SUB = ParagraphStyle('s', fontName='Helvetica', fontSize=9.5, textColor=HexColor('#555555'), spaceAfter=4*mm)
H2 = ParagraphStyle('h2', fontName='Helvetica-Bold', fontSize=11, textColor=ACCENT, spaceBefore=5*mm, spaceAfter=2*mm)
BODY = ParagraphStyle('b', fontName='Helvetica', fontSize=10, leading=14)

def tabla(data, widths, resaltar=None):
    t = Table(data, colWidths=widths)
    st = [('BACKGROUND',(0,0),(-1,0),ACCENT),('TEXTCOLOR',(0,0),(-1,0),white),
          ('FONTNAME',(0,0),(-1,0),'Helvetica-Bold'),('FONTSIZE',(0,0),(-1,-1),8.5),
          ('GRID',(0,0),(-1,-1),0.4,HexColor('#bbbbbb')),
          ('TOPPADDING',(0,0),(-1,-1),3),('BOTTOMPADDING',(0,0),(-1,-1),3)]
    for i in range(1,len(data)):
        if i%2==0: st.append(('BACKGROUND',(0,i),(-1,i),GREY))
    if resaltar:
        for r in resaltar: st += [('BACKGROUND',(0,r),(-1,r),WARN),('FONTNAME',(0,r),(-1,r),'Helvetica-Bold')]
    t.setStyle(TableStyle(st)); return t

doc = SimpleDocTemplate(OUT, pagesize=A4, leftMargin=18*mm, rightMargin=18*mm,
    topMargin=15*mm, bottomMargin=15*mm, title='Rendicion pata muslo y alas - Acro Activo')
story = [
    Paragraph('DISTRIBUIDORA ACRO ACTIVO - Informe Nro 8', SUB),
    Paragraph('Rendicion de la mercaderia cargada el 27/11: Pata Muslo y Alas', TITLE),
    Paragraph('Periodo: 27/11 al 03/12/2026 - Fuente: tickets y fiados auditados del sistema', SUB),
    HRFlowable(width='100%', thickness=1, color=ACCENT, spaceAfter=4*mm),

    Paragraph('Como se lee esto (en criollo)', H2),
    Paragraph('El 27/11 a la noche se tipearon <b>150 cajas de pata muslo y 80 de alas</b>. '
              'Aca va caja por caja a donde salio cada una y cuanta plata tiene que rendirse.', BODY),

    Paragraph('PATA MUSLO - CAJA SOY IQF X15KG', H2),
    tabla([
        ['Que paso','Cajas','Plata'],
        ['Entraron (carga del 27/11)', '+150', '-'],
        ['Vendidas con ticket (124, incl. venta de la tarde)', '-124', '$5.332.000'],
        ['Llevadas fiadas (cuenta corriente)', '-15', 'ver abajo'],
        ['Devueltas por anulaciones', '+4', '(ya descontadas arriba)'],
        ['Tenia que quedar', '11', '-'],
        ['Hay en el deposito (conteo Yasmin 17:19)', '2', '-'],
        ['Stock actual del sistema (venta #7384 18:52)', '1', '-'],
        ['FALTAN sin explicacion', '9-10', '~$400.000 a precio de venta'],
    ], [85*mm, 22*mm, 63*mm], resaltar=[6]),
    Spacer(1,2*mm),
    Paragraph('La plata de las 124 vendidas, por medio de pago:', BODY),
    tabla([
        ['Medio de pago','Cajas','Plata cobrada'],
        ['Efectivo','58','$2.494.000'],
        ['Mercado Pago','44','$1.892.000'],
        ['Combinado (efvo+MP)','19','$817.000'],
        ['Tarjeta debito Visa','3','$129.000'],
    ], [60*mm, 20*mm, 90*mm]),
    Paragraph('Los fiados (llevaron sin pagar):', BODY),
    tabla([
        ['Quien se lo llevo','Cajas','Plata','Estado'],
        ['Marisa Orquera Tigre','4','$172.000','PAGO'],
        ['Polleria Aguila','8','$344.000','PAGO'],
        ['Ariadna Arias','1','$43.000','DEBE'],
        ['Braian Montenegro Carniceria','1','$43.000','DEBE'],
        ['SUFI','1','$43.000','DEBE'],
    ], [70*mm, 18*mm, 30*mm, 52*mm]),

    Paragraph('ALAS - CAJA SOY X15KG', H2),
    tabla([
        ['Que paso','Cajas','Plata'],
        ['Entraron (carga del 27/11)', '+80', '-'],
        ['Vendidas con ticket hasta el conteo (17:19)', '-61', '$2.562.000'],
        ['Llevadas fiadas', '-7', 'ver abajo'],
        ['Tenia que quedar', '12', '-'],
        ['Hay en el deposito (conteo Yasmin 17:19)', '13', '-'],
        ['Diferencia', '+1', 'OK - cierra'],
        ['Stock actual del sistema (vendio 2 mas, #7373)', '11', '-'],
    ], [85*mm, 22*mm, 63*mm], resaltar=[6]),
    Spacer(1,2*mm),
    Paragraph('La plata de las alas vendidas, por medio de pago:', BODY),
    tabla([
        ['Medio de pago','Cajas','Plata cobrada'],
        ['Efectivo','31','$1.302.000'],
        ['Mercado Pago','21','$882.000'],
        ['Combinado (efvo+MP)','9','$378.000'],
        ['Tarjeta','2','$84.000'],
    ], [60*mm, 20*mm, 90*mm]),
    Paragraph('Fiados de alas: Polleria Aguila x3 ($126.000 PAGO), Marisa Orquera Tigre x3 ($126.000 PAGO), SUFI x1 ($42.000 DEBE).', BODY),

    Paragraph('LO QUE HAY QUE RENDIR HOY', H2),
    tabla([
        ['Concepto','Plata'],
        ['Pata muslo vendidas (125, incl. #7384)','$5.375.000'],
        ['Alas vendidas (63, incl. 2 post-conteo)','$2.646.000'],
        ['Fiados de ambos ya COBRADOS','$768.000'],
        ['TOTAL QUE DEBERIA ESTAR COBRADO','$8.789.000'],
        ['Fiados que todavia DEBEN (3 cuentas)','$171.000 a cobrar'],
        ['Cajas de pata muslo sin registro (9-10)','~$400.000 de mercaderia perdida'],
    ], [110*mm, 60*mm], resaltar=[4,6]),

    Paragraph('En criollo', H2),
    Paragraph('De la mercaderia del 27/11 tienen que estar contabilizados '
              '<b>$8.789.000</b> (entre caja, Mercado Pago y tarjetas) mas '
              '<b>$171.000 que todavia deben</b> Ariadna Arias, Braian Montenegro y SUFI. '
              'Las alas cierran perfecto (entraron 80, salieron 68 con registro, quedaron 13). '
              'El unico agujero es el pata muslo: <b>9-10 cajas salieron sin que nadie las anotara</b> '
              '- eso es mercaderia por ~$400.000 que no tiene ticket ni fiado. '
              'Todas las anulaciones devolvieron el stock bien; todas las ventas se cobraron a '
              '$43.000/$42.000 que es el precio correcto.', BODY),
]
doc.build(story)
print('OK ->', OUT)
