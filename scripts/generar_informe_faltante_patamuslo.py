# -*- coding: utf-8 -*-
"""Informe Nro 7 - Auditoria faltante 10 cajas pata muslo (27/11-03/12) - Acro Activo."""
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib.colors import HexColor, white
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import (SimpleDocTemplate, Paragraph, Spacer, Table,
                                TableStyle, HRFlowable)

ACCENT = HexColor('#1a5276'); GREY = HexColor('#f2f4f6')
BAD = HexColor('#fadbd8'); GOOD = HexColor('#e8f6ec')
CELL = ParagraphStyle('cell', fontName='Helvetica', fontSize=9, leading=11)
CELLB = ParagraphStyle('cellb', fontName='Helvetica-Bold', fontSize=9, leading=11)
OUT = 'videos_tutoriales/informe_faltante_patamuslo_acroactivo.pdf'
TITLE = ParagraphStyle('t', fontName='Helvetica-Bold', fontSize=15, textColor=ACCENT, spaceAfter=2*mm)
SUB = ParagraphStyle('s', fontName='Helvetica', fontSize=9.5, textColor=HexColor('#555555'), spaceAfter=4*mm)
H2 = ParagraphStyle('h2', fontName='Helvetica-Bold', fontSize=11, textColor=ACCENT, spaceBefore=5*mm, spaceAfter=2*mm)
BODY = ParagraphStyle('b', fontName='Helvetica', fontSize=10, leading=14)
BODYB = ParagraphStyle('bb', fontName='Helvetica-Bold', fontSize=10, leading=14)
BOX = ParagraphStyle('box', fontName='Helvetica-Bold', fontSize=10.5, leading=15, textColor=ACCENT)

def tabla(headers, rows, widths, highlight_last=False):
    data = [[Paragraph('<b>%s</b>' % h, CELLB) for h in headers]]
    for r in rows:
        data.append([Paragraph(str(c), CELL) for c in r])
    t = Table(data, colWidths=widths, repeatRows=1)
    st = [('GRID', (0,0), (-1,-1), 0.5, HexColor('#cccccc')),
          ('BACKGROUND', (0,0), (-1,0), ACCENT),
          ('VALIGN', (0,0), (-1,-1), 'MIDDLE'),
          ('LEFTPADDING', (0,0), (-1,-1), 4), ('RIGHTPADDING', (0,0), (-1,-1), 4),
          ('TOPPADDING', (0,0), (-1,-1), 3), ('BOTTOMPADDING', (0,0), (-1,-1), 3)]
    for i in range(1, len(data)):
        if i % 2 == 0:
            st.append(('BACKGROUND', (0,i), (-1,i), GREY))
    if highlight_last:
        st.append(('BACKGROUND', (0,len(data)-1), (-1,len(data)-1), BAD))
        st.append(('FONTNAME', (0,len(data)-1), (-1,len(data)-1), 'Helvetica-Bold'))
    t.setStyle(TableStyle(st))
    return t

doc = SimpleDocTemplate(OUT, pagesize=A4, topMargin=15*mm, bottomMargin=15*mm,
                        leftMargin=15*mm, rightMargin=15*mm,
                        title='Informe Nro 7 - Faltante 10 cajas pata muslo')
E = []
E.append(Paragraph('Informe Nro 7 — Faltante de 10 cajas de pata muslo', TITLE))
E.append(Paragraph('Acro Activo · Auditoria del ciclo 27/11 al 03/12/2026 · Preparado para Peña · 05/12/2026', SUB))
E.append(HRFlowable(width='100%', color=ACCENT, thickness=1.5)); E.append(Spacer(1, 4*mm))

E.append(Paragraph('Conclusion', H2))
tb = Table([[Paragraph('Las 10 cajas salieron fisicamente del deposito entre el 27/11 a la noche y el '
    '03/12 a la tarde <b>sin ticket, sin fiado y sin plata registrada</b>. No es un error del sistema '
    'ni un error de carga: es mercaderia que salio sin comprobante. Perdida: <b>$332.199</b> de costo '
    'pagado a Avicola / <b>$430.000</b> de venta potencial.', BOX)]],
    colWidths=[176*mm])
