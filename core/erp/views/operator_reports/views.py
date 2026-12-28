from django.shortcuts import render
from django.views.generic import TemplateView
from django.contrib.auth.mixins import LoginRequiredMixin
from core.erp.mixins import ValidatePermissionRequiredMixin, get_active_company_id
from django.db.models import Sum, Count, F
from django.utils import timezone
from datetime import datetime, timedelta
from core.erp.models import Sale, Company, DetSale, Category, EmployeeAccountSale, DetEmployeeAccount, Product, StockMovement
from core.erp.utils.pdf_utils import fmt_money_ar
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
import json

try:
    from reportlab.lib.pagesizes import letter, A4
    from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import inch
    from reportlab.lib import colors
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from io import BytesIO
    REPORTLAB_AVAILABLE = True
except ImportError:
    REPORTLAB_AVAILABLE = False

try:
    import openpyxl
    from openpyxl.styles import Font, Alignment, PatternFill, Border, Side
    OPENPYXL_AVAILABLE = True
except ImportError:
    OPENPYXL_AVAILABLE = False


def _products_summary(det_sales):
    """Productos de una venta, uno por línea, con cantidad (x2, x0.5, etc)."""
    parts = []
    for det in det_sales:
        try:
            cant = float(det.cant)
        except (TypeError, ValueError):
            cant = 0
        cant_str = str(int(cant)) if cant == int(cant) else f'{cant:g}'
        parts.append(f"{det.prod.name} x{cant_str}")
    return '\n'.join(parts)


def get_product_ranking_data(sales, start_date, end_date, company_id=None, category_id=None, only_sold=False):
    """Calcula el ranking de productos sumando las salidas de mercadería de mostrador (DetSale)
    y de cuentas corrientes (DetEmployeeAccount no anuladas), evitando doble conteo de cobros.
    """
    from collections import defaultdict

    # 1. Ventas de cobro de cuentas corrientes (para excluir de DetSale y no duplicar)
    cobro_sales = EmployeeAccountSale.objects.filter(
        is_paid=True, related_sale_id__isnull=False
    )
    if company_id:
        cobro_sales = cobro_sales.filter(company_id=company_id)
    cobro_sale_ids = cobro_sales.values('related_sale_id')

    # 2. Ventas directas de mostrador (excluyendo ventas 'debt' de CC y cobros de CC)
    ds_qs = DetSale.objects.filter(
        sale__in=sales
    ).exclude(
        sale__payment_method='debt'
    ).exclude(
        sale_id__in=cobro_sale_ids
    )
    if category_id:
        ds_qs = ds_qs.filter(prod__cat_id=category_id)

    ds_grouped = ds_qs.values('prod__id').annotate(
        total_quantity=Sum('cant'),
        total_sales=Sum('subtotal')
    )

    # 3. Salidas de mercadería por Cuenta Corriente en el período (no anuladas)
    dcc_qs = DetEmployeeAccount.objects.filter(
        employee_account__is_cancelled=False
    )
    if company_id:
        dcc_qs = dcc_qs.filter(employee_account__company_id=company_id)
    if start_date and end_date:
        dcc_qs = dcc_qs.filter(employee_account__date_joined__date__range=[start_date, end_date])
    if category_id:
        dcc_qs = dcc_qs.filter(prod__cat_id=category_id)

    dcc_grouped = dcc_qs.values('prod__id').annotate(
        total_quantity=Sum('cant'),
        total_sales=Sum('subtotal')
    )

    sold_map = defaultdict(lambda: {'total_quantity': 0.0, 'total_sales': 0.0})
    for r in ds_grouped:
        sold_map[r['prod__id']]['total_quantity'] += float(r['total_quantity'] or 0)
        sold_map[r['prod__id']]['total_sales'] += float(r['total_sales'] or 0)
    for r in dcc_grouped:
        sold_map[r['prod__id']]['total_quantity'] += float(r['total_quantity'] or 0)
        sold_map[r['prod__id']]['total_sales'] += float(r['total_sales'] or 0)

    # 4. Todos los productos del inventario
    inv_qs = Product.objects.all().order_by('name')
    if company_id:
        inv_qs = inv_qs.filter(company_id=company_id)
    if category_id:
        inv_qs = inv_qs.filter(cat_id=category_id)
    products = list(inv_qs)

    prod_ids = [p.id for p in products]

    # 5. Stock al cierre del período, reconstruido desde StockMovement:
    #    último movimiento <= end_date -> stock_after; si no hay, el primero
    #    posterior -> stock_before; si nunca tuvo movimientos -> stock actual.
    stock_map = {}
    if end_date:
        for m in StockMovement.objects.filter(
                product_id__in=prod_ids, created_at__date__lte=end_date
        ).order_by('created_at', 'id').values('product_id', 'stock_after'):
            stock_map[m['product_id']] = float(m['stock_after'])
        for m in StockMovement.objects.filter(
                product_id__in=prod_ids, created_at__date__gt=end_date
        ).order_by('created_at', 'id').values('product_id', 'stock_before'):
            stock_map.setdefault(m['product_id'], float(m['stock_before']))

    # 5b. Stock al INICIO del período (misma técnica, espejo): último
    #    movimiento < start_date -> stock_after; si no hay, el primero del
    #    período -> stock_before. Es el número base para que la fila
    #    reconcilie a simple vista: inicio + ingresado - vendidas +/- otros.
    stock_start_map = {}
    if start_date:
        for m in StockMovement.objects.filter(
                product_id__in=prod_ids, created_at__date__lt=start_date
        ).order_by('created_at', 'id').values('product_id', 'stock_after'):
            stock_start_map[m['product_id']] = float(m['stock_after'])
        for m in StockMovement.objects.filter(
                product_id__in=prod_ids, created_at__date__gte=start_date
        ).order_by('created_at', 'id').values('product_id', 'stock_before'):
            stock_start_map.setdefault(m['product_id'], float(m['stock_before']))

    # 6. Stock ingresado en el período: cargas manuales, remitos procesados,
    #    cargas rápidas, importaciones, syncs y transferencias. No cuenta
    #    devoluciones (anulaciones) ni ediciones: solo mercadería que entró.
    ENTRY_TYPES = ('manual', 'remito', 'quick_add', 'import', 'sync', 'transfer')
    ENTRY_LABELS = {
        'manual': 'Manual', 'remito': 'Remito', 'quick_add': 'Carga rápida',
        'import': 'Importación', 'sync': 'Sync', 'transfer': 'Transfer.',
    }
    entry_map = {}
    entry_qs = StockMovement.objects.filter(
        product_id__in=prod_ids, movement_type__in=ENTRY_TYPES, quantity__gt=0)
    if company_id:
        entry_qs = entry_qs.filter(company_id=company_id)
    if start_date and end_date:
        entry_qs = entry_qs.filter(created_at__date__range=[start_date, end_date])
    for m in entry_qs.order_by('created_at', 'id').values(
            'product_id', 'quantity', 'created_at', 'movement_type', 'stock_before'):
        e = entry_map.setdefault(m['product_id'], {'qty': 0.0, 'loads': 0})
        e['qty'] += float(m['quantity'])
        e['loads'] += 1
        e['last_at'] = m['created_at']
        e['last_type'] = m['movement_type']
        e['last_before'] = float(m['stock_before'])

    # 7. Unidades de ventas ANULADAS sin devolución de stock: el operador
    #    marcó "la mercadería no volvió" (ej: ticket recargado con otro
    #    método de pago). Salieron del depósito pero no cuentan en
    #    Cantidad Vendida: sin mostrarlas la fila no reconcilia.
    anul_nd_map = {}
    anul_dets = DetSale.objects.filter(
        sale__status='cancelled', sale__is_budget=False, prod_id__in=prod_ids)
    if company_id:
        anul_dets = anul_dets.filter(sale__company_id=company_id)
    if start_date and end_date:
        anul_dets = anul_dets.filter(sale__date_joined__date__range=[start_date, end_date])
    for r in anul_dets.values('prod_id').annotate(q=Sum('cant')):
        anul_nd_map[r['prod_id']] = {'qty': float(r['q'] or 0), 'tickets': set()}
    for d in anul_dets.values('prod_id', 'sale_id'):
        anul_nd_map[d['prod_id']]['tickets'].add(d['sale_id'])
    # Devoluciones por anulación: solo netean contra las ventas anuladas
    # del período; las que vienen de tickets más viejos suman stock acá y
    # hay que mostrarlas aparte o la fila no reconcilia.
    dev_ant_map = {}
    cancel_qs = StockMovement.objects.filter(
        product_id__in=prod_ids, movement_type='sale_cancel', quantity__gt=0)
    if company_id:
        cancel_qs = cancel_qs.filter(company_id=company_id)
    if start_date and end_date:
        cancel_qs = cancel_qs.filter(created_at__date__range=[start_date, end_date])
    for m in cancel_qs.values('product_id', 'sale_id', 'quantity'):
        pid, sid, q = m['product_id'], m['sale_id'], float(m['quantity'] or 0)
        nd = anul_nd_map.get(pid)
        if nd and sid in nd['tickets']:
            nd['qty'] -= q  # devolución de una anulada del período: netea
        else:
            dev_ant_map[pid] = dev_ant_map.get(pid, 0.0) + q  # dev. de venta vieja

    product_sales_data = []
    for product in products:
        ps = sold_map.get(product.id, {})
        stock_end = stock_map.get(product.id, float(product.stock or 0))
        # Sin movimientos registrados el stock no cambió: inicio = cierre.
        stock_start = stock_start_map.get(product.id, stock_end)
        pvp = float(product.pvp or 0)
        product_sales_data.append({
            'rank': 0,
            'product': product.name,
            'quantity': int(round(float(ps.get('total_quantity') or 0))),
            'price': pvp,
            'total': float(ps.get('total_sales') or 0),
            'stock': int(round(stock_end)),
            'stock_start': int(round(stock_start)),
            'stock_value': stock_end * pvp
        })
        ent = entry_map.get(product.id)
        stock_in = int(round(ent['qty'])) if ent else 0
        if ent:
            # "había N al cargar" = stock justo antes de la última entrada:
            # toda la celda describe el mismo evento (cuándo/cómo/qué había)
            detail = '%s · %s · había %d al cargar' % (
                timezone.localtime(ent['last_at']).strftime('%d/%m %H:%M'),
                ENTRY_LABELS.get(ent['last_type'], ent['last_type']),
                round(ent['last_before']))
            if ent['loads'] > 1:
                detail += ' (×%d cargas)' % ent['loads']
        else:
            detail = ''
        product_sales_data[-1].update({
            'stock_in': stock_in,
            'stock_in_detail': detail,
        })
        nd = anul_nd_map.get(product.id)
        anul_nd_qty = nd['qty'] if nd and nd['qty'] > 0.01 else 0
        if anul_nd_qty:
            tickets = ' #' + ', #'.join(str(t) for t in sorted(nd['tickets']))
            product_sales_data[-1].update({
                'cancelled_noreturn': int(round(anul_nd_qty)),
                'cancelled_noreturn_detail': '−%d anulada s/dev (%s)' % (round(anul_nd_qty), tickets),
            })
        dev_ant = dev_ant_map.get(product.id, 0.0)
        if dev_ant > 0.01:
            product_sales_data[-1]['dev_ant_detail'] = '+%d dev. anulación ant.' % round(dev_ant)
        # Residual: lo que movió el stock y no es ingreso/venta/anulada/dev.
        # (ajustes manuales, ediciones de venta, transferencias salientes…)
        # Si no es cero se muestra para que la fila reconcilie siempre.
        qty_f = float(ps.get('total_quantity') or 0)
        residual = (stock_end - stock_start) - (stock_in + dev_ant - qty_f - anul_nd_qty)
        if abs(residual) > 0.5:
            product_sales_data[-1]['other_moves_detail'] = '%+d otros mov.' % round(residual)

    if only_sold:
        product_sales_data = [p for p in product_sales_data if p['quantity'] > 0]

    product_sales_data.sort(key=lambda x: (-x['quantity'], x['product']))
    for idx, ps in enumerate(product_sales_data, 1):
        ps['rank'] = idx

    grand_total = sum(p['total'] for p in product_sales_data)
    return product_sales_data, grand_total


