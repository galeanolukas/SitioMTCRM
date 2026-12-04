# -*- coding: utf-8 -*-
"""Detalle ticket por ticket de CAJA PATA MUSLO SOY X15KG, 27/11 al 03/12 - Acro Activo.
Filas marcadas: ANULADO (no descuenta), COBRO CC (pago de fiado: cajas ya contadas como fiadas)."""
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib.colors import HexColor, white
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import (SimpleDocTemplate, Paragraph, Spacer, Table,
                                TableStyle, HRFlowable)

ACCENT = HexColor('#1a5276'); GREY = HexColor('#f2f4f6')
ANUL = HexColor('#fadbd8'); COBRO = HexColor('#e8f6ec')
CELL = ParagraphStyle('cell', fontName='Helvetica', fontSize=8.5, leading=10)
CELLB = ParagraphStyle('cellb', fontName='Helvetica-Bold', fontSize=8.5, leading=10)
OUT = 'videos_tutoriales/tickets_patamuslo_27-11_al_03-12.pdf'
TITLE = ParagraphStyle('t', fontName='Helvetica-Bold', fontSize=15, textColor=ACCENT, spaceAfter=2*mm)
SUB = ParagraphStyle('s', fontName='Helvetica', fontSize=9.5, textColor=HexColor('#555555'), spaceAfter=4*mm)
H2 = ParagraphStyle('h2', fontName='Helvetica-Bold', fontSize=11, textColor=ACCENT, spaceBefore=5*mm, spaceAfter=2*mm)
BODY = ParagraphStyle('b', fontName='Helvetica', fontSize=10, leading=14)

PM = {'cash':'Efectivo','mp':'Mercado Pago','combined':'Combinado','card':'Tarjeta'}

