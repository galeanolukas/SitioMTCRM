# -*- coding: utf-8 -*-
"""Informe Nro 9 - por que no coincidian la planilla de ventas y el ranking (fix fiados/cobros CC)."""
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib.colors import HexColor, white
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import (SimpleDocTemplate, Paragraph, Spacer, Table,
                                TableStyle, HRFlowable)

ACCENT = HexColor('#1a5276'); GREY = HexColor('#f2f4f6'); WARN = HexColor('#fdf3e7')
OK = HexColor('#e8f6ec')
OUT = 'videos_tutoriales/informe_fix_reportes_fiados_cobros.pdf'
TITLE = ParagraphStyle('t', fontName='Helvetica-Bold', fontSize=15, textColor=ACCENT, spaceAfter=2*mm)
SUB = ParagraphStyle('s', fontName='Helvetica', fontSize=9.5, textColor=HexColor('#555555'), spaceAfter=4*mm)
H2 = ParagraphStyle('h2', fontName='Helvetica-Bold', fontSize=11, textColor=ACCENT, spaceBefore=5*mm, spaceAfter=2*mm)
BODY = ParagraphStyle('b', fontName='Helvetica', fontSize=10, leading=14)
CELL = ParagraphStyle('c', fontName='Helvetica', fontSize=8.5, leading=11)

def tabla(data, widths, resaltar=None, okrows=None):
    t = Table(data, colWidths=widths)
    st = [('BACKGROUND',(0,0),(-1,0),ACCENT),('TEXTCOLOR',(0,0),(-1,0),white),
          ('FONTNAME',(0,0),(-1,0),'Helvetica-Bold'),('FONTSIZE',(0,0),(-1,-1),8.5),
          ('GRID',(0,0),(-1,-1),0.4,HexColor('#bbbbbb')),
          ('TOPPADDING',(0,0),(-1,-1),3),('BOTTOMPADDING',(0,0),(-1,-1),3)]
    for i in range(1,len(data)):
        if i%2==0: st.append(('BACKGROUND',(0,i),(-1,i),GREY))
    if resaltar:
        for r in resaltar: st += [('BACKGROUND',(0,r),(-1,r),WARN),('FONTNAME',(0,r),(-1,r),'Helvetica-Bold')]
    if okrows:
        for r in okrows: st += [('BACKGROUND',(0,r),(-1,r),OK),('FONTNAME',(0,r),(-1,r),'Helvetica-Bold')]
    t.setStyle(TableStyle(st)); return t

doc = SimpleDocTemplate(OUT, pagesize=A4, leftMargin=18*mm, rightMargin=18*mm,
    topMargin=15*mm, bottomMargin=15*mm, title='Fix reportes: fiados y cobros CC - Acro Activo')