def get_stock_control_data(start_date, end_date, company_id=None, category_id=None, only_active=False):
    """Control de stock por producto, formato simple:
    Tenía + Entró − Salió ± Ajustes = Al cierre | Ahora (stock real al consultar).

    - Salió: unidades que dejaron el depósito (mostrador + fiadas + anuladas sin devolución).
    - Ajustes: todo otro movimiento auditado del período (devoluciones, correcciones,
      ediciones de venta, anulaciones de remito/fiado, transferencias salientes…).
    - Ahora: stock real del producto al momento de la consulta (no el del cierre);
      'post_period' muestra cuánto se movió después del fin del período.
    """
    from collections import defaultdict

    # Inventario base
    inv_qs = Product.objects.all().order_by('name')
    if company_id:
        inv_qs = inv_qs.filter(company_id=company_id)
    if category_id:
        inv_qs = inv_qs.filter(cat_id=category_id)
    products = list(inv_qs)
    prod_ids = [p.id for p in products]

    date_range = [start_date, end_date] if start_date and end_date else None

    # Cobros de CC que generaron venta (se excluyen de DetSale para no duplicar)
    cobro_sales = EmployeeAccountSale.objects.filter(
        is_paid=True, related_sale_id__isnull=False)
    if company_id:
        cobro_sales = cobro_sales.filter(company_id=company_id)
    cobro_sale_ids = cobro_sales.values('related_sale_id')

    # Salidas por mostrador: ventas confirmadas (sin 'debt' ni cobros de CC)
    counter_qs = DetSale.objects.filter(
        sale__is_budget=False, sale__status='confirmed'
    ).exclude(sale__payment_method='debt').exclude(sale_id__in=cobro_sale_ids)
    if company_id:
        counter_qs = counter_qs.filter(sale__company_id=company_id)
    if date_range:
        counter_qs = counter_qs.filter(sale__date_joined__date__range=date_range)
    if category_id:
        counter_qs = counter_qs.filter(prod__cat_id=category_id)
    counter_map = {r['prod_id']: float(r['q'] or 0)
                   for r in counter_qs.values('prod_id').annotate(q=Sum('cant'))}

    # Salidas por fiado (cuentas corrientes no anuladas)
    fiado_qs = DetEmployeeAccount.objects.filter(employee_account__is_cancelled=False)
    if company_id:
        fiado_qs = fiado_qs.filter(employee_account__company_id=company_id)
    if date_range:
        fiado_qs = fiado_qs.filter(employee_account__date_joined__date__range=date_range)
    if category_id:
        fiado_qs = fiado_qs.filter(prod__cat_id=category_id)
    fiado_map = {r['prod_id']: float(r['q'] or 0)
                 for r in fiado_qs.values('prod_id').annotate(q=Sum('cant'))}

    # Unidades de ventas ANULADAS en el período sin devolución de stock
    anul_qs = DetSale.objects.filter(sale__status='cancelled', sale__is_budget=False)
    if company_id:
        anul_qs = anul_qs.filter(sale__company_id=company_id)
    if date_range:
        anul_qs = anul_qs.filter(sale__date_joined__date__range=date_range)
    if category_id:
        anul_qs = anul_qs.filter(prod__cat_id=category_id)
    anul_map = {}
    for r in anul_qs.values('prod_id').annotate(q=Sum('cant')):
        anul_map[r['prod_id']] = {'qty': float(r['q'] or 0), 'tickets': set()}
    for d in anul_qs.values('prod_id', 'sale_id'):
        anul_map[d['prod_id']]['tickets'].add(d['sale_id'])

    # Devoluciones por anulación: netean las anuladas del período; el resto
    # (devoluciones de ventas viejas) queda como ajuste positivo
    cancel_qs = StockMovement.objects.filter(
        product_id__in=prod_ids, movement_type='sale_cancel', quantity__gt=0)
    if company_id:
        cancel_qs = cancel_qs.filter(company_id=company_id)
    if date_range:
        cancel_qs = cancel_qs.filter(created_at__date__range=date_range)
    dev_ant_map = defaultdict(float)
    for m in cancel_qs.values('product_id', 'sale_id', 'quantity'):
        pid, sid, q = m['product_id'], m['sale_id'], float(m['quantity'] or 0)
        nd = anul_map.get(pid)
        if nd and sid in nd['tickets']:
            nd['qty'] -= q
        else:
            dev_ant_map[pid] += q

    # Stock al cierre e inicio del período (reconstruido desde movimientos)
    stock_map, stock_start_map = {}, {}
    if end_date:
        for m in StockMovement.objects.filter(
                product_id__in=prod_ids, created_at__date__lte=end_date
        ).order_by('created_at', 'id').values('product_id', 'stock_after'):
            stock_map[m['product_id']] = float(m['stock_after'])
        for m in StockMovement.objects.filter(
                product_id__in=prod_ids, created_at__date__gt=end_date
        ).order_by('created_at', 'id').values('product_id', 'stock_before'):
            stock_map.setdefault(m['product_id'], float(m['stock_before']))
    if start_date:
        for m in StockMovement.objects.filter(
                product_id__in=prod_ids, created_at__date__lt=start_date
        ).order_by('created_at', 'id').values('product_id', 'stock_after'):
            stock_start_map[m['product_id']] = float(m['stock_after'])
        for m in StockMovement.objects.filter(
                product_id__in=prod_ids, created_at__date__gte=start_date
        ).order_by('created_at', 'id').values('product_id', 'stock_before'):
            stock_start_map.setdefault(m['product_id'], float(m['stock_before']))

    # Entradas del período: cargas, remitos, importaciones, syncs, transferencias
    ENTRY_TYPES = ('manual', 'remito', 'quick_add', 'import', 'sync', 'transfer')
    ENTRY_LABELS = {
        'manual': 'Manual', 'remito': 'Remito', 'quick_add': 'Carga rápida',
        'import': 'Importación', 'sync': 'Sync', 'transfer': 'Transfer.',
    }
    entry_map = {}
    entry_qs = StockMovement.objects.filter(
        product_id__in=prod_ids, movement_type__in=ENTRY_TYPES, quantity__gt=0)
    if company_id:
        entry_qs = entry_qs.filter(company_id=company_id)
    if date_range:
        entry_qs = entry_qs.filter(created_at__date__range=date_range)
    for m in entry_qs.order_by('created_at', 'id').values(
            'product_id', 'quantity', 'created_at', 'movement_type', 'stock_before'):
        e = entry_map.setdefault(m['product_id'], {'qty': 0.0, 'loads': 0})
        e['qty'] += float(m['quantity'])
        e['loads'] += 1
        e['last_at'] = m['created_at']
        e['last_type'] = m['movement_type']
        e['last_before'] = float(m['stock_before'])

    # Ajustes: cualquier movimiento auditado del período que no sea venta/fiado
    # ni entrada de mercadería (devoluciones, correcciones, ediciones, anulaciones)
    ADJ_LABELS = {
        'sale_cancel': 'Devolución', 'employee_account_cancel': 'Fiado anulado',
        'sale_edit': 'Edición de venta', 'sale_delete': 'Venta eliminada',
        'remito_cancel': 'Remito anulado', 'manual': 'Ajuste manual',
        'transfer': 'Transferencia', 'remito': 'Remito', 'import': 'Importación',
        'quick_add': 'Carga rápida', 'sync': 'Sync',
    }
    adj_qs = StockMovement.objects.filter(product_id__in=prod_ids).exclude(
        movement_type__in=('sale', 'employee_account')).exclude(
        movement_type__in=ENTRY_TYPES, quantity__gt=0).exclude(
        movement_type='sale_cancel', quantity__gt=0)
    if company_id:
        adj_qs = adj_qs.filter(company_id=company_id)
    if date_range:
        adj_qs = adj_qs.filter(created_at__date__range=date_range)
    adj_map = defaultdict(lambda: defaultdict(float))
    for m in adj_qs.values('product_id', 'movement_type').annotate(q=Sum('quantity')):
        pid, mt, q = m['product_id'], m['movement_type'], float(m['q'] or 0)
        adj_map[pid][mt] += q

    rows = []
    for product in products:
        stock_end = stock_map.get(product.id, float(product.stock or 0))
        stock_start = stock_start_map.get(product.id, stock_end)
        stock_now = float(product.stock or 0)

        counter = counter_map.get(product.id, 0.0)
        fiado = fiado_map.get(product.id, 0.0)
        nd = anul_map.get(product.id)
        anul_nd = nd['qty'] if nd and nd['qty'] > 0.01 else 0.0
        exits = counter + fiado + anul_nd

        ent = entry_map.get(product.id)
        stock_in = ent['qty'] if ent else 0.0
        in_detail = ''
        if ent:
            in_detail = '%s · %s · había %d al cargar' % (
                timezone.localtime(ent['last_at']).strftime('%d/%m %H:%M'),
                ENTRY_LABELS.get(ent['last_type'], ent['last_type']),
                round(ent['last_before']))
            if ent['loads'] > 1:
                in_detail += ' (×%d cargas)' % ent['loads']

        adjusts = []
        adjust_total = 0.0
        if dev_ant_map.get(product.id, 0.0) > 0.01:
            q = dev_ant_map[product.id]
            adjusts.append({'label': 'Devolución', 'qty': q})
            adjust_total += q
        for mt, q in adj_map.get(product.id, {}).items():
            if abs(q) > 0.01:
                adjusts.append({'label': ADJ_LABELS.get(mt, mt), 'qty': q})
                adjust_total += q

        # Residual: lo que cambió el stock sin explicación en los movimientos
        expected = stock_start + stock_in + adjust_total - exits
        residual = stock_end - expected
        if abs(residual) > 0.5:
            adjusts.append({'label': 'Sin registrar', 'qty': residual})
            adjust_total += residual

        row = {
            'product': product.name,
            'stock_start': int(round(stock_start)),
            'stock_in': int(round(stock_in)),
            'stock_in_detail': in_detail,
            'exits': int(round(exits)),
            'exits_detail': ' · '.join(filter(None, [
                '%d vendidas' % round(counter) if counter else '',
                '%d fiadas' % round(fiado) if fiado else '',
                '%d anulada s/dev' % round(anul_nd) if anul_nd else '',
            ])),
            'adjust_total': int(round(adjust_total)),
            'adjusts': adjusts,
            'stock_end': int(round(stock_end)),
            'stock_now': int(round(stock_now)),
            'post_period': int(round(stock_now - stock_end)),
            'has_activity': bool(exits or stock_in or adjusts or (stock_now - stock_end)),
        }
        if not only_active or row['has_activity']:
            rows.append(row)

    rows.sort(key=lambda r: (-r['exits'], r['product']))
    return rows


def _cc_metodo_cobro(sale):
    """Texto del método de cobro de una venta de cobro de CC (maneja combinados)."""
    if not sale:
        return ''
    pm = sale.payment_method
    if pm == 'combined' or (pm and '+' in pm):
        pd = sale.payment_details or {}
        plist = pd.get('payments', []) if isinstance(pd, dict) else (pd if isinstance(pd, list) else [])
        labels = {'cash': 'Efectivo', 'mp': 'MP', 'transfer': 'Transf.', 'card': 'Tarjeta', 'check': 'Cheque'}
        if plist:
            return ' + '.join(
                f"{labels.get(p.get('method'), p.get('method') or 'Otro')} {fmt_money_ar(float(p.get('amount_final') or p.get('amount', 0)))}"
                for p in plist if isinstance(p, dict)
            )
        return 'Combinada'
    return sale.get_payment_method_display()


def get_cc_report_data(start_date, end_date, company_id=None):
    """Cuentas corrientes con actividad en el período: fiadas en el rango
    o cobradas en el rango (aunque hayan sido fiadas antes).
    Devuelve (rows, totals) reutilizable por web, CSV, Excel y PDF."""
    from django.db.models import Q

    accs = EmployeeAccountSale.objects.filter(is_cancelled=False)
    if company_id:
        accs = accs.filter(company_id=company_id)
    if start_date and end_date:
        accs = accs.filter(
            Q(date_joined__date__range=[start_date, end_date])
            | Q(paid_date__date__range=[start_date, end_date])
        )
    accs = accs.select_related('client', 'employee', 'company').prefetch_related('detemployeeaccount_set__prod')

    sale_ids = [a.related_sale_id for a in accs if a.related_sale_id]
    sales_map = {s.id: s for s in Sale.objects.filter(id__in=sale_ids)}

    rows = []
    for acc in accs:
        dt = timezone.localtime(acc.date_joined)
        paid_dt = timezone.localtime(acc.paid_date) if acc.paid_date else None
        products = '\n'.join(
            f"{d.prod.name} x{float(d.cant or 0):g}"
            for d in acc.detemployeeaccount_set.all()
        ) or '(sin detalle)'
        total = float(acc.total or 0)
        abonado = float(acc.amount_paid() or 0)
        saldo = float(acc.balance() or 0)
        rs = sales_map.get(acc.related_sale_id)
        metodo = _cc_metodo_cobro(rs)
        if acc.is_paid and not metodo:
            metodo = 'Abonos parciales' if abonado else 'Marcada paga (sin ticket)'
        ticket = f"TK-{rs.id:06d}" if rs else ''
        if acc.is_paid:
            estado = 'Cobrada'
        elif abonado > 0:
            estado = 'Parcial'
        else:
            estado = 'Debe'
        dias = ((paid_dt.date() if paid_dt else timezone.localdate()) - dt.date()).days
        rows.append({
            'id': acc.id,
            'fecha': dt.strftime('%d/%m/%y'),
            'fecha_full': dt.strftime('%d/%m/%Y %H:%M'),
            'titular': acc.account_holder_name(),
            'products': products,
            'total': total,
            'abonado': abonado,
            'saldo': saldo,
            'estado': estado,
            'cobrado_el': paid_dt.strftime('%d/%m/%y') if paid_dt else '',
            'metodo': metodo,
            'ticket': ticket,
            'dias': dias,
            'sort_key': dt.strftime('%Y-%m-%d %H:%M'),
        })

    # Primero las que debe/parciales (más viejas arriba), después las cobradas
    rows.sort(key=lambda r: (0 if r['estado'] in ('Debe', 'Parcial') else 1, r['sort_key']))

    totals = {
        'count': len(rows),
        'total_fiado': sum(r['total'] for r in rows),
        'debe_count': sum(1 for r in rows if r['estado'] in ('Debe', 'Parcial')),
        'debe_total': sum(r['total'] for r in rows if r['estado'] in ('Debe', 'Parcial')),
        'debe_saldo': sum(r['saldo'] for r in rows if r['estado'] in ('Debe', 'Parcial')),
        'cobradas_count': sum(1 for r in rows if r['estado'] == 'Cobrada'),
        'cobradas_total': sum(r['total'] for r in rows if r['estado'] == 'Cobrada'),
    }
    return rows, totals


def get_weekly_close_data(sales, start_date, end_date, active_cid=None):
    """Planilla "cierre semanal" (estilo Excel de AcroActivo): una fila por dia,
    columnas por metodo de pago + gastos, y resumen venta - gastos - compras.
    Gastos/compras se leen de Expense: los pagos de mercaderia (proveedor
    cargado o descripcion "CAMION ...") van a Compras; el resto a Gastos.
    """
    from collections import OrderedDict
    from core.erp.models import Expense

    day_names = ['Lunes', 'Martes', 'Miércoles', 'Jueves',
                 'Viernes', 'Sábado', 'Domingo']
    start_d = datetime.strptime(start_date, '%Y-%m-%d').date()
    end_d = datetime.strptime(end_date, '%Y-%m-%d').date()

    day_acc = OrderedDict()
    d = start_d
    while d <= end_d:
        day_acc[d] = {'cash': 0.0, 'mp': 0.0, 'transfer': 0.0,
                      'card': 0.0, 'check': 0.0, 'other': 0.0,
                      'gastos': 0.0}
        d += timedelta(days=1)

    # debt = fiados: no es plata que entro, se excluye igual que
    # en el reporte por metodo de pago
    for sale in sales.exclude(payment_method='debt'):
        dkey = timezone.localtime(sale.date_joined).date()
        if dkey not in day_acc:
            continue
        acc = day_acc[dkey]
        pm = sale.payment_method
        parts = None
        if pm == 'combined' or (pm and '+' in pm):
            pd = getattr(sale, 'payment_details', [])
            parts = (pd.get('payments', []) if isinstance(pd, dict)
                     else (pd if isinstance(pd, list) else []))
        if parts:
            for part in parts:
                if not isinstance(part, dict):
                    continue
                m = part.get('method', '')
                amt = float(part.get('amount_final') or part.get('amount') or 0)
                acc[m if m in ('cash', 'mp', 'transfer', 'card', 'check') else 'other'] += amt
        else:
            acc[pm if pm in ('cash', 'mp', 'transfer', 'card', 'check') else 'other'] += float(sale.total)

    compras = []
    exp_qs = Expense.objects.using(sales.db).filter(
        is_active=True, date__range=[start_d, end_d])
    if active_cid:
        exp_qs = exp_qs.filter(company_id=active_cid)
    for e in exp_qs.order_by('date', 'id'):
        desc = (e.description or '').strip()
        if desc.upper().startswith('CAMION') or e.supplier_id:
            compras.append({
                'date': e.date.strftime('%d/%m/%Y'),
                'description': desc,
                'supplier': e.supplier.name if e.supplier_id else '',
                'payment_method': e.get_payment_method_display(),
                'amount': float(e.amount),
            })
        elif e.date in day_acc:
            day_acc[e.date]['gastos'] += float(e.amount)
    compras_total = sum(c['amount'] for c in compras)

    days = []
    tot = {'cash': 0.0, 'mp': 0.0, 'transfer': 0.0, 'card': 0.0,
           'check': 0.0, 'other': 0.0, 'gastos': 0.0}
    for dkey, acc in day_acc.items():
        for k in tot:
            tot[k] += acc[k]
        days.append({'date': dkey.strftime('%d/%m/%Y'),
                     'weekday': day_names[dkey.weekday()], **acc})

    # Comision MP + tarjetas (convenio que usa Cintia: 1,6%)
    comision = (tot['mp'] + tot['card']) * 0.016
    venta = tot['cash'] + tot['mp'] + tot['transfer'] + tot['card'] + tot['check'] + tot['other']
    gastos_total = tot['gastos'] + comision
    neto = venta - gastos_total

    return {
        'days': days,
        'totals': tot,
        'comision_mp': comision,
        'comision_pct': 1.6,
        'venta': venta,
        'gastos': gastos_total,
        'gastos_sin_comision': tot['gastos'],
        'neto': neto,
        'compras': compras,
        'compras_total': compras_total,
        'diferencia': neto - compras_total,
    }