# (dia_titulo, [tickets], [fiados], nota_o_None)
# ticket: (nro, hora, cajas, medio, total_ticket, marca)  marca: None|'A'|'C'
DIAS = [
('Viernes 27/11', [
 ('#7144','09:49',4,'cash',172000,'C'),('#7158','20:26',1,'mp',52000,None),
 ('#7165','20:31',1,'mp',85000,None),('#7169','20:36',1,'combined',85000,None),
 ('#7170','20:37',1,'mp',43000,None),('#7172','20:40',2,'cash',542000,None),
 ('#7173','20:41',1,'combined',85000,None),('#7174','20:41',1,'mp',43000,None),
 ('#7175','20:41',1,'cash',85000,None),('#7176','20:42',1,'mp',43000,None),
 ('#7177','20:53',1,'cash',43000,None),
], [], 'Dia de la carga de 150 cajas. A la noche salieron las primeras 11. '
       'El #7144 es el cobro de la cta 356 de Jorge Meza (fiada el 21/11) — no es venta nueva.'),
('Sabado 28/11', [
 ('#7179','08:19',4,'cash',172000,None),('#7186','11:08',1,'mp',43000,None),
 ('#7197','11:51',2,'cash',86000,None),('#7202','17:56',1,'cash',43000,None),
 ('#7205','19:21',1,'mp',43000,None),('#7207','19:22',2,'cash',86000,None),
 ('#7208','19:42',1,'mp',93000,None),('#7212','21:02',1,'combined',85000,None),
 ('#7213','21:03',2,'combined',86000,None),('#7215','21:04',2,'combined',128000,None),
 ('#7216','21:04',2,'combined',86000,None),('#7217','21:07',7,'cash',1083000,None),
 ('#7220','21:09',1,'mp',43000,None),('#7221','21:09',2,'mp',128000,None),
 ('#7222','21:10',1,'mp',85000,None),('#7223','21:11',1,'mp',85000,None),
 ('#7224','21:11',1,'mp',43000,None),('#7225','21:12',5,'mp',803000,None),
 ('#7226','21:12',1,'mp',85000,None),
], [('Cta 378','08:22','Ariadna Arias',1,'Pagada el 04/12 (ticket #7393)'),
    ('Cta 379','09:04','Polleria Aguila',7,'Pagada el 02/12 (ticket #7321)')],
 'El dia mas fuerte: 46 cajas salieron. El #7217 (7 cajas, $1.083.000 en total) y el #7225 '
 '(5 cajas, $803.000) fueron ventas grandes. 12 de los 19 tickets salieron entre 21:02 y 21:12.'),
('Domingo 29/11', [], [], 'CERRADO - sin movimiento.'),
('Lunes 30/11', [
 ('#7230','09:24',2,'mp',86000,None),('#7231','09:27',1,'cash',43000,'A'),
 ('#7232','09:29',1,'combined',43000,None),('#7235','09:58',2,'mp',194000,None),
 ('#7238','10:40',1,'card',43000,None),('#7239','10:47',1,'card',53000,None),
 ('#7240','10:52',1,'mp',43000,None),('#7244','11:38',2,'combined',86000,None),
 ('#7246','11:40',1,'cash',43000,None),('#7259','19:53',1,'cash',152000,None),
 ('#7261','20:31',1,'mp',43000,None),('#7263','20:32',1,'cash',43000,None),
 ('#7264','20:32',1,'mp',43000,None),('#7266','20:34',1,'combined',151000,None),
 ('#7269','20:39',2,'cash',86000,None),('#7270','20:45',1,'mp',162000,None),
 ('#7271','20:45',1,'cash',43000,'A'),('#7273','20:47',1,'combined',43000,None),
], [], 'Dos tickets anulados (#7231 y #7271): la mercaderia volvio al deposito — '
       'por eso cuentan como vendidas solo las confirmadas (20 cajas).'),
('Martes 01/12', [
 ('#7275','09:17',1,'cash',43000,None),('#7277','09:23',2,'combined',128000,None),
 ('#7278','09:43',1,'cash',43000,None),('#7281','10:20',3,'mp',151000,None),
 ('#7282','10:30',1,'mp',75000,None),('#7283','10:34',2,'cash',128000,None),
 ('#7285','11:10',1,'card',43000,None),('#7291','18:08',1,'cash',85000,None),
 ('#7293','18:21',1,'mp',152000,None),('#7294','18:41',2,'cash',149000,'A'),
 ('#7296','19:05',2,'mp',149000,None),('#7310','20:35',1,'cash',43000,None),
 ('#7311','20:35',1,'cash',43000,None),('#7312','20:36',20,'cash',1280000,None),
 ('#7315','21:04',3,'mp',247000,None),
], [('Cta 383','18:08','SUFI',1,'Impaga - debe $43.000 (parte pata muslo)')],
 'La venta mas grande de la semana: #7312 a las 20:36, 20 cajas de una ($860.000, ticket total '
 '$1.280.000). El #7294 se anulo y sus 2 cajas volvieron al deposito.'),
('Miercoles 02/12', [
 ('#7321','11:48',7,'combined',532000,'C'),('#7328','17:54',4,'mp',728000,'C'),
 ('#7333','19:17',2,'combined',86000,None),('#7339','20:37',1,'mp',43000,None),
 ('#7341','20:38',1,'cash',65000,None),('#7343','20:39',1,'mp',152000,None),
 ('#7344','20:39',1,'cash',43000,None),('#7345','20:54',1,'mp',43000,None),
 ('#7346','20:59',1,'cash',85000,None),
], [('Cta 384','09:47','Braian Montenegro Carniceria',1,'Impaga - debe $43.000'),
    ('Cta 385','11:49','Polleria Aguila',1,'Pagada el 03/12 (ticket #7383)'),
    ('Cta 386','17:38','Marisa Orquera Tigre',4,'Pagada el mismo dia (ticket #7328)')],
 'OJO con este dia: los tickets #7321 y #7328 NO son ventas nuevas — son cobros de fiados '
 '(la mercaderia ya salio fiada antes). Marisa Orquera se fio 4 cajas a las 17:38 y las pago '
 '16 minutos despues (#7328). Ventas reales del dia: 8 cajas.'),
('Jueves 03/12', [
 ('#7347','08:39',2,'cash',128000,None),('#7352','09:43',2,'mp',170000,None),
 ('#7353','10:20',1,'combined',85000,None),('#7361','11:48',1,'mp',96000,None),
 ('#7383','18:36',1,'combined',152000,'C'),('#7384','18:52',1,'cash',43000,None),
 ('#7390','20:07',1,'mp',43000,None),
], [], 'El #7383 es el cobro de la cta 385 de Polleria Aguila (fiada el 02/12) — no es venta nueva. '
       'Con el ultimo ticket (#7390) la ficha quedo en 0.'),
]