story = [
    Paragraph('DISTRIBUIDORA ACRO ACTIVO - Informe Nro 9', SUB),
    Paragraph('Por que no coincidian la Planilla de Ventas y el Ranking de Productos (y como se arreglo)', TITLE),
    Paragraph('Detectado por: Pena (Cintia lo confirmo al usarlo) - Resuelto y publicado el 04/12/2026', SUB),
    HRFlowable(width='100%', thickness=1, color=ACCENT, spaceAfter=4*mm),

    Paragraph('El problema, en criollo', H2),
    Paragraph('El sistema tiene dos reportes que parecen medir lo mismo pero miden cosas distintas: '
              'la <b>Planilla de Ventas</b> cuenta la <b>plata que entro ese dia</b> (tickets cobrados), '
              'y el <b>Ranking de Productos</b> cuenta la <b>mercaderia que salio ese dia</b> (vendida + fiada).', BODY),
    Spacer(1,2*mm),
    Paragraph('El nudo del problema es el <b>fiado</b>: cuando un cliente se lleva mercaderia "y despues paga", '
              'el sistema NO crea ticket en ese momento — solo la cuenta corriente. El ticket se crea recien '
              '<b>cuando el cliente paga</b>. Entonces el fiado existia en dos dias distintos segun que reporte miraras:', BODY),
    Spacer(1,2*mm),
    tabla([
        ['Que reporte','Que veia el dia del fiado','Que veia el dia del cobro'],
        ['Ranking (mercaderia)','Las unidades fiadas','Nada (ya las conto)'],
        ['Planilla (plata/tickets)','NADA - el fiado era invisible','Una "venta" con toda la plata del cobro'],
    ], [42*mm, 64*mm, 64*mm], resaltar=[2]),
    Spacer(1,2*mm),
    Paragraph('Resultado: el dia del fiado la planilla quedaba "hueca" (faltaba plata que jamas existio) '
              'y el dia del cobro quedaba "inflada" (contaba como venta nueva algo que se llevaron dias antes).', BODY),

    Paragraph('Ejemplo real 1 - sabado 28/11 (el dia que "faltaban" ventas)', H2),
    Paragraph('Ese dia se fiaron 4 cuentas corrientes. Ninguna genero ticket, asi que la planilla no las mostraba:', BODY),
    tabla([
        ['Cuenta','Titular','Monto fiado','Que paso despues'],
        ['378','Ariadna Arias','$201.000','Cobrada el 04/12'],
        ['379','Polleria Aguila','$532.000','Cobrada el 02/12'],
        ['380','Gabriel Delevery','$21.000','Impaga'],
        ['381','La Terraza','$77.000','Cobrada el 03/12'],
    ], [18*mm, 55*mm, 35*mm, 62*mm]),
    Spacer(1,2*mm),
    tabla([
        ['','Planilla vieja','Ranking','Diferencia'],
        ['Plata','$4.330.000 (37 tickets)','$5.161.000','$831.000 = los 4 fiados'],
        ['Cantidades','96 cajas en tickets','117 cajas', Paragraph('21 cajas = las fiadas (ctas 378:5, 379:13, 380:2, 381:1)', CELL)],
    ], [24*mm, 55*mm, 42*mm, 49*mm], resaltar=[1,2]),

    Paragraph('Ejemplo real 2 - martes 02/12 (el dia "inflado")', H2),
    Paragraph('Al reves: la planilla del 02/12 decia <b>$2.139.000 de ventas</b>, pero de esa plata '
              '<b>$1.393.000 (65%) eran cobros de fiados viejos</b> — plata que entro ese dia pero de '
              'mercaderia que ya habia salido antes (Polleria Aguila $532.000 del 28/11, Marisa Orquera '
              '$805.000, abonos de Nadia Gomez). Las ventas reales del dia fueron <b>$746.000</b>, '
              'y ese dia ademas se fiaron $1.080.000 nuevos.', BODY),

    Paragraph('La prueba de que los datos siempre estuvieron bien', H2),
    Paragraph('Dia por dia, la cuenta cierra exacta con una sola formula, en plata y en cantidades: '
              '<b>Planilla - cobros incluidos + fiados del dia = Ranking</b>', BODY),
    Paragraph('<b>En plata:</b>', BODY),
    tabla([
        ['Dia','Planilla','Cobros incluidos','Fiados del dia','= Ranking'],
        ['Sab 28/11','$4.330.000','- $0','+ $831.000','$5.161.000'],
        ['Lun 30/11','$2.700.000','- $289.000','+ $0','$2.411.000'],
        ['Mar 01/12','$3.842.000','- $636.000','+ $110.000','$3.316.000'],
        ['Mie 02/12','$2.139.000','- $1.393.000','+ $1.080.000','$1.826.000'],
        ['Jue 03/12','$1.255.000','- $229.000','+ $218.000','$1.244.000'],
    ], [24*mm, 34*mm, 36*mm, 36*mm, 34*mm], okrows=[4]),
    Spacer(1,2*mm),
    Paragraph('<b>En cantidades (cajas/unidades):</b>', BODY),
    tabla([
        ['Dia','Unid. en tickets','Unid. de cobros','Unid. fiadas','= Unid. ranking'],
        ['Sab 28/11','96','- 0','+ 21','117'],
        ['Lun 30/11','58','- 4','+ 0','54'],
        ['Mar 01/12','88','- 9','+ 3','82'],
        ['Mie 02/12','55','- 31','+ 19','43'],
        ['Jue 03/12','35','- 3','+ 2','34'],
    ], [24*mm, 34*mm, 36*mm, 36*mm, 34*mm], okrows=[4]),
    Spacer(1,2*mm),
    Paragraph('O sea: <b>nunca hubo ventas perdidas ni datos corruptos</b> — los dos reportes estaban '
              'contando bien, cada uno lo suyo, pero el fiado "cambiaba de dia" entre uno y otro.', BODY),

    Paragraph('La solucion que se aplico (ya publicada)', H2),
    Paragraph('Se modifico la Planilla de Ventas — pantalla, PDF, Excel y CSV — para que muestre las dos caras del fiado:', BODY),
    tabla([
        ['Cambio','Que hace ahora'],
        ['Fiados visibles', Paragraph('Las cuentas corrientes creadas en el periodo aparecen como filas con su titular y mercaderia, marcadas "CC Titular (fiada impaga / cobrada)" en la columna Deber/Fiado', CELL)],
        ['Columna "Cobros CC"', Paragraph('Cuando entra la plata de un fiado viejo, va a su propia columna en vez de inflar Efectivo/MP como si fuera venta nueva', CELL)],
        ['Cierre al pie', Paragraph('Linea resumen: Ventas del dia | Cobros CC | Fiados | Plata que entro | Mercaderia que salio', CELL)],
    ], [38*mm, 132*mm]),
    Spacer(1,2*mm),
    Paragraph('Ademas se corrigio el orden de las filas (antes se desordenaban entre dias) y el PDF '
              'ahora sale en hoja horizontal para que entren todas las columnas.', BODY),

    Paragraph('Como se lee ahora la planilla', H2),
    tabla([
        ['Numero','Que significa','Contra que cierra'],
        ['Ventas del dia','Lo que se vendio y cobro ese dia','-'],
        ['+ Fiados del dia','Mercaderia que salio sin cobrar','Ventas + Fiados = Ranking de Productos'],
        ['+ Cobros CC','Plata que entro de fiados viejos','Ventas + Cobros = plata que tiene que rendir caja'],
    ], [42*mm, 68*mm, 60*mm], okrows=[2,3]),
    Spacer(1,2*mm),
    Paragraph('Verificado con los datos reales: el 28/11 ahora la planilla muestra los 37 tickets + las 4 fiadas '
              '($831.000) y cierra en $5.161.000, igual que el ranking. El 02/12 muestra ventas reales $746.000, '
              'cobros CC $1.393.000 y fiados nuevos $1.080.000 — cada numero en su lugar.', BODY),
    Spacer(1,4*mm),
    Paragraph('En criollo para el negocio: <b>la plata que tiene que rendir la caja es Ventas del dia + Cobros CC. '
              'La mercaderia que salio del deposito es Ventas del dia + Fiados. Los dos numeros ahora se ven '
              'por separado en la misma planilla.</b>', BODY),

    Paragraph('El conteo de stock de los dos productos centrales (03/12)', H2),
    Paragraph('El mismo 03/12 se ajusto y normalizo el stock de los dos productos que mas se mueven: '
              'pata muslo y alas (caja SOY x15kg). Se audito movimiento por movimiento en '
              'Movimientos de Stock (27/11 al 03/12): cada caja que el sistema desconto tiene su '
              'ticket de venta o su cuenta corriente atras.', BODY),

    Paragraph('ALAS - CAJA SOY X15KG: la diferencia era el conteo, no el sistema', H2),
    tabla([
        ['Que paso','Cajas'],
        ['Entraron (carga del 27/11 19:56)','+80'],
        ['Vendidas con ticket (todas auditadas)','-63'],
        ['Fiadas con cuenta corriente','-7'],
        ['Esperado por el sistema al conteo','12'],
        ['Primer conteo (solo camara)','8 -> parecia faltar ~10'],
        ['Segundo conteo (camara + heladera)','13 -> sobra 1, dentro del margen'],
    ], [110*mm, 60*mm], resaltar=[4], okrows=[6]),
    Spacer(1,2*mm),
    Paragraph('<b>Conclusion:</b> las cajas que "faltaban" estaban en la heladera, no en la camara. '
              'El segundo conteo de Yasmin cerro la diferencia: <b>NO hubo faltante real de alas</b> — '
              'las 70 salidas tienen ticket o fiado, una por una.', BODY),

    Paragraph('PATA MUSLO - CAJA SOY IQF X15KG: faltante real de ~10 cajas', H2),
    tabla([
        ['Que paso','Cajas'],
        ['Entraron (carga del 27/11 19:57)','+150'],
        ['Vendidas con ticket (brutas, auditadas una por una)','-127'],
        ['Devueltas por anulaciones (3 tickets volvieron al deposito)','+4'],
        ['Fiadas con cuenta corriente','-15'],
        ['Esperado por el sistema al conteo (17:19)','12'],
        ['Conteo fisico Yasmin (confirmado SOY, SSEBA en 0)','2'],
        ['FALTANTE real sin registro','~10 (~$400.000 a precio de venta)'],
    ], [110*mm, 60*mm], resaltar=[7]),
    Spacer(1,2*mm),
    Paragraph('<b>Conclusion:</b> el sistema desconto exacto — las 138 salidas registradas tienen '
              'ticket o cuenta corriente cada una, y las 3 anulaciones devolvieron bien la mercaderia. '
              'Las ~10 cajas <b>salieron del deposito sin pasar por ningun registro</b> (fiado de palabra, '
              'donacion, rotura o venta no cargada). No es un error de la maquina: es mercaderia que '
              'salio por la puerta sin anotar.', BODY),

    Paragraph('Movimientos registrados 27/11 - 03/12 (pantalla Movimientos de Stock)', H2),
    Paragraph('Todo lo que toco el stock queda auditado automaticamente. En toda la empresa, en la semana:', BODY),
    tabla([
        ['Tipo de movimiento','Cant. movs','Unidades','Que significa'],
        ['Venta (sale)','236','-347','Cada unidad descontada por un ticket confirmado'],
        ['Cuenta corriente (employee_account)','29','-47','Fiados: salen del stock el dia que se fian'],
        ['Manual (cargas y ajustes)','30','+378','Cargas del 27/11 (+338 en total) y ajustes de conteo'],
        ['Anulacion (sale_cancel)','13','+18','Tickets anulados: la mercaderia volvio al deposito'],
    ], [52*mm, 22*mm, 22*mm, 74*mm]),
    Spacer(1,2*mm),
    Paragraph('Los ajustes de conteo del 03/12, con motivo registrado:', BODY),
    tabla([
        ['Hora','Producto','Movimiento','Motivo'],
        ['08:55','Alas','-10 (18->8)','Primer conteo: fisico 8 vs sistema 18'],
        ['17:19','Alas','+11 (2->13)','Segundo conteo: fisico 13 (camara + heladera)'],
        ['17:19','Pata muslo','-10 (12->2)','Conteo: fisico 2 vs sistema 12 - faltante real'],
    ], [20*mm, 32*mm, 40*mm, 78*mm]),

    Paragraph('Como se cierra el circulo', H2),
    Paragraph('El fix de reportes y el ajuste de stock se tocan: los fiados que el informe anterior '
              'no mostraba en la planilla son los mismos movimientos "cuenta corriente" que descontaron '
              'stock. Con la planilla nueva, lo que salio del deposito (ventas + fiados) se ve igual en '
              'los dos lados — la plata por un lado, la mercaderia por el otro.', BODY),
    Spacer(1,2*mm),
    Paragraph('<b>Regla que quedo para el negocio:</b> todo lo que sale por la puerta pasa por el sistema '
              '(ticket, fiado o remito). Si se registra todo, el conteo fisico siempre cierra — como '
              'cerraron las alas. Las ~10 cajas de pata muslo son justamente lo que pasa cuando una '
              'salida no se anota.', BODY),
]
doc.build(story)
print('OK ->', OUT)
