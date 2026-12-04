# -*- coding: utf-8 -*-
"""Informe Nro 10 - ventas dia por dia de pata muslo y alas (27/11 al 04/12), Acro Activo."""
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib.colors import HexColor, white
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import (SimpleDocTemplate, Paragraph, Spacer, Table,
                                TableStyle, HRFlowable)

ACCENT = HexColor('#1a5276'); GREY = HexColor('#f2f4f6'); WARN = HexColor('#fdf3e7')
OK = HexColor('#e8f6ec')
OUT = 'videos_tutoriales/informe_ventas_diarias_patamuslo_alas.pdf'
TITLE = ParagraphStyle('t', fontName='Helvetica-Bold', fontSize=15, textColor=ACCENT, spaceAfter=2*mm)
SUB = ParagraphStyle('s', fontName='Helvetica', fontSize=9.5, textColor=HexColor('#555555'), spaceAfter=4*mm)
H2 = ParagraphStyle('h2', fontName='Helvetica-Bold', fontSize=11, textColor=ACCENT, spaceBefore=5*mm, spaceAfter=2*mm)
BODY = ParagraphStyle('b', fontName='Helvetica', fontSize=10, leading=14)

def tabla(data, widths, resaltar=None, okrows=None, last_bold=True):
    t = Table(data, colWidths=widths)
    st = [('BACKGROUND',(0,0),(-1,0),ACCENT),('TEXTCOLOR',(0,0),(-1,0),white),
          ('FONTNAME',(0,0),(-1,0),'Helvetica-Bold'),('FONTSIZE',(0,0),(-1,-1),8.5),
          ('GRID',(0,0),(-1,-1),0.4,HexColor('#bbbbbb')),
          ('ALIGN',(2,1),(-1,-1),'RIGHT'),
          ('TOPPADDING',(0,0),(-1,-1),3),('BOTTOMPADDING',(0,0),(-1,-1),3)]
    for i in range(1,len(data)):
        if i%2==0: st.append(('BACKGROUND',(0,i),(-1,i),GREY))
    if resaltar:
        for r in resaltar: st += [('BACKGROUND',(0,r),(-1,r),WARN),('FONTNAME',(0,r),(-1,r),'Helvetica-Bold')]
    if okrows:
        for r in okrows: st += [('BACKGROUND',(0,r),(-1,r),OK)]
    if last_bold:
        st += [('BACKGROUND',(0,-1),(-1,-1),HexColor('#dce9f5')),('FONTNAME',(0,-1),(-1,-1),'Helvetica-Bold')]
    t.setStyle(TableStyle(st)); return t

doc = SimpleDocTemplate(OUT, pagesize=A4, leftMargin=18*mm, rightMargin=18*mm,
    topMargin=15*mm, bottomMargin=15*mm, title='Ventas dia por dia pata muslo y alas - Acro Activo')