def tabla_tickets(filas):
    data = [['Ticket','Hora','Cajas','Subtotal pata muslo','Medio de pago','Total del ticket']]
    marcas = []
    for i,(nro,hora,cajas,pm,total,marca) in enumerate(filas, start=1):
        medio = PM[pm]
        if marca=='A': medio = 'ANULADO'
        elif marca=='C': medio = 'COBRO CC (fiado)'
        data.append([nro,hora,str(cajas),'$%s' % format(cajas*43000,',.0f').replace(',','.'),
                     medio,'$%s' % format(total,',.0f').replace(',','.')])
        if marca: marcas.append((i,marca))
    cajas_ok = sum(c for _,_,c,_,_,m in filas if m is None)
    plata_ok = sum(c*43000 for _,_,c,_,_,m in filas if m is None)
    n_ok = sum(1 for f in filas if f[5] is None)
    data.append(['TOTAL','%d tickets' % n_ok,'%d cajas' % cajas_ok,
                 '$%s' % format(plata_ok,',.0f').replace(',','.'),'(sin anulados ni cobros)',''])
    t = Table(data, colWidths=[20*mm,16*mm,16*mm,32*mm,36*mm,32*mm])
    st = [('BACKGROUND',(0,0),(-1,0),ACCENT),('TEXTCOLOR',(0,0),(-1,0),white),
          ('FONTNAME',(0,0),(-1,0),'Helvetica-Bold'),('FONTSIZE',(0,0),(-1,-1),8.5),
          ('GRID',(0,0),(-1,-1),0.4,HexColor('#bbbbbb')),
          ('ALIGN',(2,1),(-1,-1),'RIGHT'),
          ('TOPPADDING',(0,0),(-1,-1),3),('BOTTOMPADDING',(0,0),(-1,-1),3)]
    for i in range(1,len(data)-1):
        if i%2==0: st.append(('BACKGROUND',(0,i),(-1,i),GREY))
    for i,marca in marcas:
        st += [('BACKGROUND',(0,i),(-1,i),ANUL if marca=='A' else COBRO)]
    st += [('BACKGROUND',(0,-1),(-1,-1),HexColor('#dce9f5')),('FONTNAME',(0,-1),(-1,-1),'Helvetica-Bold')]
    t.setStyle(TableStyle(st)); return t

def tabla_fiados(filas):
    data = [['Cuenta','Hora','Cliente','Cajas','Subtotal','Estado']]
    tot = 0
    for cta,hora,cli,cajas,estado in filas:
        tot += cajas
        data.append([cta,hora,Paragraph(cli,CELL),str(cajas),
                     '$%s' % format(cajas*43000,',.0f').replace(',','.'),Paragraph(estado,CELL)])
    data.append(['TOTAL','','','%d cajas' % tot,'$%s' % format(tot*43000,',.0f').replace(',','.'),''])
    t = Table(data, colWidths=[20*mm,16*mm,50*mm,16*mm,26*mm,42*mm])
    st = [('BACKGROUND',(0,0),(-1,0),ACCENT),('TEXTCOLOR',(0,0),(-1,0),white),
          ('FONTNAME',(0,0),(-1,0),'Helvetica-Bold'),('FONTSIZE',(0,0),(-1,-1),8.5),
          ('GRID',(0,0),(-1,-1),0.4,HexColor('#bbbbbb')),
          ('ALIGN',(3,1),(-1,-1),'RIGHT'),
          ('BACKGROUND',(0,-1),(-1,-1),HexColor('#dce9f5')),('FONTNAME',(0,-1),(-1,-1),'Helvetica-Bold'),
          ('TOPPADDING',(0,0),(-1,-1),3),('BOTTOMPADDING',(0,0),(-1,-1),3)]
    for i in range(1,len(data)-1):
        if i%2==0: st.append(('BACKGROUND',(0,i),(-1,i),GREY))
    t.setStyle(TableStyle(st)); return t

