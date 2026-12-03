#!/usr/bin/env python
"""Genera informe_ventas_duplicadas_acroactivo.pdf (informe Nro 6).

Evidencia de ventas registradas en productos duplicados del inventario
(misma mercaderia fisica, varios registros) como causa del desfasaje
de stock en Acro Activo (empresa 10). Datos verificados en produccion
el 03/12/2026 via StockMovement / DetSale.
"""
import os
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import cm
from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import (SimpleDocTemplate, Paragraph, Spacer, Table,
                                TableStyle, HRFlowable)

OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   'videos_tutoriales', 'informe_ventas_duplicadas_acroactivo.pdf')

ACCENT = colors.HexColor('#1a5276')
LIGHT = colors.HexColor('#eaf2f8')
WARN = colors.HexColor('#fdf2e9')

title_st = ParagraphStyle('t', fontName='Helvetica-Bold', fontSize=16,
                          textColor=ACCENT, spaceAfter=2)
sub_st = ParagraphStyle('s', fontName='Helvetica', fontSize=9.5,
                        textColor=colors.HexColor('#555555'), spaceAfter=10)
h_st = ParagraphStyle('h', fontName='Helvetica-Bold', fontSize=11.5,
                      textColor=ACCENT, spaceBefore=12, spaceAfter=4)
body = ParagraphStyle('b', fontName='Helvetica', fontSize=9.5, leading=13,
                      spaceAfter=5)
small = ParagraphStyle('sm', parent=body, fontSize=8.5, leading=11,
                       textColor=colors.HexColor('#444444'))
cell = ParagraphStyle('c', fontName='Helvetica', fontSize=8.5, leading=10.5)
cellb = ParagraphStyle('cb', parent=cell, fontName='Helvetica-Bold')
cellw = ParagraphStyle('cw', parent=cell, fontName='Helvetica-Bold',
                       textColor=colors.white)


def T(rows, widths, header=True, highlight_rows=()):
    data = []
    for i, r in enumerate(rows):
        style = cellw if (header and i == 0) else cell
        data.append([Paragraph(str(x), style) for x in r])
    t = Table(data, colWidths=widths, repeatRows=1 if header else 0)
    st = [('GRID', (0, 0), (-1, -1), 0.4, colors.HexColor('#b0b0b0')),
          ('VALIGN', (0, 0), (-1, -1), 'TOP'),
          ('TOPPADDING', (0, 0), (-1, -1), 3),
          ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
          ('LEFTPADDING', (0, 0), (-1, -1), 5),
          ('RIGHTPADDING', (0, 0), (-1, -1), 5)]
    if header:
        st += [('BACKGROUND', (0, 0), (-1, 0), ACCENT)]
        for i in range(1, len(rows)):
            if i % 2 == 0:
                st.append(('BACKGROUND', (0, i), (-1, i), LIGHT))
    for i in highlight_rows:
        st.append(('BACKGROUND', (0, i), (-1, i), WARN))
    t.setStyle(TableStyle(st))
    return t