class OperatorSalesReportView(LoginRequiredMixin, ValidatePermissionRequiredMixin, TemplateView):
    template_name = 'operator_reports/sales_report.html'
    permission_required = 'erp.view_sale'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['title'] = 'Reporte de Ventas'
        context['companies'] = Company.objects.filter(is_active=True)
        
        # Get company from session or user
        active_cid = get_active_company_id(self.request)
        context['active_company_id'] = active_cid
        
        # Categorías para filtro
        if active_cid:
            context['categories'] = Category.objects.filter(company_id=active_cid).order_by('name')
        else:
            context['categories'] = Category.objects.all().order_by('name')
        
        return context

    def post(self, request, *args, **kwargs):
        data = {}
        try:
            action = request.POST.get('action')
            
            if action == 'get_report':
                report_type = request.POST.get('report_type', 'daily')
                report_format = request.POST.get('report_format', 'payment')
                company_id = request.POST.get('company', '')
                start_date = request.POST.get('start_date', '')
                end_date = request.POST.get('end_date', '')
                category_id = request.POST.get('category', '')
                only_sold = bool(request.POST.get('only_sold'))
                
                # Get company filter
                active_cid = get_active_company_id(request)
                
                if company_id and (self.request.user.is_superuser or not active_cid):
                    active_cid = company_id if company_id else active_cid
                
                # Get dates - only recalculate if not provided from frontend
                if not start_date or not end_date:
                    if report_type == 'daily':
                        start_date = timezone.localdate().strftime('%Y-%m-%d')
                        end_date = start_date
                    elif report_type == 'weekly':
                        end_date = timezone.localdate().strftime('%Y-%m-%d')
                        start_date = (timezone.localdate() - timedelta(days=7)).strftime('%Y-%m-%d')
                    elif report_type == 'monthly':
                        end_date = timezone.localdate().strftime('%Y-%m-%d')
                        start_date = (timezone.localdate() - timedelta(days=30)).strftime('%Y-%m-%d')
                
                # Build filters
                filters = {'is_budget': False, 'status': 'confirmed'}
                if active_cid:
                    filters['company_id'] = active_cid
                if start_date and end_date:
                    filters['date_joined__date__range'] = [start_date, end_date]

                # Get sales data
                sales = Sale.objects.filter(**filters).order_by('-date_joined')

                # Filtro por categoría: solo ventas que tienen productos de la categoría
                if category_id:
                    sales = sales.filter(detsale__prod__cat_id=category_id).distinct()
                
                # Si el formato es análisis IA, generar resumen + llamada al modelo
                if report_format == 'ai_analysis':
                    try:
                        from core.erp.services.reporte_ia import build_summary, analizar
                        summary = build_summary(sales, start_date, end_date, active_cid, user=request.user)
                        analysis = analizar(summary)
                        data = {
                            'success': True,
                            'report_format': 'ai_analysis',
                            'analysis': analysis,
                            'summary_ventas': summary['ventas'],
                            'balance': summary['balance'],
                            'generado_por': summary['generado_por'],
                            'empresa': summary['empresa'],
                            'start_date': start_date,
                            'end_date': end_date
                        }
                    except Exception as e:
                        data = {'success': False, 'error': f'Error al generar análisis IA: {str(e)}'}

                # Si el formato es ranking de productos, calcular agrupación por producto
                elif report_format == 'products':
                    try:
                        product_sales_data, grand_total = get_product_ranking_data(
                            sales, start_date, end_date, company_id=active_cid, category_id=category_id,
                            only_sold=only_sold
                        )
                        
                        data = {
                            'success': True,
                            'report_format': 'products',
                            'products': product_sales_data,
                            'total_amount': grand_total,
                            'period_type': report_type,
                            'start_date': start_date,
                            'end_date': end_date
                        }
                    except Exception as e:
                        print(f"Error en consulta de productos: {e}")
                        data = {
                            'success': False,
                            'error': f'Error al procesar productos: {str(e)}'
                        }

                elif report_format == 'stock_control':
                    # Control de stock: tenía + entró − salió ± ajustes = cierre | ahora
                    try:
                        rows = get_stock_control_data(
                            start_date, end_date, company_id=active_cid,
                            category_id=category_id, only_active=only_sold)
                        data = {
                            'success': True,
                            'report_format': 'stock_control',
                            'rows': rows,
                            'period_type': report_type,
                            'start_date': start_date,
                            'end_date': end_date,
                        }
                    except Exception as e:
                        print(f"Error en control de stock: {e}")
                        data = {'success': False, 'error': f'Error en control de stock: {str(e)}'}

                elif report_format == 'cc':
                    # Control de cuentas corrientes: debe/fiados y cobradas del período
                    rows, totals = get_cc_report_data(start_date, end_date, active_cid)
                    data = {
                        'success': True,
                        'report_format': 'cc',
                        'accounts': rows,
                        'totals': totals,
                        'period_type': report_type,
                        'start_date': start_date,
                        'end_date': end_date
                    }

                elif report_format == 'fiscal':
                    # Reporte detalle fiscal con IVA y comprobantes AFIP
                    fiscal_sales = []
                    for sale in sales.select_related('cli', 'company').prefetch_related('detsale_set__prod'):
                        det_sales = sale.detsale_set.all()
                        products_str = _products_summary(det_sales)
                        date_joined = timezone.localtime(sale.date_joined)

                        # Número de comprobante
                        if sale.is_invoiced:
                            if sale.afip_voucher_number:
                                ticket_number = f"{sale.invoice_pos}-{sale.afip_voucher_number:08d}"
                            else:
                                ticket_number = sale.invoice_number or ''
                        else:
                            if sale.local_sale_id:
                                ticket_number = f"TK-{sale.local_sale_id:06d}"
                            else:
                                ticket_number = f"TK-{sale.id:06d}"

                        client = sale.cli
                        client_name = client.names if client else 'Anónimo'
                        client_cuit = client.cuit if client else ''

                        fiscal_sales.append({
                            'id': sale.id,
                            'date': date_joined.strftime('%d/%m/%Y %H:%M'),
                            'ticket_number': ticket_number,
                            'invoice_type': f"Factura {sale.invoice_type}" if sale.is_invoiced else ('Ticket X' if sale.is_ticket_x else 'Ticket'),
                            'is_invoiced': sale.is_invoiced,
                            'is_credit_note': sale.is_credit_note,
                            'afip_cae': sale.afip_cae or '',
                            'afip_cae_vto': sale.afip_cae_vto.strftime('%d/%m/%Y') if sale.afip_cae_vto else '',
                            'afip_voucher_number': sale.afip_voucher_number or '',
                            'client': client_name,
                            'client_cuit': client_cuit,
                            'products': products_str,
                            'subtotal': float(sale.subtotal),
                            'iva': float(sale.iva),
                            'total': float(sale.total),
                            'payment_method_name': sale.get_payment_method_display(),
                            'company': sale.company.name if sale.company else 'N/A'
                        })

                    data = {
                        'success': True,
                        'report_format': 'fiscal',
                        'sales': fiscal_sales,
                        'total_subtotal': sum(float(s.subtotal) for s in sales),
                        'total_iva': sum(float(s.iva) for s in sales),
                        'total_total': sum(float(s.total) for s in sales),
                        'period_type': report_type,
                        'start_date': start_date,
                        'end_date': end_date
                    }
                elif report_format == 'weekly_close':
                    # Planilla "cierre semanal" (estilo Excel de Cintia)
                    data = get_weekly_close_data(sales, start_date, end_date, active_cid)
                    data.update({
                        'success': True,
                        'report_format': 'weekly_close',
                        'period_type': report_type,
                        'start_date': start_date,
                        'end_date': end_date
                    })
                else:
                    # Calculate totals (formato por método de pago agrupado por venta)
                    # Ventas 'debt' = fiados: no son plata que entró, van al
                    # reporte de control de CC (se excluyen para que el total
                    # coincida con la suma de las columnas de método)
                    sales = sales.exclude(payment_method='debt')
                    total_sales = sales.aggregate(
                        total=Sum('total'),
                        subtotal=Sum('subtotal'),
                        iva=Sum('iva'),
                        count=Count('id')
                    )
                
                    # Calculate totals by payment method
                    payment_totals = {}
                    payment_choices = {
                        'cash': 'Efectivo',
                        'card': 'Tarjeta',
                        'transfer': 'Transferencia',
                        'mp': 'Mercado Pago',
                        'check': 'Cheque',
                        'combined': 'Combinada'
                    }
                    
                    for method_key, method_name in payment_choices.items():
                        method_total = sales.filter(payment_method=method_key).aggregate(
                            total=Sum('total'),
                            subtotal=Sum('subtotal'),
                            iva=Sum('iva'),
                            count=Count('id')
                        )
                        payment_totals[method_key] = {
                            'name': method_name,
                            'total': float(method_total['total'] or 0),
                            'subtotal': float(method_total['subtotal'] or 0),
                            'iva': float(method_total['iva'] or 0),
                            'count': method_total['count'] or 0
                        }
                    
                    # Mapear ventas originadas en cuentas corrientes
                    cc_map = {}
                    cc_paid_ids = set()
                    cc_details_map = {}
                    for acc in EmployeeAccountSale.objects.filter(
                        related_sale_id__in=sales.values('id')
                    ).select_related('client', 'employee').prefetch_related('detemployeeaccount_set__prod'):
                        titular = ''
                        if acc.client_id and acc.client:
                            titular = acc.client.names
                        elif acc.employee_id and acc.employee:
                            titular = acc.employee.get_full_name() or acc.employee.username
                        cc_map[acc.related_sale_id] = titular
                        if acc.is_paid:
                            cc_paid_ids.add(acc.related_sale_id)
                        cc_details_map[acc.related_sale_id] = '<br/>'.join(
                            f"{d.prod.name} x{float(d.cant or 0):g}"
                            for d in acc.detemployeeaccount_set.all()
                        )

                    # Agrupar datos por venta
                    sales_list = []
                    for sale in sales:
                        # Obtener todos los productos de esta venta
                        det_sales = DetSale.objects.filter(sale=sale).select_related('prod')
                        products_str = _products_summary(det_sales)
                        # Si la venta no tiene detalles, usar los de la cuenta corriente origen
                        if not products_str:
                            products_str = cc_details_map.get(sale.id, '') or '<i>(sin detalle disponible)</i>'

                        # Distribuir el total según método de pago
                        sale_total = float(sale.total)
                        payment_method = sale.payment_method
                        payment_details = getattr(sale, 'payment_details', [])
                        
                        cash_amount = 0.0
                        mp_amount = 0.0
                        transfer_amount = 0.0
                        card_amount = 0.0
                        check_amount = 0.0
                        other_amount = 0.0

                        if payment_method == 'cash':
                            cash_amount = sale_total
                        elif payment_method == 'mp':
                            mp_amount = sale_total
                        elif payment_method == 'transfer':
                            transfer_amount = sale_total
                        elif payment_method == 'card':
                            card_amount = sale_total
                        elif payment_method == 'check':
                            check_amount = sale_total
                        elif payment_method == 'combined' or (payment_method and '+' in payment_method):
                            # Pagos combinados - usar los detalles de pago
                            # Puede ser lista directa o dict {'method_label':..,'payments':[..]}
                            if isinstance(payment_details, dict):
                                payments_list = payment_details.get('payments', [])
                            else:
                                payments_list = payment_details if isinstance(payment_details, list) else []
                            if payments_list:
                                for payment in payments_list:
                                    if isinstance(payment, dict):
                                        method = payment.get('method', '')
                                        amount = float(payment.get('amount_final') or payment.get('amount', 0))
                                        
                                        if method == 'cash':
                                            cash_amount += amount
                                        elif method == 'mp':
                                            mp_amount += amount
                                        elif method == 'transfer':
                                            transfer_amount += amount
                                        elif method == 'card':
                                            card_amount += amount
                                        elif method == 'check':
                                            check_amount += amount
                                        else:
                                            other_amount += amount
                            else:
                                other_amount = sale_total
                        else:
                            other_amount = sale_total
                        
                        # Formatear fecha y hora con zona horaria local
                        date_joined = timezone.localtime(sale.date_joined)
                        formatted_date = date_joined.strftime('%d/%m/%Y %H:%M')
                        
                        sales_list.append({
                            'id': sale.id,
                            'products': products_str,
                            'date': formatted_date,
                            'sort_key': date_joined.strftime('%Y-%m-%d %H:%M'),
                            'cash': cash_amount,
                            'mp': mp_amount,
                            'transfer': transfer_amount,
                            'card': card_amount,
                            'check': check_amount,
                            'other': other_amount,
                            'cc_payment': 0.0,
                            'total': sale_total,
                            'employee_account': cc_map.get(sale.id, ''),
                            'is_cobro': sale.id in cc_paid_ids
                        })

                    # Cobros de cuentas corrientes: la plata entró hoy pero la mercadería
                    # salió el día del fiado. Los montos quedan en su columna de método
                    # real (así el total coincide con la suma de columnas); el campo
                    # cc_payment solo sirve para marcar la fila como cobro.
                    for row in sales_list:
                        if row['is_cobro']:
                            row['cc_payment'] = row['total']

                    # Ordenar por fecha descendente (por fecha real, no por string dd/mm)
                    sales_list.sort(key=lambda x: x['sort_key'], reverse=True)
                    
                    # Calcular totales generales usando subtotal (PVP puro)
                    grand_total = sum(float(sale.subtotal) for sale in sales)
                    
                    data = {
                        'success': True,
                        'report_format': 'payment',
                        'sales': sales_list,
                        'total_amount': grand_total,
                        'total_count': total_sales['count'] or 0,
                        'payment_totals': payment_totals,
                        'period_type': report_type,
                        'start_date': start_date,
                        'end_date': end_date
                    }
                
            else:
                data['error'] = 'Acción no válida'
                
        except Exception as e:
            data['error'] = str(e)
            
        return JsonResponse(data, safe=False)