story = [
    Paragraph('DISTRIBUIDORA ACRO ACTIVO', SUB),
    Paragraph('Detalle ticket por ticket - Pata Muslo SOY X15KG', TITLE),
    Paragraph('Del 27/11 al 03/12/2026 - $43.000 la caja - Solo lineas de pata muslo de cada comprobante', SUB),
    HRFlowable(width='100%', thickness=1, color=ACCENT, spaceAfter=4*mm),
    Paragraph('Como leerlo: cada fila es la linea de pata muslo de un ticket. Filas rojas = '
              '<b>ANULADO</b> (la mercaderia volvio al deposito, no cuenta). Filas verdes = '
              '<b>COBRO CC</b> (es el pago de un fiado: la mercaderia ya salio fiada otro dia, '
              'por eso no suma como venta nueva).', BODY),
]
for titulo, tickets, fiados, nota in DIAS:
    story.append(Paragraph(titulo, H2))
    if tickets: story.append(tabla_tickets(tickets))
    if fiados:
        if tickets: story.append(Spacer(1,2*mm))
        story.append(tabla_fiados(fiados))
    if nota:
        story.append(Spacer(1,1.5*mm)); story.append(Paragraph(nota, BODY))

story += [
    Paragraph('Resumen de la semana', H2),
    Table([
        ['Concepto','Cajas','Plata'],
        ['Vendidas con ticket confirmado (cobradas ahi)','125','$5.375.000'],
        ['Fiadas (salieron sin pagar)','15','$645.000'],
        ['Anuladas (volvieron al deposito)','4','-'],
        ['Cobros CC (pago de fiados - no suman)','16','$688.000 en pata muslo'],
        ['TOTAL mercaderia que salio','140','$6.020.000'],
    ], colWidths=[85*mm,25*mm,55*mm],
      style=TableStyle([('BACKGROUND',(0,0),(-1,0),ACCENT),('TEXTCOLOR',(0,0),(-1,0),white),
        ('FONTNAME',(0,0),(-1,0),'Helvetica-Bold'),('FONTSIZE',(0,0),(-1,-1),9),
        ('GRID',(0,0),(-1,-1),0.4,HexColor('#bbbbbb')),('ALIGN',(1,1),(-1,-1),'RIGHT'),
        ('BACKGROUND',(0,-1),(-1,-1),HexColor('#dce9f5')),('FONTNAME',(0,-1),(-1,-1),'Helvetica-Bold'),
        ('TOPPADDING',(0,0),(-1,-1),3),('BOTTOMPADDING',(0,0),(-1,-1),3)])),
    Spacer(1,2*mm),
    Paragraph('Las 16 cajas de "Cobros CC" son mercaderia fiada que se pago con ticket: cta 356 '
              'Jorge Meza (4, fiada el 21/11 — antes del periodo), cta 379 Polleria Aguila (7, '
              'fiada el 28/11), cta 386 Marisa Orquera (4, fiada y cobrada el mismo 02/12) y '
              'cta 385 Polleria Aguila (1, fiada el 02/12). Por eso el total de la semana es '
              '140 cajas y no 156. '
              'Todos los numeros coinciden con el Informe Nro 10 y con los Movimientos de Stock.', BODY),
]

doc = SimpleDocTemplate(OUT, pagesize=A4, leftMargin=18*mm, rightMargin=18*mm,
    topMargin=15*mm, bottomMargin=15*mm, title='Tickets pata muslo 27/11-03/12 - Acro Activo')
doc.build(story)
print('OK ->', OUT)