tb.setStyle(TableStyle([('BOX', (0,0), (-1,-1), 1.2, ACCENT),
                        ('BACKGROUND', (0,0), (-1,-1), GOOD),
                        ('TOPPADDING', (0,0), (-1,-1), 6), ('BOTTOMPADDING', (0,0), (-1,-1), 6),
                        ('LEFTPADDING', (0,0), (-1,-1), 8), ('RIGHTPADDING', (0,0), (-1,-1), 8)]))
E.append(tb)

E.append(Paragraph('La cuenta del ciclo', H2))
E.append(tabla(['Concepto', 'Cajas'],
    [('Mercaderia real del ciclo: carga +150 (factura A00120-00004741) + 4 devueltas por anulaciones', '154'),
     ('Vendidas con ticket (todas auditadas una por una)', '-125'),
     ('Fiadas con cuenta corriente (todas con titular identificado)', '-15'),
     ('SALIDAS SIN NINGUN REGISTRO = faltante', '-10'),
     ('Stock final verificado con recuento fisico el 03/12', '0')],
    [140*mm, 36*mm], highlight_last=False))
E.append(Spacer(1, 2*mm))
E.append(Paragraph('El faltante se formalizo el 03/12 a las 17:19, cuando el recuento completo de '
    'camara + heladera encontro 2 cajas fisicas contra 12 que decia el sistema, y se ajusto -10 con nota.', BODY))

E.append(Paragraph('Que se descarto (con evidencia)', H2))
E.append(tabla(['Hipotesis', 'Veredicto', 'Evidencia'],
    [('La carga se inflio: llegaron menos de 150', 'DESCARTADA',
      'La factura A00120-00004741 del 26/11 dice 150 unidades. La carga fue exacta.'),
     ('Hay ventas o fiados escondidos en el sistema', 'DESCARTADA',
      'Toda la base auditada: cada venta y fiado tiene su movimiento de stock; cero ventas fantasma.'),
     ('El recuento del 03/12 conto mal', 'DESCARTADA en la practica',
      'Fue un recuento completo (camara + heladera) y las 2 cajas restantes se vendieron esa noche.'),
     ('Salidas sin comprobante', 'CONFIRMADA',
      'Ni ticket, ni fiado, ni plata en caja: cero movimientos manuales de caja en toda la semana y los cierres matchean exacto sus ventas.')],
    [62*mm, 34*mm, 80*mm]))

E.append(Paragraph('Por que fue esa semana', H2))
E.append(Paragraph('El ciclo anterior (+135 del 20/11) cerro perfecto: 135 entraron, 135 salieron con '
    'registro, termino en cero sin ajustes. La semana del faltante fue la de mayor rotacion del '
    'periodo: 154 cajas en 5 dias habiles con rafagas de 12 tickets en 10 minutos - el doble de '
    'exposicion a salidas informales.', BODY))

E.append(Paragraph('Impacto economico', H2))
E.append(tabla(['Escenario', 'Monto'],
    [('Costo ya pagado a Avicola por las 10 cajas (10 x $33.219,91 neto)', '$332.199'),
     ('Ingreso si se hubieran vendido al precio de lista (10 x $43.000)', '$430.000')],
    [140*mm, 36*mm]))

E.append(Paragraph('Recomendacion', H2))
E.append(Paragraph('<b>Regla de deposito:</b> nada sale sin ticket o fiado cargado en el momento de la '
    'entrega. Para retiros informales (regalos, reposiciones, consumo) el sistema puede incorporar un '
    'movimiento "salida sin cobro" que descuente stock y deje registrado quien se lo llevo y por que - '
    'asi un faltante aparece el mismo dia, no una semana despues.', BODY))
E.append(Spacer(1, 3*mm))
E.append(Paragraph('Desde la carga del 04/12 (+125 cajas, verificada contra factura) el ciclo nuevo '
    'viene 100% auditado: cada caja vendida tiene su ticket.', BODY))
doc.build(E)
print('OK ->', OUT)