E = [
    Paragraph('INFORME Nro 6: VENTAS EN PRODUCTOS DUPLICADOS - CAUSA DEL DESFASE DE STOCK', title_st),
    Paragraph('Distribuidora Acro Activo - datos verificados en el servidor el 03/12/2026', sub_st),

    Paragraph('1. El reclamo', h_st),
    Paragraph(
        'Yasmin cuenta la mercaderia fisica y no le cierra con el sistema: la '
        '<b>CAJA SOY ALAS X15KG</b> decia 18 y hay 8; la <b>MILANESA CLASICA X 1KG</b> '
        'figuraba en 0 habiendo bolsas en la heladera; el PATA MUSLO tampoco cierra. '
        'Se audito todo el historial de movimientos de stock (<i>StockMovement</i>, '
        'que registra cada venta, fiado, remito, ajuste y anulacion con usuario y hora).', body),
    Paragraph(
        '<b>Conclusion previa: el sistema no se equivoca.</b> Cada stock es exactamente '
        '"lo que entro" menos "lo que se cobro": las 73 ventas de alas, las 53 de '
        'milanesa y los abonos/fiados estan todos verificados uno por uno. '
        'El desfasaje se produce <b>afuera</b>, en el uso del inventario.', body),

    Paragraph('2. La causa: la misma mercaderia existe varias veces en el sistema', h_st),
    Paragraph(
        'En Acro Activo el mismo articulo fisico tiene varios "productos" distintos '
        '(por marca, proveedor o forma de escribir): hay <b>18 registros de pata muslo</b>, '
        '14 de medallon, 8 de suprema, 6 de milanesa, 6 de alas, 5 de patitas. '
        'Al cargar mercaderia se elige un registro y al venderse se cobra a veces por otro. '
        'El fisico sale una vez, pero en el sistema se descuenta de la "ficha" que toco el '
        'cajero: asi una ficha queda inflada y la otra en cero.', body),
    Paragraph(
        '<b>Evidencia 1 - Una sola venta cobro dos fichas de lo mismo:</b> la venta '
        '#6886 del 18/11 ($4.535.000) cobro pata muslo por DOS productos distintos y '
        'alas por otros dos, en el mismo ticket:', body),
    T([
        ['Linea del ticket', 'Ficha del sistema usada', 'Cant.', 'Precio cobrado'],
        ['Pata muslo (fisicamente identico)', 'CAJA SOY DE PATA MUSLO IQF X15KG (id 90348)', 'x1', '$43.000'],
        ['Pata muslo (fisicamente identico)', 'CAJA SSEBA PATA MUSLO X15KG (id 90370)', 'x26', '$43.000'],
        ['Alas x15kg', 'CAJA ALAS AVEGUAY A X15KG (id 90328)', 'x4', '$54.000'],
        ['Alas x15kg', 'CAJA SOY ALAS X15KG (id 90351)', 'x13', '$42.000'],
    ], [5.2*cm, 7.6*cm, 1.4*cm, 2.4*cm], highlight_rows=(1, 2)),
    Spacer(1, 4),
    Paragraph(
        'Las dos fichas de pata muslo se cobraron <b>al mismo precio en el mismo ticket</b>: '
        'para el cajero es "pata muslo" y toca la primera que aparece en el buscador.', small),

    Paragraph('3. Cuanto se vendio por cada ficha duplicada (desde el 13/11)', h_st),
    Paragraph(
        'Las unidades reales se reparten entre fichas que representan la misma '
        'mercaderia. Si el conteo fisico se compara con UNA sola ficha, nunca cierra:', body),
    T([
        ['Producto fisico', 'Fichas que se cobran en el POS (unidades vendidas)'],
        ['Pata muslo x15kg', 'SOY 90348: <b>304</b>  +  SSEBA 90370: <b>87</b>  +  SSEBA 90369: 0 (duplicada gemela)'],
        ['Alas x15kg', 'SOY 90351: <b>160</b>  +  AVEGUAY 90328: <b>20</b>'],
        ['Suprema', 'OPT X20KG 90371: 28  +  AVEGUAY 90377: 12  +  NOELMA 90312: 15  +  OPT X5KG 90376: 8'],
        ['Milanesa', 'X1KG 90276: <b>61</b>  +  NOELMA 6KG 90216: 38  +  SOY X10KG 90319: 21  +  X5KG 90275: 3'],
        ['Medallon JyQ', 'X1KG 90288: 25  +  X5KG 90289: 3  +  IQF X1KG 90211: 5  +  TIER X1KG 90354: 1'],
        ['Patitas', 'X1KG 90218: 25  +  CALISA 6KG 90327: 4'],
        ['Carcasa / Molida / Cogote', 'Carcasa 90338: 33  |  Molida 90297: 17  |  Cogote 90332: 5'],
    ], [4.5*cm, 12.1*cm]),
    Spacer(1, 4),

    Paragraph('4. Evidencia 2 - La misma entrada se cargo en dos fichas distintas', h_st),
    Paragraph(
        'El 13/11 a la noche, al llegar la mercaderia de la factura A00114-00004081, '
        'el pata muslo del proveedor SSEBA (80 cajas) se cargo a mano en la ficha '
        'nueva "CAJA SSEBA PATA MUSLO" (90370, creada esa misma noche con stock inicial 80), '
        'mientras el remito 147 lo tiene apuntado a la ficha "CAJA SOY DE PATA MUSLO" (90348). '
        'Despues se cargaron +135 (20/11) y +150 (27/11) en la ficha SOY, '
        'fisicamente las mismas cajas SSEBA. Resultado: nadie sabe si "pata muslo" '
        'es 90348, 90370 o 90369.', body),
    Paragraph(
        '<b>Detalle del remito 147 (sigue PENDIENTE):</b> sus cantidades coinciden '
        'exacto con las cargas manuales que Yasmin hizo el 13/11 por el formulario '
        'de producto — la mercaderia YA esta en stock. Si ese remito se procesa '
        'suma todo de nuevo (+202 cajas fantasma). Se le agrego la advertencia '
        '"NO PROCESAR" en las observaciones; conviene anularlo.', body),
    T([
        ['Linea del remito 147', 'Cantidad remito', 'Carga manual del 13/11'],
        ['Milanesas Noelma x6kg', 'x20', '+20'],
        ['Patitas rebozadas', 'x5', '+5'],
        ['Medallon JyQ x5kg', 'x5', '+5'],
        ['Soy Alas x15kg', 'x35', '+35'],
        ['Molida x20kg', 'x12', '+12'],
        ['Carcasa x15kg', 'x12', '+12'],
        ['Bifecitos x12kg', 'x3', '+3'],
        ['Pata muslo SSEBA x80', 'x80', 'cargado en la ficha SSEBA 90370 (+80)'],
    ], [7.2*cm, 3.2*cm, 6.2*cm], highlight_rows=(8,)),

    Paragraph('5. Linea de tiempo de la ficha SOY ALAS (id 90351)', h_st),
    T([
        ['Fecha', 'Evento', 'Stock'],
        ['13/11 20:45', 'Carga manual +35 (mercaderia del remito 147)', '35'],
        ['18/11 17:55', 'Se agota: venta #6886 (SOY -13, AVEGUAY -4)', '0'],
        ['20/11 19:05', 'Carga manual +60', '60'],
        ['24/11 19:34', 'Se agota por ventas', '0'],
        ['27/11 19:56', 'Carga manual +80', '80'],
        ['03/12', 'Fisico real: 8 cajas. Ajuste auditado -10', '8'],
    ], [3.0*cm, 10.4*cm, 2.2*cm]),
    Spacer(1, 4),
    Paragraph(
        'El log explica cada unidad: 80 cargadas menos 62 vendidas/fiadas = 18. '
        'Las 10 que "sobraban" salieron sin registro (sobrecuento de la carga o '
        'salida fisica sin anotar).', small),

    Paragraph('6. Dato adicional: el sistema local viejo', h_st),
    Paragraph(
        'Se reviso tambien la base local vieja de Acro Activo (sin conexion al '
        'servidor): esta congelada desde el 29/10 — <b>solo tiene un dato nuevo</b>, '
        'la venta #5614 del lunes 01/12 20:33 ($50.000, 1 caja milanesas Noelma 6kg). '
        'Esa misma venta se registro en el servidor 4 segundos despues (#7305): '
        'se cobro en los dos sistemas. La caja fisica salio una sola vez, asi que '
        'no genera faltante, pero muestra el riesgo de tener dos sistemas vivos.', body),

    Paragraph('7. Recomendaciones', h_st),
    T([
        ['#', 'Accion'],
        ['1', '<b>Unificar fichas:</b> un solo producto por articulo fisico (pata muslo x15kg, alas x15kg, etc.). Sumar el stock al registro elegido y desactivar/renombrar el resto. Se puede hacer con movimientos auditados.'],
        ['2', '<b>Cargar entradas por remito</b>, no editando el stock a mano: queda la factura documentada y el precio/costo actualizado.'],
        ['3', '<b>Anular el remito 147</b> (pendiente): su mercaderia ya entro; procesarlo duplica stock.'],
        ['4', '<b>Donaciones y salidas sin venta</b> por remito de salida (o "Ajustar stock" con motivo) para que no aparezcan como faltantes en el conteo.'],
        ['5', '<b>No crear productos nuevos</b> para mercaderia que ya existe (el 13/11 se crearon 3 fichas nuevas de pata muslo).'],
    ], [0.8*cm, 15.8*cm]),
    Spacer(1, 10),
    HRFlowable(width='100%', color=ACCENT, thickness=1),
    Paragraph(
        'Informe tecnico generado el 03/12/2026. Toda la evidencia (venta #6886, '
        'movimientos por ficha, remito 147, base local) es verificable en el servidor '
        'de produccion.', small),
]

doc = SimpleDocTemplate(OUT, pagesize=A4,
                        leftMargin=1.8*cm, rightMargin=1.8*cm,
                        topMargin=1.6*cm, bottomMargin=1.6*cm,
                        title='Informe ventas en productos duplicados - Acro Activo')
doc.build(E)
print('Generado:', OUT)