@login_required
def operator_sales_export(request):
    """Export sales data for operators"""
    if not request.user.has_perm('erp.view_sale'):
        from django.core.exceptions import PermissionDenied
        raise PermissionDenied
    
    try:
        report_type = request.GET.get('report_type', 'daily')
        report_format = request.GET.get('report_format', 'payment')
        company_id = request.GET.get('company', '')
        start_date = request.GET.get('start_date', '')
        end_date = request.GET.get('end_date', '')
        export_format = request.GET.get('format', 'csv')
        category_id = request.GET.get('category', '')
        only_sold = bool(request.GET.get('only_sold'))
        
        # Get company filter
        active_cid = get_active_company_id(request)
        
        if company_id and (request.user.is_superuser or not active_cid):
            active_cid = company_id if company_id else active_cid
        
        # Get dates - only recalculate if not provided from frontend
        if not start_date or not end_date:
            if report_type == 'daily':
                start_date = timezone.localdate().strftime('%Y-%m-%d')
                end_date = start_date
            elif report_type == 'weekly':
                end_date = timezone.localdate().strftime('%Y-%m-%d')
                start_date = (timezone.localdate() - timedelta(days=7)).strftime('%Y-%m-%d')
            elif report_type == 'monthly':
                end_date = timezone.localdate().strftime('%Y-%m-%d')
                start_date = (timezone.localdate() - timedelta(days=30)).strftime('%Y-%m-%d')
        
        # Build filters
        filters = {'is_budget': False, 'status': 'confirmed'}
        if active_cid:
            filters['company_id'] = active_cid
        if start_date and end_date:
            filters['date_joined__date__range'] = [start_date, end_date]

        # Get sales data
        sales = Sale.objects.filter(**filters).order_by('-date_joined')

        # Filtro por categoría
        if category_id:
            sales = sales.filter(detsale__prod__cat_id=category_id).distinct()
        
        if export_format == 'pdf':
            from django.http import HttpResponse
            if not REPORTLAB_AVAILABLE:
                return HttpResponse("Error: ReportLab no está instalado. Instale con: pip install reportlab", content_type='text/plain')
            
            if report_format == 'products':
                return generate_products_pdf_report(sales, start_date, end_date, active_cid, request.user, report_type, category_id=category_id, only_sold=only_sold)
            elif report_format == 'cc':
                return generate_cc_pdf_report(start_date, end_date, active_cid, request.user)
            elif report_format == 'weekly_close':
                return generate_weekly_close_pdf_report(sales, start_date, end_date, active_cid, request.user)
            else:
                return generate_pdf_report(sales, start_date, end_date, active_cid, request.user, report_type)
        
        elif export_format == 'csv':
            import csv
            from django.http import HttpResponse

            # Control de cuentas corrientes
            if report_format == 'cc':
                rows, totals = get_cc_report_data(start_date, end_date, active_cid)

                response = HttpResponse(content_type='text/csv')
                response['Content-Disposition'] = f'attachment; filename="cc_{start_date}_al_{end_date}.csv"'

                writer = csv.writer(response)
                company_name = "Todas las Empresas"
                if active_cid:
                    try:
                        company_name = Company.objects.get(id=active_cid).name
                    except Company.DoesNotExist:
                        pass
                user_name = request.user.get_full_name() or request.user.username
                writer.writerow([f"CONTROL DE CUENTAS CORRIENTES - {company_name}"])
                writer.writerow([f"Generado por: {user_name}"])
                writer.writerow([f"Período: {start_date} al {end_date}"])
                writer.writerow([f"Fecha de generación: {timezone.now().strftime('%d/%m/%Y %H:%M')}"])
                writer.writerow([])

                writer.writerow(['CC', 'Fecha fiado', 'Titular', 'Productos', 'Total', 'Abonado', 'Saldo',
                                 'Estado', 'Cobrada el', 'Método de cobro', 'Ticket cobro', 'Días'])

                for r in rows:
                    writer.writerow([
                        f"CC-{r['id']}", r['fecha_full'], r['titular'], r['products'],
                        r['total'], r['abonado'], r['saldo'], r['estado'],
                        r['cobrado_el'], r['metodo'], r['ticket'], r['dias']
                    ])

                writer.writerow([])
                writer.writerow(['RESUMEN'])
                writer.writerow(['Fiadas con actividad en el período', totals['count'], '', totals['total_fiado']])
                writer.writerow(['Que quedaron debiendo', totals['debe_count'], '', totals['debe_total'], '', 'Saldo:', totals['debe_saldo']])
                writer.writerow(['Cobradas en el período', totals['cobradas_count'], '', totals['cobradas_total']])

                return response

            # Control de stock
            if report_format == 'stock_control':
                rows = get_stock_control_data(
                    start_date, end_date, company_id=active_cid,
                    category_id=category_id, only_active=only_sold)

                response = HttpResponse(content_type='text/csv')
                response['Content-Disposition'] = f'attachment; filename="control_stock_{start_date}_al_{end_date}.csv"'

                writer = csv.writer(response)
                company_name = "Todas las Empresas"
                if active_cid:
                    try:
                        company_name = Company.objects.get(id=active_cid).name
                    except Company.DoesNotExist:
                        pass
                writer.writerow([f"CONTROL DE STOCK - {company_name}"])
                writer.writerow([f"Período: {start_date} al {end_date}"])
                writer.writerow([f"Fecha de generación: {timezone.now().strftime('%d/%m/%Y %H:%M')}"])
                writer.writerow([])

                writer.writerow(['Producto', 'Tenía', 'Entró', 'Salió', 'Detalle salidas',
                                 'Ajustes', 'Detalle ajustes', 'Al cierre', 'Stock ahora', 'Dif. post período'])
                for r in rows:
                    adj_detail = ' · '.join('%+d %s' % (round(a['qty']), a['label']) for a in r['adjusts'])
                    writer.writerow([
                        r['product'], r['stock_start'], r['stock_in'], r['exits'],
                        r['exits_detail'], r['adjust_total'], adj_detail,
                        r['stock_end'], r['stock_now'], r['post_period']
                    ])
                return response

            # Cierre semanal (planilla)
            if report_format == 'weekly_close':
                wc = get_weekly_close_data(sales, start_date, end_date, active_cid)

                response = HttpResponse(content_type='text/csv')
                response['Content-Disposition'] = f'attachment; filename="cierre_semanal_{start_date}_al_{end_date}.csv"'

                writer = csv.writer(response)
                company_name = "Todas las Empresas"
                if active_cid:
                    try:
                        company_name = Company.objects.get(id=active_cid).name
                    except Company.DoesNotExist:
                        pass
                writer.writerow([f"CIERRE SEMANAL - {company_name}"])
                writer.writerow([f"Período: {start_date} al {end_date}"])
                writer.writerow([f"Fecha de generación: {timezone.now().strftime('%d/%m/%Y %H:%M')}"])
                writer.writerow([])

                writer.writerow(['Día', 'Fecha', 'Efectivo', 'Mercado Pago', 'Transferencias',
                                 'Tarjeta', 'Cheque', 'Otros', 'Gastos'])
                for d in wc['days']:
                    writer.writerow([
                        d['weekday'], d['date'], d['cash'], d['mp'], d['transfer'],
                        d['card'], d['check'], d['other'], d['gastos']
                    ])
                writer.writerow([f"Comisión MP + tarjetas {wc['comision_pct']}%", '', '', '', '', '', '', '',
                                 round(wc['comision_mp'], 2)])
                t = wc['totals']
                writer.writerow(['TOTAL SEMANAL', '', t['cash'], t['mp'], t['transfer'],
                                 t['card'], t['check'], t['other'], round(wc['gastos'], 2)])
                writer.writerow([])
                writer.writerow(['VENTA DE LA SEMANA', round(wc['venta'], 2)])
                writer.writerow(['GASTOS', round(wc['gastos'], 2)])
                writer.writerow(['TOTAL', round(wc['neto'], 2)])
                if wc['compras']:
                    writer.writerow([])
                    writer.writerow(['COMPRAS DE LA SEMANA (mercadería)'])
                    for c in wc['compras']:
                        writer.writerow([c['date'], c['description'], c['supplier'],
                                         c['payment_method'], c['amount']])
                    writer.writerow(['Compras de la semana', '', '', '', wc['compras_total']])
                writer.writerow(['DIFERENCIA', round(wc['diferencia'], 2)])
                return response

            # Si es formato de productos, generar CSV de ranking
            if report_format == 'products':
                product_sales_data, grand_total = get_product_ranking_data(
                    sales, start_date, end_date, company_id=active_cid, category_id=category_id,
                    only_sold=only_sold
                )
                
                response = HttpResponse(content_type='text/csv')
                response['Content-Disposition'] = f'attachment; filename="ranking_productos_{start_date}_al_{end_date}.csv"'
                
                writer = csv.writer(response)
                writer.writerow(['REPORTE DE RANKING DE PRODUCTOS'])
                writer.writerow([f"Período: {start_date} al {end_date}"])
                writer.writerow([f"Fecha de generación: {timezone.now().strftime('%d/%m/%Y %H:%M')}"])
                if only_sold:
                    writer.writerow(['Filtro: solo productos con ventas'])
                writer.writerow([])
                
                writer.writerow(['Ranking', 'Producto', 'Cantidad Vendida', 'Anuladas s/dev', 'Ingresado', 'Detalle ingreso', 'Stock inicio', 'Stock al cierre', 'Otros mov.', 'PVP', 'Stock Valorizado', 'Total Ventas'])
                
                for product in product_sales_data:
                    otros = ' '.join(filter(None, [product.get('dev_ant_detail', ''), product.get('other_moves_detail', '')]))
                    writer.writerow([
                        product['rank'],
                        product['product'],
                        product['quantity'],
                        product.get('cancelled_noreturn', 0),
                        product['stock_in'],
                        product['stock_in_detail'],
                        product['stock_start'],
                        product['stock'],
                        otros,
                        product['price'],
                        round(product['stock_value'], 2),
                        product['total']
                    ])
                
                grand_total = sum(p['total'] for p in product_sales_data)
                total_quantity = sum(p['quantity'] for p in product_sales_data)
                
                writer.writerow([])
                writer.writerow(['Total General', '', total_quantity, '', '', '', '', '', '', '', '', grand_total])
                
                return response
            
            # CSV original para método de pago
            response = HttpResponse(content_type='text/csv')
            response['Content-Disposition'] = f'attachment; filename="ventas_{start_date}_al_{end_date}.csv"'
            
            writer = csv.writer(response)
            # Get company and user info for header
            company_name = "Todas las Empresas"
            if active_cid:
                try:
                    company = Company.objects.get(id=active_cid)
                    company_name = company.name
                except Company.DoesNotExist:
                    company_name = "Empresa Desconocida"
            
            user_name = request.user.get_full_name() or request.user.username
            
            # Add header information
            writer.writerow([f"REPORTE DE VENTAS - {company_name}"])
            writer.writerow([f"Generado por: {user_name}"])
            writer.writerow([f"Período: {start_date} al {end_date}"])
            writer.writerow([f"Fecha de generación: {timezone.now().strftime('%d/%m/%Y %H:%M')}"])
            writer.writerow([])
            
            writer.writerow(['Fecha', 'Ticket/Factura', 'Cliente', 'Productos', 'Efectivo', 'Mercado Pago', 'Transferencias', 'Tarjeta', 'Cheque', 'Total', 'Forma de Pago', 'Empresa'])

            cash_total = 0
            mp_total = 0
            transfer_total = 0
            card_total = 0
            check_total = 0
            other_total = 0
            cobros_total = 0

            # Ventas 'debt' = fiados: van al reporte de control de CC
            sales = sales.exclude(payment_method='debt')

            # Ventas que son cobros de cuentas corrientes: se marcan 'Cobro CC'
            cobro_ids = set(EmployeeAccountSale.objects.filter(
                is_paid=True, related_sale_id__isnull=False,
                related_sale_id__in=sales.values('id')
            ).values_list('related_sale_id', flat=True))

            for sale in sales:
                # Get invoice/ticket number
                if sale.is_invoiced:
                    ticket_number = sale.invoice_number
                else:
                    # Usar siempre el ID local para mantener consistencia
                    if hasattr(sale, 'local_sale_id') and sale.local_sale_id:
                        ticket_number = f"TK-{sale.local_sale_id:06d}"
                    else:
                        ticket_number = f"TK-{sale.id:06d}"
                
                sale_subtotal = float(sale.subtotal)  # Usar PVP puro sin IVA
                products_str = _products_summary(DetSale.objects.filter(sale=sale).select_related('prod'))
                
                # Distribute amount by payment method
                cash_amount = 0
                mp_amount = 0
                transfer_amount = 0
                card_amount = 0
                check_amount = 0
                other_amount = 0
                
                cc_payment = 0

                # Ventas 'debt' = fiados: van al reporte de control de CC
                if sale.payment_method == 'debt':
                    continue
                if sale.payment_method == 'cash':
                    cash_amount = sale_subtotal
                    cash_total += cash_amount
                elif sale.payment_method == 'mp':
                    mp_amount = sale_subtotal
                    mp_total += mp_amount
                elif sale.payment_method == 'transfer':
                    transfer_amount = sale_subtotal
                    transfer_total += transfer_amount
                elif sale.payment_method == 'card':
                    card_amount = sale_subtotal
                    card_total += card_amount
                elif sale.payment_method == 'check':
                    check_amount = sale_subtotal
                    check_total += check_amount
                elif sale.payment_method == 'combined' or (sale.payment_method and '+' in sale.payment_method):
                    # Combined payments - distribuir proporcionalmente
                    payment_details = getattr(sale, 'payment_details', [])
                    if isinstance(payment_details, dict):
                        payment_details = payment_details.get('payments', [])
                    sale_total = float(sale.total)
                    if payment_details and isinstance(payment_details, list) and sale_total > 0:
                        # amount_final incluye el recargo del plan de tarjeta
                        eff_total = sum(
                            float(p.get('amount_final') or p.get('amount', 0))
                            for p in payment_details if isinstance(p, dict)
                        ) or sale_total
                        for payment in payment_details:
                            if isinstance(payment, dict):
                                method = payment.get('method', '')
                                amount = float(payment.get('amount_final') or payment.get('amount', 0))
                                # Proporción de este método sobre lo efectivamente cobrado
                                proportion = amount / eff_total
                                # Aplicar proporción al subtotal de la venta
                                detail_amount = sale_subtotal * proportion

                                if method == 'cash':
                                    cash_amount += detail_amount
                                    cash_total += detail_amount
                                elif method == 'mp':
                                    mp_amount += detail_amount
                                    mp_total += detail_amount
                                elif method == 'transfer':
                                    transfer_amount += detail_amount
                                    transfer_total += detail_amount
                                elif method == 'card':
                                    card_amount += detail_amount
                                    card_total += detail_amount
                                elif method == 'check':
                                    check_amount += detail_amount
                                    check_total += detail_amount
                                else:
                                    # Método no reconocido
                                    other_amount += detail_amount
                                    other_total += detail_amount
                    else:
                        # If no details or invalid format
                        other_amount = sale_subtotal
                        other_total += other_amount
                else:
                    # Unrecognized method
                    other_amount = sale_subtotal
                    other_total += other_amount

                # Cobros de CC: la plata entró y queda en su columna de método
                # real (el total coincide con la suma de columnas); el monto
                # solo se acumula para la aclaración del resumen
                if sale.id in cobro_ids:
                    cc_payment = sale_subtotal
                    cobros_total += cc_payment

                writer.writerow([
                    timezone.localtime(sale.date_joined).strftime('%d/%m/%Y %H:%M'),
                    ticket_number,
                    sale.cli.names if sale.cli else 'Anónimo',
                    products_str,
                    cash_amount,
                    mp_amount,
                    transfer_amount,
                    card_amount,
                    check_amount,
                    sale_subtotal,
                    'Cobro CC' if sale.id in cobro_ids else sale.get_payment_method_display(),
                    sale.company.name if sale.company else 'N/A'
                ])

            # Add summary
            writer.writerow([])
            writer.writerow(['RESUMEN'])
            writer.writerow(['Efectivo', cash_total])
            writer.writerow(['Mercado Pago', mp_total])
            writer.writerow(['Transferencias', transfer_total])
            writer.writerow(['Tarjeta', card_total])
            writer.writerow(['Cheque', check_total])
            grand_total = cash_total + mp_total + transfer_total + card_total + check_total + other_total
            writer.writerow(['Ventas del período', grand_total])
            if cobros_total:
                writer.writerow(['Cobros de cuentas corrientes cobradas en el período (incluidos en los métodos)', cobros_total])
            writer.writerow(['Cantidad de Ventas', sales.count()])
            writer.writerow(['Promedio por Venta', grand_total / sales.count() if sales.count() else 0])
            
            # Add payment method breakdown
            writer.writerow([])
            writer.writerow(['DESGLOSE POR MÉTODO DE PAGO'])
            
            payment_choices = {
                'cash': 'Efectivo',
                'card': 'Tarjeta',
                'transfer': 'Transferencia',
                'mp': 'Mercado Pago',
                'check': 'Cheque',
                'combined': 'Combinada'
            }
            
            for method_key, method_name in payment_choices.items():
                method_sales = sales.filter(payment_method=method_key)
                if method_sales.exists():
                    method_total = method_sales.aggregate(total=Sum('total'))['total'] or 0
                    method_count = method_sales.count()
                    writer.writerow([method_name, f"${method_total:.2f}", f"({method_count} ventas)"])
            
            return response
        
        elif export_format == 'excel':
            if not OPENPYXL_AVAILABLE:
                return HttpResponse("Error: openpyxl no está instalado. Instale con: pip install openpyxl", content_type='text/plain')
            import openpyxl
            from openpyxl.styles import Font, Alignment, PatternFill, Border, Side
            from django.http import HttpResponse
            from io import BytesIO

            # Cierre semanal (planilla)
            if report_format == 'weekly_close':
                wc = get_weekly_close_data(sales, start_date, end_date, active_cid)

                response = HttpResponse(content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
                response['Content-Disposition'] = f'attachment; filename="cierre_semanal_{start_date}_al_{end_date}.xlsx"'

                wb = openpyxl.Workbook()
                ws = wb.active
                ws.title = 'Cierre semanal'

                company_name = "Todas las Empresas"
                if active_cid:
                    try:
                        company_name = Company.objects.get(id=active_cid).name
                    except Company.DoesNotExist:
                        pass
                user_name = request.user.get_full_name() or request.user.username

                ws.append(['CIERRE SEMANAL'])
                ws['A1'].font = Font(bold=True, size=16)
                ws.append([company_name])
                ws['A2'].font = Font(bold=True, size=14)
                ws.append([''])
                ws.append(['Generado por:', user_name])
                ws.append(['Período:', f'{start_date} al {end_date}'])
                ws.append([''])

                headers = ['Día', 'Fecha', 'Efectivo', 'Mercado Pago', 'Transferencias',
                           'Tarjeta', 'Cheque', 'Otros', 'Gastos']
                ws.append(headers)
                header_row = ws.max_row
                header_fill = PatternFill(start_color='366092', end_color='366092', fill_type='solid')
                thin_border = Border(left=Side(style='thin'), right=Side(style='thin'),
                                     top=Side(style='thin'), bottom=Side(style='thin'))
                for col_num in range(1, len(headers) + 1):
                    cell = ws.cell(row=header_row, column=col_num)
                    cell.font = Font(bold=True, color='FFFFFF')
                    cell.alignment = Alignment(horizontal='center')
                    cell.fill = header_fill

                for d in wc['days']:
                    ws.append([d['weekday'], d['date'], d['cash'] or None, d['mp'] or None,
                               d['transfer'] or None, d['card'] or None, d['check'] or None,
                               d['other'] or None, d['gastos'] or None])
                ws.append([f"Comisión MP + tarjetas {wc['comision_pct']}%", '', '', '', '', '', '', '',
                           round(wc['comision_mp'], 2)])
                t = wc['totals']
                ws.append(['TOTAL SEMANAL', '', t['cash'], t['mp'], t['transfer'],
                           t['card'], t['check'], t['other'], round(wc['gastos'], 2)])
                total_row = ws.max_row
                for col_num in range(1, len(headers) + 1):
                    ws.cell(row=total_row, column=col_num).font = Font(bold=True)
                ws.append([''])
                ws.append(['VENTA DE LA SEMANA', round(wc['venta'], 2)])
                ws.append(['GASTOS', round(wc['gastos'], 2)])
                ws.append(['TOTAL', round(wc['neto'], 2)])
                for r in range(total_row + 2, ws.max_row + 1):
                    ws.cell(row=r, column=1).font = Font(bold=True)
                if wc['compras']:
                    ws.append([''])
                    ws.append(['COMPRAS DE LA SEMANA (mercadería)'])
                    ws.cell(row=ws.max_row, column=1).font = Font(bold=True)
                    for c in wc['compras']:
                        ws.append([c['date'], c['description'], c['supplier'],
                                   c['payment_method'], c['amount']])
                    ws.append(['Compras de la semana', '', '', '', wc['compras_total']])
                    ws.cell(row=ws.max_row, column=1).font = Font(bold=True)
                ws.append(['DIFERENCIA', round(wc['diferencia'], 2)])
                ws.cell(row=ws.max_row, column=1).font = Font(bold=True)

                for row in ws.iter_rows(min_row=header_row, max_row=ws.max_row,
                                        min_col=1, max_col=len(headers)):
                    for cell in row:
                        cell.border = thin_border
                for col_letter, width in zip('ABCDEFGHI', [16, 12, 14, 14, 14, 12, 12, 12, 14]):
                    ws.column_dimensions[col_letter].width = width

                wb.save(response)
                return response

            # Control de cuentas corrientes
            if report_format == 'cc':
                rows, totals = get_cc_report_data(start_date, end_date, active_cid)

                response = HttpResponse(content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
                response['Content-Disposition'] = f'attachment; filename="cc_{start_date}_al_{end_date}.xlsx"'

                wb = openpyxl.Workbook()
                ws = wb.active
                ws.title = 'Cuentas Corrientes'

                company_name = "Todas las Empresas"
                if active_cid:
                    try:
                        company_name = Company.objects.get(id=active_cid).name
                    except Company.DoesNotExist:
                        pass
                user_name = request.user.get_full_name() or request.user.username

                ws.append(['CONTROL DE CUENTAS CORRIENTES'])
                ws['A1'].font = Font(bold=True, size=16)
                ws.append([company_name])
                ws['A2'].font = Font(bold=True, size=14)
                ws.append([''])
                ws.append(['Generado por:', user_name])
                ws.append(['Período:', f'{start_date} al {end_date}'])
                ws.append(['Fecha de generación:', timezone.now().strftime('%d/%m/%Y %H:%M')])
                ws.append([''])

                headers = ['CC', 'Fecha fiado', 'Titular', 'Productos', 'Total', 'Abonado', 'Saldo',
                           'Estado', 'Cobrada el', 'Método de cobro', 'Ticket cobro', 'Días']
                ws.append(headers)
                header_fill = PatternFill(start_color='366092', end_color='366092', fill_type='solid')
                thin_border = Border(left=Side(style='thin'), right=Side(style='thin'),
                                     top=Side(style='thin'), bottom=Side(style='thin'))
                for col_num in range(1, len(headers) + 1):
                    cell = ws.cell(row=8, column=col_num)
                    cell.font = Font(bold=True, color='FFFFFF')
                    cell.alignment = Alignment(horizontal='center')
                    cell.fill = header_fill
                    cell.border = thin_border

                row_num = 9
                for r in rows:
                    ws.append([
                        f"CC-{r['id']}", r['fecha_full'], r['titular'], r['products'],
                        r['total'], r['abonado'], r['saldo'], r['estado'],
                        r['cobrado_el'], r['metodo'], r['ticket'], r['dias']
                    ])
                    for col_num in range(1, len(headers) + 1):
                        cell = ws.cell(row=row_num, column=col_num)
                        cell.border = thin_border
                        if col_num in [5, 6, 7, 12]:
                            cell.alignment = Alignment(horizontal='right')
                        elif col_num == 4:
                            cell.alignment = Alignment(wrap_text=True, vertical='top')
                    if r['estado'] == 'Cobrada':
                        for col_num in range(1, len(headers) + 1):
                            ws.cell(row=row_num, column=col_num).fill = PatternFill(start_color='E2EFDA', end_color='E2EFDA', fill_type='solid')
                    elif r['estado'] == 'Debe':
                        for col_num in range(1, len(headers) + 1):
                            ws.cell(row=row_num, column=col_num).fill = PatternFill(start_color='FFF2CC', end_color='FFF2CC', fill_type='solid')
                    row_num += 1

                row_num += 1
                ws.append(['RESUMEN'])
                ws.cell(row=row_num, column=1).font = Font(bold=True)
                for label, count, amount in [
                    ('Fiadas con actividad en el período', totals['count'], totals['total_fiado']),
                    ('Que quedaron debiendo', totals['debe_count'], totals['debe_total']),
                    (f"Saldo pendiente de las que debe", '', totals['debe_saldo']),
                    ('Cobradas en el período', totals['cobradas_count'], totals['cobradas_total']),
                ]:
                    row_num += 1
                    ws.append([label, count, '', amount])
                    ws.cell(row=row_num, column=1).font = Font(bold=True)
                    ws.cell(row=row_num, column=4).font = Font(bold=True)
                    ws.cell(row=row_num, column=4).alignment = Alignment(horizontal='right')

                for col_num, width in enumerate([9, 17, 22, 40, 13, 12, 13, 10, 12, 26, 13, 7], 1):
                    ws.column_dimensions[openpyxl.utils.get_column_letter(col_num)].width = width

                excel_file = BytesIO()
                wb.save(excel_file)
                excel_file.seek(0)
                response.write(excel_file.read())
                return response

            response = HttpResponse(content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
            response['Content-Disposition'] = f'attachment; filename="ventas_{start_date}_al_{end_date}.xlsx"'
            
            wb = openpyxl.Workbook()
            ws = wb.active
            ws.title = 'Reporte de Ventas'
            
            # Get company and user info for header
            company_name = "Todas las Empresas"
            if active_cid:
                try:
                    company = Company.objects.get(id=active_cid)
                    company_name = company.name
                except Company.DoesNotExist:
                    company_name = "Empresa Desconocida"
            
            user_name = request.user.get_full_name() or request.user.username
            
            # Add header information
            ws.append(['REPORTE DE VENTAS'])
            ws.merge_cells('A1:M1')
            ws['A1'].font = Font(bold=True, size=16)
            ws['A1'].alignment = Alignment(horizontal='center')
            
            ws.append([company_name])
            ws.merge_cells('A2:M2')
            ws['A2'].font = Font(bold=True, size=14)
            ws['A2'].alignment = Alignment(horizontal='center')
            
            ws.append([''])
            ws.append(['Generado por:', user_name])
            ws.append(['Período:', f'{start_date} al {end_date}'])
            ws.append(['Fecha de generación:', timezone.now().strftime('%d/%m/%Y %H:%M')])
            ws.append([''])
            
            # Headers
            headers = ['Fecha', 'Ticket/Factura', 'Cliente', 'Productos', 'Efectivo', 'Mercado Pago', 'Transferencias', 'Tarjeta', 'Cheque', 'Total', 'Forma de Pago', 'Empresa']
            ws.append(headers)
            
            # Style headers
            header_font = Font(bold=True, color='FFFFFF')
            header_alignment = Alignment(horizontal='center')
            header_fill = PatternFill(start_color='366092', end_color='366092', fill_type='solid')
            thin_border = Border(left=Side(style='thin'), right=Side(style='thin'), 
                                 top=Side(style='thin'), bottom=Side(style='thin'))
            
            # Style header information rows
            for row_num in range(4, 8):
                for col_num in range(1, 3):
                    cell = ws.cell(row=row_num, column=col_num)
                    cell.font = Font(bold=True)
            
            # Style column headers
            for col_num, header in enumerate(headers, 1):
                cell = ws.cell(row=9, column=col_num)
                cell.font = header_font
                cell.alignment = header_alignment
                cell.fill = header_fill
                cell.border = thin_border
            
            # Data
            cash_total = 0
            mp_total = 0
            transfer_total = 0
            card_total = 0
            check_total = 0
            other_total = 0
            cobros_total = 0

            # Ventas 'debt' = fiados: van al reporte de control de CC
            sales = sales.exclude(payment_method='debt')

            # Ventas que son cobros de cuentas corrientes: se marcan 'Cobro CC'
            cobro_ids = set(EmployeeAccountSale.objects.filter(
                is_paid=True, related_sale_id__isnull=False,
                related_sale_id__in=sales.values('id')
            ).values_list('related_sale_id', flat=True))

            row_num = 10
            for sale in sales:
                # Get invoice/ticket number
                if sale.is_invoiced:
                    ticket_number = sale.invoice_number
                else:
                    # Usar siempre el ID local para mantener consistencia
                    if hasattr(sale, 'local_sale_id') and sale.local_sale_id:
                        ticket_number = f"TK-{sale.local_sale_id:06d}"
                    else:
                        ticket_number = f"TK-{sale.id:06d}"
                
                sale_subtotal = float(sale.subtotal)  # Usar PVP puro sin IVA
                products_str = _products_summary(DetSale.objects.filter(sale=sale).select_related('prod'))
                
                # Distribute amount by payment method
                cash_amount = 0
                mp_amount = 0
                transfer_amount = 0
                card_amount = 0
                check_amount = 0
                other_amount = 0
                cc_payment = 0

                # Ventas 'debt' = fiados: van al reporte de control de CC
                if sale.payment_method == 'debt':
                    continue
                if sale.payment_method == 'cash':
                    cash_amount = sale_subtotal
                    cash_total += cash_amount
                elif sale.payment_method == 'mp':
                    mp_amount = sale_subtotal
                    mp_total += mp_amount
                elif sale.payment_method == 'transfer':
                    transfer_amount = sale_subtotal
                    transfer_total += transfer_amount
                elif sale.payment_method == 'card':
                    card_amount = sale_subtotal
                    card_total += card_amount
                elif sale.payment_method == 'check':
                    check_amount = sale_subtotal
                    check_total += check_amount
                elif sale.payment_method == 'combined' or (sale.payment_method and '+' in sale.payment_method):
                    # Combined payments - distribuir proporcionalmente
                    payment_details = getattr(sale, 'payment_details', [])
                    if isinstance(payment_details, dict):
                        payment_details = payment_details.get('payments', [])
                    sale_total = float(sale.total)
                    if payment_details and isinstance(payment_details, list) and sale_total > 0:
                        # amount_final incluye el recargo del plan de tarjeta
                        eff_total = sum(
                            float(p.get('amount_final') or p.get('amount', 0))
                            for p in payment_details if isinstance(p, dict)
                        ) or sale_total
                        for payment in payment_details:
                            if isinstance(payment, dict):
                                method = payment.get('method', '')
                                amount = float(payment.get('amount_final') or payment.get('amount', 0))
                                # Proporción de este método sobre lo efectivamente cobrado
                                proportion = amount / eff_total
                                # Aplicar proporción al subtotal de la venta
                                detail_amount = sale_subtotal * proportion
                                
                                if method == 'cash':
                                    cash_amount += detail_amount
                                    cash_total += detail_amount
                                elif method == 'mp':
                                    mp_amount += detail_amount
                                    mp_total += detail_amount
                                elif method == 'transfer':
                                    transfer_amount += detail_amount
                                    transfer_total += detail_amount
                                elif method == 'card':
                                    card_amount += detail_amount
                                    card_total += detail_amount
                                elif method == 'check':
                                    check_amount += detail_amount
                                    check_total += detail_amount
                                else:
                                    # Método no reconocido
                                    other_amount += detail_amount
                                    other_total += detail_amount
                    else:
                        # If no details or invalid format
                        other_amount = sale_subtotal
                        other_total += other_amount
                else:
                    # Unrecognized method
                    other_amount = sale_subtotal
                    other_total += other_amount

                # Cobros de CC: la plata entró y queda en su columna de método
                # real (el total coincide con la suma de columnas); el monto
                # solo se acumula para la aclaración del resumen
                if sale.id in cobro_ids:
                    cc_payment = sale_subtotal
                    cobros_total += cc_payment

                ws.append([
                    timezone.localtime(sale.date_joined).strftime('%d/%m/%Y %H:%M'),
                    ticket_number,
                    sale.cli.names if sale.cli else 'Anónimo',
                    products_str,
                    cash_amount,
                    mp_amount,
                    transfer_amount,
                    card_amount,
                    check_amount,
                    sale_subtotal,
                    'Cobro CC' if sale.id in cobro_ids else sale.get_payment_method_display(),
                    sale.company.name if sale.company else 'N/A'
                ])

                # Style data rows
                for col_num in range(1, 13):
                    cell = ws.cell(row=row_num, column=col_num)
                    cell.border = thin_border
                    if col_num in [5, 6, 7, 8, 9, 10]:  # columnas de montos
                        cell.alignment = Alignment(horizontal='right')
                    elif col_num == 4:  # Productos: un producto por línea
                        cell.alignment = Alignment(wrap_text=True, vertical='top')

                row_num += 1

            # Summary section
            row_num += 2
            ws.append(['RESUMEN'])
            ws.merge_cells(f'A{row_num}:M{row_num}')
            ws.cell(row=row_num, column=1).font = Font(bold=True, size=12)
            ws.cell(row=row_num, column=1).alignment = Alignment(horizontal='center')
            ws.cell(row=row_num, column=1).fill = PatternFill(start_color='E2EFDA', end_color='E2EFDA', fill_type='solid')
            
            row_num += 1
            ws.append(['Efectivo', cash_total])
            ws.cell(row=row_num, column=1).font = Font(bold=True)
            ws.cell(row=row_num, column=2).font = Font(bold=True)
            ws.cell(row=row_num, column=2).alignment = Alignment(horizontal='right')
            
            row_num += 1
            ws.append(['Mercado Pago', mp_total])
            ws.cell(row=row_num, column=1).font = Font(bold=True)
            ws.cell(row=row_num, column=2).font = Font(bold=True)
            ws.cell(row=row_num, column=2).alignment = Alignment(horizontal='right')
            
            row_num += 1
            ws.append(['Transferencias', transfer_total])
            ws.cell(row=row_num, column=1).font = Font(bold=True)
            ws.cell(row=row_num, column=2).font = Font(bold=True)
            ws.cell(row=row_num, column=2).alignment = Alignment(horizontal='right')
            
            row_num += 1
            ws.append(['Tarjeta', card_total])
            ws.cell(row=row_num, column=1).font = Font(bold=True)
            ws.cell(row=row_num, column=2).font = Font(bold=True)
            ws.cell(row=row_num, column=2).alignment = Alignment(horizontal='right')
            
            row_num += 1
            ws.append(['Cheque', check_total])
            ws.cell(row=row_num, column=1).font = Font(bold=True)
            ws.cell(row=row_num, column=2).font = Font(bold=True)
            ws.cell(row=row_num, column=2).alignment = Alignment(horizontal='right')
            
            row_num += 1
            grand_total = cash_total + mp_total + transfer_total + card_total + check_total + other_total
            ws.append(['Ventas del período', grand_total])
            ws.cell(row=row_num, column=1).font = Font(bold=True)
            ws.cell(row=row_num, column=2).font = Font(bold=True)
            ws.cell(row=row_num, column=2).alignment = Alignment(horizontal='right')

            if cobros_total:
                row_num += 1
                ws.append(['Cobros de cuentas corrientes cobradas en el período (incluidos en los métodos)', cobros_total])
                ws.cell(row=row_num, column=1).font = Font(bold=True)
                ws.cell(row=row_num, column=2).font = Font(bold=True)
                ws.cell(row=row_num, column=2).alignment = Alignment(horizontal='right')

            row_num += 1
            ws.append(['Cantidad de Ventas', sales.count()])
            ws.cell(row=row_num, column=1).font = Font(bold=True)

            row_num += 1
            ws.append(['Promedio por Venta', grand_total / sales.count() if sales.count() else 0])
            ws.cell(row=row_num, column=1).font = Font(bold=True)
            ws.cell(row=row_num, column=2).font = Font(bold=True)
            ws.cell(row=row_num, column=2).alignment = Alignment(horizontal='right')
            
            # Payment method breakdown
            row_num += 2
            ws.append(['DESGLOSE POR MÉTODO DE PAGO'])
            ws.merge_cells(f'A{row_num}:M{row_num}')
            ws.cell(row=row_num, column=1).font = Font(bold=True, size=12)
            ws.cell(row=row_num, column=1).alignment = Alignment(horizontal='center')
            ws.cell(row=row_num, column=1).fill = PatternFill(start_color='E2EFDA', end_color='E2EFDA', fill_type='solid')
            
            payment_choices = {
                'cash': 'Efectivo',
                'card': 'Tarjeta',
                'transfer': 'Transferencia',
                'mp': 'Mercado Pago',
                'check': 'Cheque',
                'combined': 'Combinada'
            }
            
            row_num += 1
            for method_key, method_name in payment_choices.items():
                method_sales = sales.filter(payment_method=method_key)
                if method_sales.exists():
                    method_total = method_sales.aggregate(total=Sum('total'))['total'] or 0
                    method_count = method_sales.count()
                    ws.append([method_name, method_total, f"({method_count} ventas)"])
                    ws.cell(row=row_num, column=1).font = Font(bold=True)
                    ws.cell(row=row_num, column=2).font = Font(bold=True)
                    ws.cell(row=row_num, column=2).alignment = Alignment(horizontal='right')
                    row_num += 1
            
            # Adjust column widths
            column_widths = [20, 15, 20, 35, 12, 15, 15, 12, 12, 12, 12, 15, 20]
            for col_num, width in enumerate(column_widths, 1):
                ws.column_dimensions[openpyxl.utils.get_column_letter(col_num)].width = width
            
            # Save to BytesIO
            excel_file = BytesIO()
            wb.save(excel_file)
            excel_file.seek(0)
            response.write(excel_file.read())
            
            return response
            
    except Exception as e:
        from django.http import HttpResponse
        return HttpResponse(f"Error en exportación: {str(e)}", content_type='text/plain')


def generate_pdf_report(sales, start_date, end_date, company_id, user, report_type='daily'):
    """Generate PDF report matching the exact format from the image"""
    if not REPORTLAB_AVAILABLE:
        from django.http import HttpResponse
        return HttpResponse("Error: ReportLab no está instalado. Instale con: pip install reportlab", content_type='text/plain')
    
    from django.http import HttpResponse
    from reportlab.lib.pagesizes import letter, A4, landscape
    from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import inch
    from reportlab.lib import colors
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from io import BytesIO
    from django.db.models import Sum
    from core.erp.models import Company
    
    # Obtener nombre de la empresa
    company_name = "Empresa"
    try:
        if company_id:
            company = Company.objects.get(id=company_id)
            company_name = company.name
        else:
            # Si no hay company_id, intentar obtener de la sesión o usar la primera empresa
            company = Company.objects.filter(is_active=True).first()
            if company:
                company_name = company.name
    except:
        pass
    
    # Register fonts (if available)
    try:
        pdfmetrics.registerFont(TTFont('Arial', '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'))
        font_name = 'Arial'
    except:
        font_name = 'Helvetica'
    
    response = HttpResponse(content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="planilla_ventas_{start_date}_al_{end_date}.pdf"'
    
    buffer = BytesIO()
    # A4 vertical (retrato): 8 columnas sin Deber/Fiado ni Cobros CC
    doc = SimpleDocTemplate(buffer, pagesize=A4, rightMargin=40, leftMargin=40, topMargin=40, bottomMargin=40)

    styles = getSampleStyleSheet()
    
    # Custom styles for the exact format - reducido para ahorrar espacio
    header_style = ParagraphStyle(
        'HeaderStyle',
        parent=styles['Heading1'],
        fontSize=12,  # Reducido de 16 a 12
        spaceAfter=4,  # Reducido de 12 a 4
        alignment=1,  # Center
        textColor=colors.black,
        bold=True
    )
    
    date_style = ParagraphStyle(
        'DateStyle',
        parent=styles['Heading2'],
        fontSize=10,  # Reducido de 14 a 10
        spaceAfter=8,  # Reducido de 20 a 8
        alignment=1,  # Center
        textColor=colors.black,
        bold=True
    )
    
    normal_style = styles['Normal']
    
    # Build story
    story = []
    
    # Header - Todo en una sola línea para ahorrar espacio
    header_text = f"{company_name} - Planilla de Ventas - Ventas x Métodos de Pago"
    story.append(Paragraph(header_text, header_style))
    story.append(Spacer(1, 4))  # Reducido espacio
    
    # Date and Operator section - más compacto
    date_style_small = ParagraphStyle(
        'DateStyleSmall',
        parent=styles['Normal'],
        fontSize=9,  # Reducido de 10 a 9
        spaceAfter=4,  # Reducido de 6 a 4
        alignment=1,  # Center
        textColor=colors.black
    )
    
    # Fecha y operador en una sola línea - mostrar período según tipo de reporte
    operator_name = getattr(user, 'username', 'Operador')
    
    # Función para formatear fecha a formato latinoamericano
    def format_date_latam(date_str):
        if not date_str:
            return ''
        try:
            from datetime import datetime
            # Intentar diferentes formatos de entrada
            for fmt in ['%Y-%m-%d', '%d/%m/%Y']:
                try:
                    date_obj = datetime.strptime(date_str, fmt)
                    return date_obj.strftime('%d/%m/%Y')
                except ValueError:
                    continue
            # Si no funciona ningún formato, devolver original
            return date_str
        except:
            return date_str
    
    # Determinar el texto del período según el tipo de reporte
    if report_type == 'daily':
        period_text = f"Fecha: {format_date_latam(start_date)}"
    elif report_type == 'weekly':
        period_text = f"Período: {format_date_latam(start_date)} al {format_date_latam(end_date)}"
    elif report_type == 'monthly':
        period_text = f"Período: {format_date_latam(start_date)} al {format_date_latam(end_date)}"
    else:
        period_text = f"Período: {format_date_latam(start_date)} al {format_date_latam(end_date)}"
    
    story.append(Paragraph(f"{period_text} | Operador: {operator_name}", date_style_small))
    story.append(Spacer(1, 8))  # Reducido de 12 a 8
    
    # Función para formatear con comas
    def format_currency(amount):
        if amount == 0:
            return ''
        return fmt_money_ar(amount)

    # Estilo para celdas de montos: alineadas a la derecha y compactas
    # para que valores grandes no se superpongan entre columnas
    money_style = ParagraphStyle(
        'MoneyCell',
        parent=normal_style,
        fontSize=7.5,
        leading=9,
        alignment=2,  # Right
    )
    money_style_bold = ParagraphStyle(
        'MoneyCellBold',
        parent=money_style,
        fontSize=8,
        fontName=font_name,
    )
    def money_cell(amount, bold=False):
        return Paragraph(format_currency(amount), money_style_bold if bold else money_style)

    # Función para formatear pagos combinados con descripción
    def format_combined_payment(amount, payment_method):
        if amount == 0:
            return ''
        # Para pagos combinados, solo mostrar el monto sin descripción
        return f"${amount:,.2f}"
    
    # Sales table with payment method columns grouped by sale - títulos abreviados
    headers = ['Fecha/Hora', 'Productos', 'Efectivo', 'MP', 'Transf.', 'Tarjeta', 'Cheque', 'Total']

    # Table data with payment distribution grouped by product
    table_data = [headers]

    # Initialize totals
    cash_total = 0
    mp_total = 0
    transfer_total = 0
    card_total = 0
    check_total = 0
    other_total = 0
    cobros_total = 0

    # Ventas 'debt' = fiados: van al reporte de control de CC
    sales = sales.exclude(payment_method='debt')
    
    # Mapear ventas originadas en cuentas corrientes
    cc_map = {}
    cc_paid_ids = set()
    cc_details_map = {}
    for acc in EmployeeAccountSale.objects.filter(
        related_sale_id__in=sales.values('id')
    ).select_related('client', 'employee').prefetch_related('detemployeeaccount_set__prod'):
        titular = ''
        if acc.client_id and acc.client:
            titular = acc.client.names
        elif acc.employee_id and acc.employee:
            titular = acc.employee.get_full_name() or acc.employee.username
        cc_map[acc.related_sale_id] = titular
        if acc.is_paid:
            cc_paid_ids.add(acc.related_sale_id)
        cc_details_map[acc.related_sale_id] = '<br/>'.join(
            f"{d.prod.name} x{float(d.cant or 0):g}"
            for d in acc.detemployeeaccount_set.all()
        )

    # Agrupar datos por venta (misma lógica que en el backend HTML)
    sales_list = []
    for sale in sales:
        # Obtener todos los productos de esta venta
        det_sales = DetSale.objects.filter(sale=sale).select_related('prod')
        products_str = _products_summary(det_sales)
        # Si la venta no tiene detalles, usar los de la cuenta corriente origen
        if not products_str:
            products_str = cc_details_map.get(sale.id, '') or '<i>(sin detalle disponible)</i>'
        # Marcar titular de la cuenta corriente en los productos
        if cc_map.get(sale.id):
            products_str = f"{products_str}<br/><b>CC {cc_map[sale.id]}</b>"

        # Distribuir el total según método de pago
        sale_total = float(sale.total)
        payment_method = sale.payment_method
        payment_details = getattr(sale, 'payment_details', [])
        
        cash_amount = 0.0
        mp_amount = 0.0
        transfer_amount = 0.0
        card_amount = 0.0
        check_amount = 0.0
        other_amount = 0.0
        
        if payment_method == 'cash':
            cash_amount = sale_total
        elif payment_method == 'mp':
            mp_amount = sale_total
        elif payment_method == 'transfer':
            transfer_amount = sale_total
        elif payment_method == 'card':
            card_amount = sale_total
        elif payment_method == 'check':
            check_amount = sale_total
        elif payment_method == 'combined' or (payment_method and '+' in payment_method):
            # Pagos combinados - usar los detalles de pago
            if isinstance(payment_details, dict):
                payments_list = payment_details.get('payments', [])
            else:
                payments_list = payment_details if isinstance(payment_details, list) else []
            if payments_list:
                for payment in payments_list:
                    if isinstance(payment, dict):
                        method = payment.get('method', '')
                        amount = float(payment.get('amount_final') or payment.get('amount', 0))
                        
                        if method == 'cash':
                            cash_amount += amount
                        elif method == 'mp':
                            mp_amount += amount
                        elif method == 'transfer':
                            transfer_amount += amount
                        elif method == 'card':
                            card_amount += amount
                        elif method == 'check':
                            check_amount += amount
                        else:
                            other_amount += amount
            else:
                other_amount = sale_total
        else:
            other_amount = sale_total

        # Cobros de CC: la plata queda en su columna de método real
        # (el Total coincide con la suma de columnas); solo se acumula
        # para la aclaración del cierre
        is_cobro = sale.id in cc_paid_ids

        # Formatear fecha y hora con zona horaria local - hora en salto de línea
        date_joined = timezone.localtime(sale.date_joined)
        formatted_date = f"{date_joined.strftime('%d/%m/%y')}<br/>{date_joined.strftime('%H:%M')}"

        sales_list.append({
            'date': formatted_date,
            'sort_key': date_joined.strftime('%Y-%m-%d %H:%M'),
            'products': products_str,
            'cash': cash_amount,
            'mp': mp_amount,
            'transfer': transfer_amount,
            'card': card_amount,
            'check': check_amount,
            'other': other_amount,
            'cc_payment': sale_total if is_cobro else 0.0,
            'total': sale_total,
            'is_cobro': is_cobro
        })

    # Ordenar por fecha descendente (por fecha real, no por string dd/mm)
    sales_list.sort(key=lambda x: x['sort_key'], reverse=True)

    date_small = ParagraphStyle('DateCell', parent=normal_style, fontSize=8, leading=9.5)
    products_small = ParagraphStyle('ProductsCell', parent=normal_style, fontSize=7, leading=8.5)

    # Agregar filas de ventas a la tabla
    for sale in sales_list:
        cash_total += sale['cash']
        mp_total += sale['mp']
        transfer_total += sale['transfer']
        card_total += sale['card']
        check_total += sale['check']
        other_total += sale['other']
        cobros_total += sale['cc_payment']

        # Usar Paragraph para los productos y fecha con word wrapping
        products_paragraph = Paragraph(sale['products'].replace('\n', '<br/>'), products_small)
        date_paragraph = Paragraph(sale['date'], date_small)

        table_data.append([
            date_paragraph,
            products_paragraph,
            money_cell(sale['cash']),
            money_cell(sale['mp']),
            money_cell(sale['transfer']),
            money_cell(sale['card']),
            money_cell(sale['check']),
            money_cell(sale['total'])
        ])

    ventas_dia_total = cash_total + mp_total + transfer_total + card_total + check_total + other_total

    # Add summary row (gray background)
    table_data.append([
        Paragraph('Resumen', money_style_bold),
        '',
        money_cell(cash_total, bold=True),
        money_cell(mp_total, bold=True),
        money_cell(transfer_total, bold=True),
        money_cell(card_total, bold=True),
        money_cell(check_total, bold=True),
        money_cell(ventas_dia_total, bold=True)
    ])

    # Create table with optimized column widths for A4 retrato (8 columnas)
    sales_table = Table(table_data, colWidths=[0.72*inch, 1.63*inch, 0.78*inch, 0.78*inch, 0.78*inch, 0.78*inch, 0.78*inch, 0.9*inch])
    sales_table.setStyle(TableStyle([
        # Header styling
        ('BACKGROUND', (0, 0), (-1, 0), colors.lightgrey),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.black),
        ('ALIGN', (0, 0), (-1, 0), 'CENTER'),
        ('FONTNAME', (0, 0), (-1, 0), font_name),
        ('FONTSIZE', (0, 0), (-1, 0), 9),  # Reducido de 10 a 9
        ('BOLD', (0, 0), (-1, 0), True),
        ('BOTTOMPADDING', (0, 0), (-1, 0), 4),  # Reducido de 6 a 4
        ('TOPPADDING', (0, 0), (-1, 0), 4),  # Reducido de 6 a 4
        
        # Data rows styling
        ('BACKGROUND', (0, 1), (-1, -2), colors.white),
        ('TEXTCOLOR', (0, 1), (-1, -2), colors.black),
        ('ALIGN', (1, 1), (-1, -2), 'CENTER'),  # Solo columnas de montos centradas
        ('ALIGN', (0, 1), (0, -2), 'LEFT'),       # Primera columna (productos) alineada a la izquierda
        ('FONTNAME', (0, 1), (-1, -2), font_name),
        ('FONTSIZE', (0, 1), (-1, -2), 8),  # Reducido de 9 a 8
        ('BOTTOMPADDING', (0, 1), (-1, -2), 3),  # Reducido de 4 a 3
        ('TOPPADDING', (0, 1), (-1, -2), 3),  # Reducido de 4 a 3
        # Padding mínimo en columnas de montos (2-7) para que entren valores grandes
        ('LEFTPADDING', (2, 1), (-1, -1), 2),
        ('RIGHTPADDING', (2, 1), (-1, -1), 2),
        ('GRID', (0, 0), (-1, -1), 1, colors.black),
        ('VALIGN', (0, 1), (-1, -2), 'TOP'),     # Alinear texto hacia arriba para múltiples líneas

        # Summary row styling (gray background) - última fila
        ('BACKGROUND', (0, -1), (-1, -1), colors.lightgrey),
        ('TEXTCOLOR', (0, -1), (-1, -1), colors.black),
        ('ALIGN', (0, -1), (-1, -1), 'CENTER'),
        ('FONTNAME', (0, -1), (-1, -1), font_name),
        ('FONTSIZE', (0, -1), (-1, -1), 9),  # Reducido de 10 a 9
        ('BOLD', (0, -1), (-1, -1), True),
        ('BOTTOMPADDING', (0, -1), (-1, -1), 4),  # Reducido de 6 a 4
        ('TOPPADDING', (0, -1), (-1, -1), 4),  # Reducido de 6 a 4
    ]))
    
    story.append(sales_table)
    story.append(Spacer(1, 8))

    # Cierre: ventas del día vs plata que entró vs mercadería que salió
    cierre_style = ParagraphStyle(
        'CierreStyle',
        parent=normal_style,
        fontSize=8,
        leading=11,
        alignment=1,
        textColor=colors.black
    )
    if cobros_total:
        story.append(Paragraph(
            f"<i>Cobros de cuentas corrientes cobradas en el período: {fmt_money_ar(cobros_total)} "
            f"(ya incluidos en las columnas de método de pago)</i>",
            cierre_style
        ))
    story.append(Spacer(1, 12))

    # Observations section
    obs_style = ParagraphStyle(
        'ObsStyle',
        parent=normal_style,
        fontSize=10,
        spaceAfter=10,
        leftIndent=20
    )
    
    story.append(Paragraph("Observaciones:", obs_style))
    story.append(Spacer(1, 20))
    
    # Conformity section
    conformity_style = ParagraphStyle(
        'ConformityStyle',
        parent=normal_style,
        fontSize=10,
        spaceAfter=10,
        leftIndent=20
    )
    
    story.append(Paragraph("Conformidad:", conformity_style))
    
    # Add signature line
    story.append(Spacer(1, 30))
    story.append(Paragraph("_________________________", conformity_style))
    story.append(Paragraph("Firma", conformity_style))
    
    # Add generation date
    story.append(Spacer(1, 20))
    generation_date_style = ParagraphStyle(
        'GenerationDateStyle',
        parent=normal_style,
        fontSize=9,
        spaceAfter=5,
        alignment=2,  # Right align
        textColor=colors.grey
    )
    story.append(Paragraph(f"Fecha de generación: {timezone.now().strftime('%d/%m/%Y %H:%M')}", generation_date_style))
    
    # Build PDF
    doc.build(story)
    buffer.seek(0)
    response.write(buffer.getvalue())
    buffer.close()
    
    return response


def generate_products_pdf_report(sales, start_date, end_date, company_id, user, report_type='daily', category_id=None, only_sold=False):
    """Generate PDF report for product ranking"""
    if not REPORTLAB_AVAILABLE:
        from django.http import HttpResponse
        return HttpResponse("Error: ReportLab no está instalado. Instale con: pip install reportlab", content_type='text/plain')
    
    from django.http import HttpResponse
    from reportlab.lib.pagesizes import letter, A4, landscape
    from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import inch
    from reportlab.lib import colors
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from io import BytesIO
    from django.db.models import Sum, Avg
    from core.erp.models import Company, Product
    
    # Obtener nombre de la empresa
    company_name = "Empresa"
    try:
        if company_id:
            company = Company.objects.get(id=company_id)
            company_name = company.name
        else:
            company = Company.objects.filter(is_active=True).first()
            if company:
                company_name = company.name
    except:
        pass
    
    # Register fonts (if available)
    try:
        pdfmetrics.registerFont(TTFont('Arial', '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'))
        font_name = 'Arial'
    except:
        font_name = 'Helvetica'
    
    # Obtener datos de productos agrupados (mostrador + cuenta corriente)
    product_sales_data, grand_total = get_product_ranking_data(
        sales, start_date, end_date, company_id=company_id, category_id=category_id,
        only_sold=only_sold
    )
    
    response = HttpResponse(content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="ranking_productos_{start_date}_al_{end_date}.pdf"'
    
    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=landscape(A4), rightMargin=40, leftMargin=40, topMargin=40, bottomMargin=40)
    
    styles = getSampleStyleSheet()
    
    # Custom styles - reducido para ahorrar espacio
    header_style = ParagraphStyle(
        'HeaderStyle',
        parent=styles['Heading1'],
        fontSize=12,  # Reducido de 16 a 12
        spaceAfter=4,  # Reducido de 12 a 4
        alignment=1,  # Center
        textColor=colors.black,
        bold=True
    )
    
    date_style = ParagraphStyle(
        'DateStyle',
        parent=styles['Heading2'],
        fontSize=10,  # Reducido de 14 a 10
        spaceAfter=8,  # Reducido de 20 a 8
        alignment=1,  # Center
        textColor=colors.black,
        bold=True
    )
    
    normal_style = styles['Normal']
    
    # Build story
    story = []
    
    # Header - Todo en una sola línea para ahorrar espacio
    header_text = f"{company_name} - Ranking de Productos - Por Productos Vendidos"
    if only_sold:
        header_text += " (solo con ventas)"
    story.append(Paragraph(header_text, header_style))
    story.append(Spacer(1, 4))  # Reducido espacio
    
    # Date and Operator section - más compacto
    date_style_small = ParagraphStyle(
        'DateStyleSmall',
        parent=styles['Normal'],
        fontSize=9,  # Reducido de 10 a 9
        spaceAfter=4,  # Reducido de 6 a 4
        alignment=1,  # Center
        textColor=colors.black
    )
    
    operator_name = getattr(user, 'username', 'Operador')
    
    def format_date_latam(date_str):
        if not date_str:
            return ''
        try:
            from datetime import datetime
            # Intentar diferentes formatos de entrada
            for fmt in ['%Y-%m-%d', '%d/%m/%Y']:
                try:
                    date_obj = datetime.strptime(date_str, fmt)
                    return date_obj.strftime('%d/%m/%Y')
                except ValueError:
                    continue
            # Si no funciona ningún formato, devolver original
            return date_str
        except:
            return date_str
    
    if report_type == 'daily':
        period_text = f"Fecha: {format_date_latam(start_date)}"
    elif report_type == 'weekly':
        period_text = f"Período: {format_date_latam(start_date)} al {format_date_latam(end_date)}"
    elif report_type == 'monthly':
        period_text = f"Período: {format_date_latam(start_date)} al {format_date_latam(end_date)}"
    else:
        period_text = f"Período: {format_date_latam(start_date)} al {format_date_latam(end_date)}"
    
    story.append(Paragraph(f"{period_text} | Operador: {operator_name}", date_style_small))
    story.append(Spacer(1, 8))
    
    # Función para formatear con comas
    def format_currency(amount):
        if amount == 0:
            return ''
        return fmt_money_ar(amount)

    # Estilo para celdas de montos: alineadas a la derecha y compactas
    money_style = ParagraphStyle(
        'MoneyCell',
        parent=normal_style,
        fontSize=8,
        leading=9.5,
        alignment=2,  # Right
    )
    money_style_bold = ParagraphStyle(
        'MoneyCellBold',
        parent=money_style,
        fontName=font_name,
    )
    def money_cell(amount, bold=False):
        return Paragraph(format_currency(amount), money_style_bold if bold else money_style)

    def format_number(amount):
        if amount == 0:
            return ''
        return f"{amount:,.2f}"
    
    def wrap_text(text, max_length=48):
        """Divide el texto en líneas si es más largo que max_length caracteres"""
        if not text or len(text) <= max_length:
            return text
        
        words = text.split()
        lines = []
        current_line = ""
        
        for word in words:
            if len(current_line + " " + word) <= max_length:
                if current_line:
                    current_line += " " + word
                else:
                    current_line = word
            else:
                if current_line:
                    lines.append(current_line)
                current_line = word
        
        if current_line:
            lines.append(current_line)
        
        return "\n".join(lines)
    
    # Headers para ranking de productos
    headers = ['#', 'Producto', 'Cantidad', 'Ingresado', 'Stock cierre', 'PVP', 'Stock Valorizado', 'Total Ventas']

    # Table data
    table_data = [headers]

    total_quantity = 0

    for product in product_sales_data:
        total_quantity += product['quantity']
        if product.get('stock_in', 0) > 0:
            # Detalle en lineas cortas para que entre en la columna del PDF
            in_cell = '+%d\n%s' % (
                product['stock_in'],
                product['stock_in_detail'].replace(' · ', '\n'))
        else:
            in_cell = '-'

        qty_cell = str(product['quantity'])
        if product.get('cancelled_noreturn', 0) > 0:
            qty_cell += '\n(-%d anul.\ns/dev)' % product['cancelled_noreturn']
        if product.get('dev_ant_detail'):
            qty_cell += '\n(%s)' % product['dev_ant_detail'].replace(' dev. anulación ant.', ' dev.\nanul. ant.')
        if product.get('other_moves_detail'):
            qty_cell += '\n(%s)' % product['other_moves_detail'].replace(' otros mov.', ' otros\nmov.')

        table_data.append([
            f"#{product['rank']}",
            wrap_text(product['product']),  # Aplicar wrapping de texto
            qty_cell,
            in_cell,
            '%d\ninicio %d' % (product['stock'], product['stock_start']),
            money_cell(product['price']),
            money_cell(product['stock_value']),
            money_cell(product['total'])
        ])

    # Add summary row
    total_stock_value = sum(p['stock_value'] for p in product_sales_data)
    table_data.append([
        '',
        'Total General',
        str(total_quantity),  # Entero sin formato
        '',
        '',
        '',
        money_cell(total_stock_value, bold=True),
        money_cell(grand_total, bold=True)  # Usar grand_total calculado anteriormente
    ])

    # Create table with optimized column widths para A4 landscape
    sales_table = Table(table_data, colWidths=[0.5*inch, 2.7*inch, 0.85*inch, 1.55*inch, 0.9*inch, 1.3*inch, 1.25*inch, 1.45*inch])
    sales_table.setStyle(TableStyle([
        # Header styling
        ('BACKGROUND', (0, 0), (-1, 0), colors.lightgrey),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.black),
        ('ALIGN', (0, 0), (-1, 0), 'CENTER'),
        ('FONTNAME', (0, 0), (-1, 0), font_name),
        ('FONTSIZE', (0, 0), (-1, 0), 10),
        ('BOLD', (0, 0), (-1, 0), True),
        ('BOTTOMPADDING', (0, 0), (-1, 0), 6),
        ('TOPPADDING', (0, 0), (-1, 0), 6),
        # Alineación para columna de productos (índice 1) - izquierda con wrapping
        ('ALIGN', (1, 1), (1, -1), 'LEFT'),
        ('VALIGN', (1, 1), (1, -1), 'TOP'),
        
        # Data rows styling
        ('BACKGROUND', (0, 1), (-1, -2), colors.white),
        ('TEXTCOLOR', (0, 1), (-1, -2), colors.black),
        ('ALIGN', (0, 1), (-1, -2), 'CENTER'),
        ('FONTNAME', (0, 1), (-1, -2), font_name),
        ('FONTSIZE', (0, 1), (-1, -2), 9),
        ('BOTTOMPADDING', (0, 1), (-1, -2), 4),
        ('TOPPADDING', (0, 1), (-1, -2), 4),
        ('GRID', (0, 0), (-1, -1), 1, colors.black),
        
        # Summary row styling
        ('BACKGROUND', (0, -1), (-1, -1), colors.lightgrey),
        ('TEXTCOLOR', (0, -1), (-1, -1), colors.black),
        ('ALIGN', (0, -1), (-1, -1), 'CENTER'),
        ('FONTNAME', (0, -1), (-1, -1), font_name),
        ('FONTSIZE', (0, -1), (-1, -1), 10),
        ('BOLD', (0, -1), (-1, -1), True),
        ('BOTTOMPADDING', (0, -1), (-1, -1), 6),
        ('TOPPADDING', (0, -1), (-1, -1), 6)
    ]))
    
    story.append(sales_table)
    story.append(Spacer(1, 15))
    
    # Observations section
    obs_style = ParagraphStyle(
        'ObsStyle',
        parent=normal_style,
        fontSize=10,
        spaceAfter=10,
        leftIndent=20
    )
    
    story.append(Paragraph("Observaciones:", obs_style))
    story.append(Spacer(1, 20))
    
    # Conformity section
    conformity_style = ParagraphStyle(
        'ConformityStyle',
        parent=normal_style,
        fontSize=10,
        spaceAfter=10,
        leftIndent=20
    )
    
    story.append(Paragraph("Conformidad:", conformity_style))
    
    # Add signature line
    story.append(Spacer(1, 30))
    story.append(Paragraph("_________________________", conformity_style))
    story.append(Paragraph("Firma", conformity_style))
    
    # Add generation date
    story.append(Spacer(1, 20))
    generation_date_style = ParagraphStyle(
        'GenerationDateStyle',
        parent=normal_style,
        fontSize=9,
        spaceAfter=5,
        alignment=2,  # Right align
        textColor=colors.grey
    )
    story.append(Paragraph(f"Fecha de generación: {timezone.now().strftime('%d/%m/%Y %H:%M')}", generation_date_style))
    
    # Build PDF
    doc.build(story)
    buffer.seek(0)
    response.write(buffer.getvalue())
    buffer.close()
    
    return response


def generate_cc_pdf_report(start_date, end_date, company_id, user):
    """PDF de control de cuentas corrientes: debe/fiados y cobradas del período.
    A4 vertical, una fila por cuenta con productos, saldo, estado y método de cobro."""
    from django.http import HttpResponse
    from reportlab.lib.pagesizes import A4
    from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import inch
    from reportlab.lib import colors
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from io import BytesIO
    from core.erp.models import Company

    if not REPORTLAB_AVAILABLE:
        return HttpResponse("Error: ReportLab no está instalado. Instale con: pip install reportlab", content_type='text/plain')

    company_name = "Todas las Empresas"
    try:
        if company_id:
            company_name = Company.objects.get(id=company_id).name
    except Company.DoesNotExist:
        pass

    try:
        pdfmetrics.registerFont(TTFont('Arial', 'Arial.ttf'))
        font_name = 'Arial'
    except Exception:
        font_name = 'Helvetica'

    response = HttpResponse(content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="cc_{start_date}_al_{end_date}.pdf"'

    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, rightMargin=36, leftMargin=36, topMargin=36, bottomMargin=36)

    styles = getSampleStyleSheet()
    normal_style = styles['Normal']

    header_style = ParagraphStyle('CCHeader', parent=styles['Heading1'], fontSize=12, spaceAfter=4, alignment=1, textColor=colors.black)
    sub_style = ParagraphStyle('CCSub', parent=normal_style, fontSize=9, spaceAfter=4, alignment=1, textColor=colors.black)
    cell_style = ParagraphStyle('CCCell', parent=normal_style, fontSize=7, leading=8.5)
    date_small = ParagraphStyle('CCDate', parent=normal_style, fontSize=7.5, leading=9)
    money_style = ParagraphStyle('CCMoney', parent=normal_style, fontSize=7.5, leading=9, alignment=2)
    money_bold = ParagraphStyle('CCMoneyBold', parent=money_style, fontSize=8, fontName=font_name)
    money_bold_small = ParagraphStyle('CCMoneyBoldSmall', parent=money_style, fontSize=6.8, fontName=font_name)

    def money_cell(amount, bold=False):
        return Paragraph(fmt_money_ar(amount) if amount else '', money_bold if bold else money_style)

    operator_name = getattr(user, 'username', 'Operador')
    story = [
        Paragraph(f"{company_name} - Control de Cuentas Corrientes", header_style),
        Spacer(1, 4),
        Paragraph(f"Período: {start_date} al {end_date} | Operador: {operator_name}", sub_style),
        Spacer(1, 8),
    ]

    rows, totals = get_cc_report_data(start_date, end_date, company_id)

    headers = ['Fecha', 'CC / Titular', 'Productos', 'Total', 'Saldo', 'Estado', 'Cobro', 'Días']
    table_data = [headers]

    estado_bg = {'Debe': colors.HexColor('#FFF2CC'), 'Parcial': colors.HexColor('#FFE4B5'), 'Cobrada': colors.HexColor('#E2EFDA')}
    row_bg = []

    for idx, r in enumerate(rows):
        cobro_txt = ''
        if r['cobrado_el']:
            cobro_txt = f"{r['cobrado_el']}"
            if r['metodo']:
                cobro_txt += f"<br/>{r['metodo']}"
            if r['ticket']:
                cobro_txt += f"<br/>{r['ticket']}"
        saldo_txt = fmt_money_ar(r['saldo']) if r['saldo'] else ''
        if r['abonado'] and r['saldo']:
            saldo_txt += f"<br/><font size='6'>abonó {fmt_money_ar(r['abonado'])}</font>"
        table_data.append([
            Paragraph(f"{r['fecha']}", date_small),
            Paragraph(f"<b>CC-{r['id']}</b><br/>{r['titular']}", cell_style),
            Paragraph(r['products'].replace('\n', '<br/>'), cell_style),
            money_cell(r['total']),
            Paragraph(saldo_txt, money_style),
            Paragraph(r['estado'], cell_style),
            Paragraph(cobro_txt, cell_style),
            Paragraph(str(r['dias']), cell_style),
        ])
        row_bg.append((idx + 1, estado_bg.get(r['estado'], colors.white)))

    # Fila de totales (fuente más chica: los montos de 7+ cifras no entran a 8pt)
    table_data.append([
        Paragraph('Totales', money_bold), '',
        Paragraph(f"{totals['count']} cuentas", cell_style),
        Paragraph(fmt_money_ar(totals['total_fiado']), money_bold_small),
        Paragraph(fmt_money_ar(totals['debe_saldo']), money_bold_small),
        '',
        Paragraph(f"{totals['cobradas_count']} cobradas", cell_style),
        '',
    ])

    table = Table(table_data, colWidths=[0.55*inch, 1.15*inch, 1.8*inch, 0.72*inch, 0.72*inch, 0.55*inch, 1.3*inch, 0.35*inch], repeatRows=1)
    style_cmds = [
        ('BACKGROUND', (0, 0), (-1, 0), colors.lightgrey),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.black),
        ('ALIGN', (0, 0), (-1, 0), 'CENTER'),
        ('FONTNAME', (0, 0), (-1, 0), font_name),
        ('FONTSIZE', (0, 0), (-1, 0), 8),
        ('BOLD', (0, 0), (-1, 0), True),
        ('BOTTOMPADDING', (0, 0), (-1, 0), 4),
        ('TOPPADDING', (0, 0), (-1, 0), 4),
        ('GRID', (0, 0), (-1, -1), 1, colors.black),
        ('VALIGN', (0, 1), (-1, -1), 'TOP'),
        ('LEFTPADDING', (0, 0), (-1, -1), 3),
        ('RIGHTPADDING', (0, 0), (-1, -1), 3),
        ('BOTTOMPADDING', (0, 1), (-1, -1), 3),
        ('TOPPADDING', (0, 1), (-1, -1), 3),
        # Totales (última fila)
        ('BACKGROUND', (0, -1), (-1, -1), colors.lightgrey),
        ('BOLD', (0, -1), (-1, -1), True),
    ]
    for row_i, bg in row_bg:
        style_cmds.append(('BACKGROUND', (0, row_i), (-1, row_i), bg))
    table.setStyle(TableStyle(style_cmds))
    story.append(table)
    story.append(Spacer(1, 10))

    # Resumen final
    resumen_style = ParagraphStyle('CCResumen', parent=normal_style, fontSize=9, leading=12, alignment=1)
    story.append(Paragraph(
        f"<b>Fiadas con actividad en el período:</b> {totals['count']} — {fmt_money_ar(totals['total_fiado'])} &nbsp;|&nbsp; "
        f"<b>Quedaron debiendo:</b> {totals['debe_count']} — saldo {fmt_money_ar(totals['debe_saldo'])} &nbsp;|&nbsp; "
        f"<b>Cobradas:</b> {totals['cobradas_count']} — {fmt_money_ar(totals['cobradas_total'])}",
        resumen_style
    ))
    story.append(Spacer(1, 15))

    obs_style = ParagraphStyle('CCObs', parent=normal_style, fontSize=10, spaceAfter=10, leftIndent=20)
    story.append(Paragraph("Observaciones:", obs_style))
    story.append(Spacer(1, 20))
    story.append(Paragraph("Conformidad:", obs_style))
    story.append(Spacer(1, 30))
    story.append(Paragraph("_________________________", obs_style))
    story.append(Paragraph("Firma", obs_style))

    story.append(Spacer(1, 20))
    gen_style = ParagraphStyle('CCGen', parent=normal_style, fontSize=9, spaceAfter=5, alignment=2, textColor=colors.grey)
    story.append(Paragraph(f"Fecha de generación: {timezone.now().strftime('%d/%m/%Y %H:%M')}", gen_style))

    doc.build(story)
    buffer.seek(0)
    response.write(buffer.getvalue())
    buffer.close()
    return response


def generate_weekly_close_pdf_report(sales, start_date, end_date, company_id, user):
    """PDF del cierre semanal (planilla): una fila por dia con columnas por
    metodo de pago + gastos, comision MP, compras itemizadas y resumen.
    A4 vertical, espejo del formato en pantalla."""
    from django.http import HttpResponse
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import inch
    from reportlab.lib import colors
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from io import BytesIO
    from core.erp.models import Company

    if not REPORTLAB_AVAILABLE:
        return HttpResponse("Error: ReportLab no está instalado. Instale con: pip install reportlab", content_type='text/plain')

    company_name = "Todas las Empresas"
    try:
        if company_id:
            company_name = Company.objects.get(id=company_id).name
    except Company.DoesNotExist:
        pass

    try:
        pdfmetrics.registerFont(TTFont('Arial', 'Arial.ttf'))
        font_name = 'Arial'
    except Exception:
        font_name = 'Helvetica'

    response = HttpResponse(content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="cierre_semanal_{start_date}_al_{end_date}.pdf"'

    wc = get_weekly_close_data(sales, start_date, end_date, company_id)

    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=landscape(A4), rightMargin=36, leftMargin=36, topMargin=36, bottomMargin=36)

    styles = getSampleStyleSheet()
    normal_style = styles['Normal']
    header_style = ParagraphStyle('WCHeader', parent=styles['Heading1'], fontSize=12, spaceAfter=4, alignment=1, textColor=colors.black)
    sub_style = ParagraphStyle('WCSub', parent=normal_style, fontSize=9, spaceAfter=4, alignment=1, textColor=colors.black)
    cell_style = ParagraphStyle('WCCell', parent=normal_style, fontSize=9, leading=11)
    money_style = ParagraphStyle('WCMoney', parent=normal_style, fontSize=9, leading=11, alignment=2)
    money_bold = ParagraphStyle('WCMoneyBold', parent=money_style, fontName=font_name)

    def money_cell(amount, bold=False):
        return Paragraph(fmt_money_ar(amount) if amount else '', money_bold if bold else money_style)

    operator_name = getattr(user, 'username', 'Operador')
    story = [
        Paragraph(f"{company_name} - Cierre Semanal", header_style),
        Spacer(1, 4),
        Paragraph(f"Período: {start_date} al {end_date} | Operador: {operator_name}", sub_style),
        Spacer(1, 8),
    ]

    headers = ['Día', 'Efectivo', 'Mercado Pago', 'Transfer.', 'Tarjeta', 'Cheque', 'Otros', 'GASTOS']
    table_data = [headers]
    for d in wc['days']:
        table_data.append([
            Paragraph(f"{d['weekday']}<br/>{d['date']}", cell_style),
            money_cell(d['cash']), money_cell(d['mp']), money_cell(d['transfer']),
            money_cell(d['card']), money_cell(d['check']), money_cell(d['other']),
            money_cell(d['gastos']),
        ])
    comision_idx = len(table_data)
    table_data.append([
        Paragraph(f"Comisión MP + tarjetas {wc['comision_pct']}%", cell_style),
        '', '', '', '', '', '', money_cell(wc['comision_mp']),
    ])
    t = wc['totals']
    table_data.append([
        Paragraph('<b>TOTAL SEMANAL</b>', cell_style),
        money_cell(t['cash'], True), money_cell(t['mp'], True), money_cell(t['transfer'], True),
        money_cell(t['card'], True), money_cell(t['check'], True), money_cell(t['other'], True),
        money_cell(wc['gastos'], True),
    ])

    table = Table(table_data, colWidths=[1.15*inch, 1.15*inch, 1.2*inch, 1.1*inch, 0.95*inch, 0.95*inch, 0.95*inch, 1.15*inch], repeatRows=1)
    table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.lightgrey),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.black),
        ('ALIGN', (0, 0), (-1, 0), 'CENTER'),
        ('FONTNAME', (0, 0), (-1, 0), font_name),
        ('FONTSIZE', (0, 0), (-1, 0), 9),
        ('BOLD', (0, 0), (-1, 0), True),
        ('GRID', (0, 0), (-1, -1), 1, colors.black),
        ('VALIGN', (0, 1), (-1, -1), 'TOP'),
        ('LEFTPADDING', (0, 0), (-1, -1), 3),
        ('RIGHTPADDING', (0, 0), (-1, -1), 3),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
        ('TOPPADDING', (0, 0), (-1, -1), 3),
        ('TEXTCOLOR', (0, comision_idx), (-1, comision_idx), colors.grey),
        ('BACKGROUND', (0, -1), (-1, -1), colors.lightgrey),
        ('BOLD', (0, -1), (-1, -1), True),
    ]))
    story.append(table)
    story.append(Spacer(1, 10))

    resumen_style = ParagraphStyle('WCResumen', parent=normal_style, fontSize=10, leading=14)
    story.append(Paragraph(
        f"<b>VENTA DE LA SEMANA:</b> {fmt_money_ar(wc['venta'])} &nbsp;&nbsp; "
        f"<b>GASTOS:</b> {fmt_money_ar(wc['gastos'])} &nbsp;&nbsp; "
        f"<b>TOTAL:</b> {fmt_money_ar(wc['neto'])}",
        resumen_style
    ))
    story.append(Spacer(1, 8))

    if wc['compras']:
        comp_data = [[Paragraph('<b>COMPRAS DE LA SEMANA (mercadería)</b>', cell_style), '', '']]
        for c in wc['compras']:
            label = c['description']
            if c['supplier']:
                label += f" — {c['supplier']}"
            comp_data.append([
                Paragraph(c['date'], cell_style),
                Paragraph(label, cell_style),
                money_cell(c['amount']),
            ])
        comp_data.append([
            '', Paragraph('<b>Compras de la semana</b>', cell_style),
            money_cell(wc['compras_total'], True),
        ])
        comp_table = Table(comp_data, colWidths=[1.0*inch, 6.5*inch, 1.3*inch])
        comp_table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#EEEEEE')),
            ('SPAN', (0, 0), (-1, 0)),
            ('GRID', (0, 0), (-1, -1), 1, colors.black),
            ('FONTSIZE', (0, 0), (-1, -1), 9),
            ('LEFTPADDING', (0, 0), (-1, -1), 4),
            ('RIGHTPADDING', (0, 0), (-1, -1), 4),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
            ('TOPPADDING', (0, 0), (-1, -1), 3),
            ('BACKGROUND', (0, -1), (-1, -1), colors.lightgrey),
            ('BOLD', (0, -1), (-1, -1), True),
        ]))
        story.append(comp_table)
        story.append(Spacer(1, 8))

    dif_style = ParagraphStyle('WCDif', parent=normal_style, fontSize=11, leading=14, textColor=colors.black,
                               backColor=colors.HexColor('#FFE9A8'), borderPadding=6)
    story.append(Paragraph(
        f"<b>DIFERENCIA (venta - gastos - compras):</b> {fmt_money_ar(wc['diferencia'])}",
        dif_style
    ))

    story.append(Spacer(1, 15))
    obs_style = ParagraphStyle('WCObs', parent=normal_style, fontSize=10, spaceAfter=10, leftIndent=20)
    story.append(Paragraph("Observaciones:", obs_style))
    story.append(Spacer(1, 20))
    story.append(Paragraph("Conformidad:", obs_style))
    story.append(Spacer(1, 30))
    story.append(Paragraph("_________________________", obs_style))
    story.append(Paragraph("Firma", obs_style))

    story.append(Spacer(1, 20))
    gen_style = ParagraphStyle('WCGen', parent=normal_style, fontSize=9, spaceAfter=5, alignment=2, textColor=colors.grey)
    story.append(Paragraph(f"Fecha de generación: {timezone.now().strftime('%d/%m/%Y %H:%M')}", gen_style))

    doc.build(story)
    buffer.seek(0)
    response.write(buffer.getvalue())
    buffer.close()
    return response