story = [
    Paragraph('DISTRIBUIDORA ACRO ACTIVO - Informe Nro 10', SUB),
    Paragraph('Cantidades vendidas dia por dia: Pata Muslo y Alas', TITLE),
    Paragraph('Periodo: 27/11 al 04/12/2026 - Fuente: tickets confirmados + cuentas corrientes del sistema', SUB),
    HRFlowable(width='100%', thickness=1, color=ACCENT, spaceAfter=4*mm),

    Paragraph('Como se lee esto (en criollo)', H2),
    Paragraph('Para cada dia va <b>cuantas cajas salieron con ticket</b> (vendidas y cobradas ahi mismo) '
              'y <b>cuantas salieron fiadas</b> (se las llevaron y pagan despues, con cuenta corriente). '
              'Las dos cosas son mercaderia que salio del deposito — la diferencia es que la fiada '
              'todavia no entro plata a la caja.', BODY),

    Paragraph('PATA MUSLO - CAJA SOY IQF X15KG ($43.000 la caja)', H2),
    tabla([
        ['Dia','Tickets','Vendidas','Plata vendida','Fiadas','Plata fiada','Total cajas'],
        ['Vie 27/11','10','11','$473.000','-','-','11'],
        ['Sab 28/11','19','38','$1.634.000','8','$344.000','46'],
        ['Dom 29/11','-','-','-','-','-','0 (cerrado)'],
        ['Lun 30/11','16','20','$860.000','-','-','20'],
        ['Mar 01/12','14','40','$1.720.000','1','$43.000','41'],
        ['Mie 02/12','7','8','$344.000','6','$258.000','14'],
        ['Jue 03/12','6','8','$344.000','-','-','8'],
        ['Vie 04/12','-','-','-','-','-','0 (al cierre)'],
        ['TOTAL','72 tickets','125','$5.375.000','15','$645.000','140'],
    ], [20*mm, 18*mm, 20*mm, 28*mm, 18*mm, 28*mm, 28*mm]),
    Spacer(1,2*mm),
    Paragraph('El 28/11 y el 01/12 fueron los dias fuertes (46 y 41 cajas). El 02/12 salieron pocas '
              'por caja pero muchas por fiado — es el dia que en la planilla vieja parecia "raro" '
              'porque la plata que entro era de cobros viejos, no de esas cajas.', BODY),
    Spacer(1,2*mm),
    Paragraph('<b>Stock dia por dia</b> (apertura, movimientos y cierre segun Movimientos de Stock):', BODY),
    tabla([
        ['Dia','Apertura','Carga/Ajuste','Vendidas','Fiadas','Devueltas','Cierre'],
        ['Vie 27/11','0','+150 (carga)','-11','-','-','139'],
        ['Sab 28/11','139','-','-38','-8','-','93'],
        ['Dom 29/11','93','-','-','-','-','93'],
        ['Lun 30/11','93','-','-22','-','+2 (2 anulac.)','73'],
        ['Mar 01/12','73','-','-42','-1','+2 (1 anulac.)','32'],
        ['Mie 02/12','32','-','-8','-6','-','18'],
        ['Jue 03/12','18','-10 (conteo)','-8','-','-','0'],
        ['Vie 04/12','0','-','-','-','-','0'],
    ], [22*mm, 20*mm, 30*mm, 22*mm, 20*mm, 30*mm, 20*mm], resaltar=[7]),
    Spacer(1,2*mm),
    Paragraph('Aca se ve la foto completa: la mercaderia bajo de 150 a 0 en una semana. '
              'El ajuste de -10 del 03/12 NO fue una venta — es el faltante real (salieron '
              'sin ticket ni fiado). Las anulaciones (+2 y +2) son mercaderia que volvio '
              'al deposito correctamente.', BODY),

    Paragraph('ALAS - CAJA SOY X15KG ($42.000 la caja)', H2),
    tabla([
        ['Dia','Tickets','Vendidas','Plata vendida','Fiadas','Plata fiada','Total cajas'],
        ['Vie 27/11','8','9','$378.000','-','-','9'],
        ['Sab 28/11','10','19','$798.000','3','$126.000','22'],
        ['Dom 29/11','-','-','-','-','-','0 (cerrado)'],
        ['Lun 30/11','7','7','$294.000','-','-','7'],
        ['Mar 01/12','8','17','$714.000','1','$42.000','18'],
        ['Mie 02/12','2','2','$84.000','3','$126.000','5'],
        ['Jue 03/12','6','9','$378.000','-','-','9'],
        ['Vie 04/12','2','3','$126.000','-','-','3'],
        ['TOTAL','43 tickets','66','$2.772.000','7','$294.000','73'],
    ], [20*mm, 18*mm, 20*mm, 28*mm, 18*mm, 28*mm, 28*mm]),
    Spacer(1,2*mm),
    Paragraph('<b>Stock dia por dia</b> (apertura, movimientos y cierre segun Movimientos de Stock):', BODY),
    tabla([
        ['Dia','Apertura','Carga/Ajuste','Vendidas','Fiadas','Devueltas','Cierre'],
        ['Vie 27/11','0','+80 (carga)','-9','-','-','71'],
        ['Sab 28/11','71','-','-19','-3','-','49'],
        ['Dom 29/11','49','-','-','-','-','49'],
        ['Lun 30/11','49','-','-7','-','-','42'],
        ['Mar 01/12','42','-','-17','-1','-','24'],
        ['Mie 02/12','24','-','-2','-3','-','19'],
        ['Jue 03/12','19','+1 neto (ver nota)','-9','-','-','11'],
        ['Vie 04/12','11','-','-3','-','-','8'],
    ], [22*mm, 20*mm, 30*mm, 22*mm, 20*mm, 30*mm, 20*mm], okrows=[7]),
    Spacer(1,2*mm),
    Paragraph('El 03/12 hubo dos ajustes manuales: a la manana se ajusto -10 por el primer '
              'conteo (8 cajas, solo camara) y a la tarde +11 por el segundo conteo (13 cajas, '
              'camara + heladera) — el faltante era mercaderia que estaba en la heladera. '
              'El stock cerro en 11 y el 04/12 se vendieron 3 mas: quedan 8.', BODY),

    Paragraph('Resumen de la semana (los dos productos juntos)', H2),
    tabla([
        ['','Pata muslo','Alas','Total'],
        ['Cajas vendidas (cobradas)','125','66','191'],
        ['Plata cobrada','$5.375.000','$2.772.000','$8.147.000'],
        ['Cajas fiadas','15','7','22'],
        ['Plata fiada','$645.000','$294.000','$939.000'],
        ['Total cajas que salieron','140','73','213'],
    ], [50*mm, 38*mm, 38*mm, 38*mm], last_bold=True),
    Spacer(1,2*mm),
    Paragraph('<b>De las 213 cajas que salieron, 191 ya estan cobradas ($8.147.000) y 22 quedaron '
              'fiadas ($939.000)</b> — de esas fiadas, gran parte ya se cobro despues (Polleria Aguila, '
              'Marisa Orquera, La Terraza pagaron); quedan debiendo Ariadna Arias, Braian Montenegro, '
              'SUFI y Gabriel Delevery.', BODY),
    Spacer(1,2*mm),
    Paragraph('Nota: las cantidades cuadran con los Movimientos de Stock del periodo — cada caja '
              'vendida descuenta una unidad del stock automaticamente, y cada fiada tambien. '
              'Por eso el faltante de ~10 cajas de pata muslo (Informe Nro 9) no aparece aca: '
              'esas salieron sin ningun registro.', BODY),
]
doc.build(story)
print('OK ->', OUT)
