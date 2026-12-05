"""Análisis inteligente del reporte de ventas con un modelo de texto (OpenRouter).

El servidor arma un resumen AGREGADO del período (totales, métodos de pago, top
de productos, stock, cuentas corrientes) y se lo manda al modelo — nunca se
envían filas crudas ni datos de clientes. La IA interpreta; los números los
calculamos acá, así no inventa porcentajes.

La clave es la misma `OPENROUTER_API_KEY` del escáner de remitos. El modelo se
cambia con `REPORTE_IA_MODELO` (por defecto Llama 3.3 70B, gratis en OpenRouter).
"""
import json
import os
import re
import urllib.request
from collections import defaultdict
from datetime import timedelta

from django.db.models import Sum, Count
from django.utils import timezone

MODELO = os.getenv('REPORTE_IA_MODELO', 'nvidia/nemotron-3-ultra-550b-a55b:free')
OPENROUTER = os.getenv('OPENROUTER_API_KEY', '')

PROMPT = (
    "Sos un analista de negocio senior que asesora a un comercio argentino. "
    "Te paso un JSON con el resumen AGREGADO de un período de ventas (ventas, "
    "métodos de pago, productos, stock, cuentas corrientes/fiados). "
    "Analizalo y devolvé SOLO un JSON válido, sin texto antes ni después, "
    "con esta estructura exacta:\n"
    '{\n'
    '  "resumen": "2-3 oraciones con el panorama general del período",\n'
    '  "alertas": ["cosas que requieren atención urgente, solo si hay datos que las respalden"],\n'
    '  "observaciones": ["patrones y datos interesantes del período"],\n'
    '  "recomendaciones": ["acciones concretas y accionables para el negocio"]\n'
    '}\n'
    "Reglas: escribí en español rioplatense, directo y concreto. NO inventes "
    "números — usá solo los que te paso. Si una sección no tiene nada útil que "
    "decir, dejala como lista vacía. Máximo 5 ítems por sección. "
    "Los importes están en pesos argentinos."
)


def _f(v):
    return round(float(v or 0), 2)


def build_summary(sales, start_date, end_date, company_id, user=None):
    """Resumen agregado del período para mandarle al modelo (compacto).
    Atado a la empresa activa y al usuario que lo solicita."""
    from core.erp.models import (Company, DetSale, DetEmployeeAccount,
                                 EmployeeAccountSale, Product, Sale, StockMovement)
    from django.db.models import F
    from core.erp.views.cash_register.views import sale_payment_parts

    empresa = ''
    if company_id:
        try:
            empresa = Company.objects.get(id=company_id).name
        except Company.DoesNotExist:
            pass
    generado_por = (user.get_full_name() or user.username) if user else ''

    sales_list = list(sales.select_related('company'))
    total = _f(sum(float(s.total or 0) for s in sales_list))
    n = len(sales_list)

    # Período anterior (mismo largo) para comparación
    prev = {}
    try:
        from datetime import datetime
        d1 = datetime.strptime(start_date, '%Y-%m-%d').date()
        d2 = datetime.strptime(end_date, '%Y-%m-%d').date()
        largo = (d2 - d1).days + 1
        p1 = d1 - timedelta(days=largo)
        p2 = d1 - timedelta(days=1)
        from core.erp.models import Sale
        prev_qs = Sale.objects.filter(is_budget=False, status='confirmed',
                                      date_joined__date__range=(p1, p2))
        if company_id:
            prev_qs = prev_qs.filter(company_id=company_id)
        agg = prev_qs.aggregate(t=Sum('total'), c=Count('id'))
        prev = {'desde': str(p1), 'hasta': str(p2), 'ventas': agg['c'] or 0,
                'total': _f(agg['t'] or 0)}
        if prev['total'] > 0:
            prev['variacion_pct'] = round((total - prev['total']) / prev['total'] * 100, 1)
    except Exception:
        pass

    # Métodos de pago (desglose real de combinadas)
    metodos = defaultdict(float)
    for s in sales_list:
        for m, amt in sale_payment_parts(s).items():
            metodos[m] += float(amt)
    for s in sales_list:
        if s.payment_method == 'combined' and not s.payment_details:
            metodos['combined'] += float(s.total or 0)

    # Top productos por cantidad y por facturación (mostrador + fiados)
    from core.erp.views.operator_reports.views import get_product_ranking_data
    ranking, _ = get_product_ranking_data(sales, start_date, end_date,
                                        company_id=company_id, only_sold=True)
    top_qty = [{'producto': p['product'], 'cantidad': p['quantity'],
                'facturado': _f(p['total']), 'stock': p['stock']} for p in ranking[:8]]
    top_rev = sorted(ranking, key=lambda p: -p['total'])[:5]
    top_rev = [{'producto': p['product'], 'facturado': _f(p['total']),
                'cantidad': p['quantity']} for p in top_rev]

    # Categorías
    cat_qs = (DetSale.objects.filter(sale__in=sales)
              .exclude(sale__payment_method='debt')
              .values('prod__cat__name')
              .annotate(q=Sum('cant'), t=Sum('subtotal')).order_by('-t'))
    categorias = [{'categoria': c['prod__cat__name'] or 'Sin categoría',
                   'facturado': _f(c['t'])} for c in cat_qs[:6]]

    # Balance: costo de mercadería vendida (COGS estimado con costo actual) + gastos
    from core.erp.models import Expense
    cobro_ids = EmployeeAccountSale.objects.filter(
        is_paid=True, related_sale_id__isnull=False)
    if company_id:
        cobro_ids = cobro_ids.filter(company_id=company_id)
    cobro_ids = cobro_ids.values('related_sale_id')
    cogs = _f((DetSale.objects.filter(sale__in=sales)
               .exclude(sale__payment_method='debt')
               .exclude(sale_id__in=cobro_ids)
               .aggregate(c=Sum(F('cant') * F('prod__cost_price')))['c']))
    dcc_cost_qs = DetEmployeeAccount.objects.filter(employee_account__is_cancelled=False)
    if company_id:
        dcc_cost_qs = dcc_cost_qs.filter(employee_account__company_id=company_id)
    if start_date and end_date:
        dcc_cost_qs = dcc_cost_qs.filter(employee_account__date_joined__date__range=[start_date, end_date])
    cogs += _f(dcc_cost_qs.aggregate(c=Sum(F('cant') * F('prod__cost_price')))['c'])

    exp_qs = Expense.objects.filter(is_active=True, date__range=[start_date, end_date])
    if company_id:
        exp_qs = exp_qs.filter(company_id=company_id)
    gastos_total = _f(exp_qs.aggregate(t=Sum('amount'))['t'])
    gastos_por_metodo = {
        e['payment_method'] or 'otro': _f(e['t'])
        for e in exp_qs.values('payment_method').annotate(t=Sum('amount')).order_by('-t')
    }
    gastos_top = [{'descripcion': (e.description or 'Gasto')[:60], 'monto': _f(e.amount),
                   'fecha': e.date.strftime('%d/%m')}
                  for e in exp_qs.order_by('-amount')[:5]]
    margen_bruto = _f(total - cogs)
    resultado = _f(margen_bruto - gastos_total)

    # Variación de inventario (stock valorizado al inicio vs al cierre):
    # los pagos de mercadería (ej. "camión") salen como gasto pero en realidad
    # se convirtieron en stock — sin este dato el resultado parece pérdida.
    def _stock_valorizado(fecha):
        inv = Product.objects.all()
        if company_id:
            inv = inv.filter(company_id=company_id)
        prods = list(inv.values('id', 'stock', 'pvp'))
        ids = [p['id'] for p in prods]
        smap = {}
        if fecha:
            for m in (StockMovement.objects
                      .filter(product_id__in=ids, created_at__date__lte=fecha)
                      .order_by('created_at', 'id').values('product_id', 'stock_after')):
                smap[m['product_id']] = float(m['stock_after'])
            for m in (StockMovement.objects
                      .filter(product_id__in=ids, created_at__date__gt=fecha)
                      .order_by('created_at', 'id').values('product_id', 'stock_before')):
                smap.setdefault(m['product_id'], float(m['stock_before']))
        return _f(sum(float(smap.get(p['id'], float(p['stock'] or 0))) * float(p['pvp'] or 0)
                      for p in prods))

    inv_inicio = _stock_valorizado(
        (datetime.strptime(start_date, '%Y-%m-%d').date() - timedelta(days=1))
        if start_date else None)
    inv_cierre = _stock_valorizado(end_date)

    balance = {
        'ingresos_ventas': total,
        'costo_mercaderia_vendida': cogs,
        'margen_bruto': margen_bruto,
        'gastos': {'total': gastos_total, 'cantidad': exp_qs.count(),
                   'por_metodo': gastos_por_metodo, 'mayores': gastos_top},
        'resultado_neto': resultado,
        'positivo': resultado > 0,
        'inventario': {'valorizado_inicio': inv_inicio, 'valorizado_cierre': inv_cierre,
                       'variacion': _f(inv_cierre - inv_inicio)},
        'nota': ('COGS estimado con el costo actual de cada producto. '
                 'OJO: los gastos pueden incluir pagos de mercadería (camión '
                 'del proveedor) — esa plata se convierte en stock, ver la '
                 'variación de inventario antes de concluir pérdida.'),
    }

    # Cuentas corrientes (fiados y cobros del período, deuda abierta)
    cc = {}
    cc_qs = EmployeeAccountSale.objects.filter(is_cancelled=False)
    if company_id:
        cc_qs = cc_qs.filter(company_id=company_id)
    fiadas = cc_qs.filter(date_joined__date__range=[start_date, end_date])
    cobradas = cc_qs.filter(is_paid=True, paid_date__date__range=[start_date, end_date])
    abiertas = cc_qs.filter(is_paid=False)
    cc = {
        'fiadas_nuevas': fiadas.count(),
        'monto_fiado': _f(fiadas.aggregate(t=Sum('total'))['t']),
        'cobradas': cobradas.count(),
        'monto_cobrado': _f(cobradas.aggregate(t=Sum('total'))['t']),
        'deuda_abierta': _f(abiertas.aggregate(t=Sum('total'))['t']),
        'cuentas_abiertas': abiertas.count(),
        'top_deudores': [
            {'nombre': (c.employee.get_full_name() or c.employee.username) if c.employee else '-',
             'debe': _f(float(c.total or 0) - sum(float(p.amount) for p in c.payments.all()))}
            for c in abiertas.order_by('-total')[:5]
        ],
    }

    # Stock: ajustes manuales del período, negativos, valorización
    movs = StockMovement.objects.filter(
        created_at__date__range=[start_date, end_date])
    if company_id:
        movs = movs.filter(company_id=company_id)
    ajustes = movs.filter(movement_type='manual')
    prod_qs = Product.objects.all()
    if company_id:
        prod_qs = prod_qs.filter(company_id=company_id)
    negativos = list(prod_qs.filter(stock__lt=0).values_list('name', 'stock')[:5])
    stock_val = _f(sum(float(p.stock or 0) * float(p.pvp or 0) for p in prod_qs))
    stock = {
        'valorizado': stock_val,
        'ajustes_manuales': ajustes.count(),
        'unidades_ajustadas': _f(ajustes.aggregate(q=Sum('quantity'))['q']),
        'productos_en_negativo': [{'producto': n, 'stock': float(s)} for n, s in negativos],
    }

    # Control de stock: conciliar unidades por comprobante vs movimientos de stock.
    # Detecta: ventas que no descontaron, movimientos sin venta, anulaciones sin devolución.
    mov_sale = {m['product_id']: -float(m['q'] or 0) for m in
                movs.filter(movement_type='sale', sale_id__isnull=False)
                    .values('product_id').annotate(q=Sum('quantity'))}
    mov_cc = {m['product_id']: -float(m['q'] or 0) for m in
              movs.filter(movement_type='employee_account')
                  .values('product_id').annotate(q=Sum('quantity'))}
    mov_cancel = {m['product_id']: float(m['q'] or 0) for m in
                  movs.filter(movement_type='sale_cancel')
                      .values('product_id').annotate(q=Sum('quantity'))}

    vendidas = {r['prod__id']: float(r['total_quantity'] or 0) for r in
                (DetSale.objects.filter(sale__in=sales)
                 .exclude(sale__payment_method='debt')
                 .exclude(sale_id__in=cobro_ids)
                 .values('prod__id').annotate(total_quantity=Sum('cant')))}
    fiadas_qs = DetEmployeeAccount.objects.filter(employee_account__is_cancelled=False)
    if company_id:
        fiadas_qs = fiadas_qs.filter(employee_account__company_id=company_id)
    if start_date and end_date:
        fiadas_qs = fiadas_qs.filter(employee_account__date_joined__date__range=[start_date, end_date])
    fiadas_u = {r['prod__id']: float(r['total_quantity'] or 0)
                for r in fiadas_qs.values('prod__id').annotate(total_quantity=Sum('cant'))}

    # Anulaciones del período: unidades devueltas esperadas vs sale_cancel
    anul_ctrl = Sale.objects.filter(is_budget=False, status='cancelled',
                                    date_joined__date__range=[start_date, end_date])
    if company_id:
        anul_ctrl = anul_ctrl.filter(company_id=company_id)
    anul_det = {r['prod_id']: float(r['q'] or 0) for r in
                DetSale.objects.filter(sale__in=anul_ctrl)
                .values('prod_id').annotate(q=Sum('cant'))}

    mov_cc_cancel = {m['product_id']: float(m['q'] or 0) for m in
                     movs.filter(movement_type='employee_account_cancel')
                         .values('product_id').annotate(q=Sum('quantity'))}

    desfases = []
    for pid in set(list(vendidas) + list(mov_sale) + list(fiadas_u) + list(mov_cc) + list(anul_det) + list(mov_cancel)):
        diffs = []
        # Neto: descontadas por ventas menos devueltas por anulaciones
        v, m = vendidas.get(pid, 0), mov_sale.get(pid, 0) - mov_cancel.get(pid, 0)
        if abs(v - m) > 0.01:
            diffs.append('vendidas %g vs descontadas netas %g' % (v, m))
        f, c = fiadas_u.get(pid, 0), mov_cc.get(pid, 0) - mov_cc_cancel.get(pid, 0)
        if abs(f - c) > 0.01:
            diffs.append('fiadas %g vs descontadas netas %g' % (f, c))
        a, r = anul_det.get(pid, 0), mov_cancel.get(pid, 0)
        if abs(a - r) > 0.01:
            diffs.append('anuladas %g vs devueltas %g' % (a, r))
        if diffs:
            try:
                nombre = Product.objects.get(id=pid).name
            except Product.DoesNotExist:
                nombre = 'producto %s' % pid
            desfases.append({'producto': nombre, 'diferencias': '; '.join(diffs)})

    control_stock = {
        'productos_con_desfase': len(desfases),
        'detalle': desfases[:6],
        'nota': ('Compara unidades por comprobante (venta/fiado/anulación) con '
                 'movimientos reales de stock. Desfase = mercadería movida sin '
                 'registro o registro sin movimiento.'),
    }

    # Patrones: ventas por día de semana y por hora, anulaciones
    por_dia = defaultdict(lambda: [0, 0.0])
    por_hora = defaultdict(lambda: [0, 0.0])
    dias_es = ['Lun', 'Mar', 'Mié', 'Jue', 'Vie', 'Sáb', 'Dom']
    for s in sales_list:
        lt = timezone.localtime(s.date_joined)
        por_dia[dias_es[lt.weekday()]][0] += 1
        por_dia[dias_es[lt.weekday()]][1] += float(s.total or 0)
        por_hora[lt.hour][0] += 1
        por_hora[lt.hour][1] += float(s.total or 0)
    top_dias = sorted(por_dia.items(), key=lambda kv: -kv[1][1])[:3]
    top_horas = sorted(por_hora.items(), key=lambda kv: -kv[1][0])[:3]

    anuladas = 0
    anuladas_total = 0.0
    from core.erp.models import Sale
    anul_qs = Sale.objects.filter(is_budget=False, status='cancelled',
                                  date_joined__date__range=[start_date, end_date])
    if company_id:
        anul_qs = anul_qs.filter(company_id=company_id)
    a = anul_qs.aggregate(c=Count('id'), t=Sum('total'))
    anuladas, anuladas_total = a['c'] or 0, _f(a['t'] or 0)

    return {
        'empresa': empresa, 'generado_por': generado_por,
        'periodo': {'desde': start_date, 'hasta': end_date},
        'ventas': {'cantidad': n, 'total': total,
                   'ticket_promedio': _f(total / n) if n else 0},
        'periodo_anterior': prev,
        'metodos_pago': {m: _f(v) for m, v in metodos.items()},
        'balance': balance,
        'top_productos_cantidad': top_qty,
        'top_productos_facturacion': top_rev,
        'categorias': categorias,
        'cuentas_corrientes': cc,
        'stock': stock,
        'control_stock': control_stock,
        'patrones': {
            'dias_fuertes': [{'dia': d, 'ventas': c, 'total': _f(t)} for d, (c, t) in top_dias],
            'horas_pico': [{'hora': '%02d:00' % h, 'ventas': c, 'total': _f(t)} for h, (c, t) in top_horas],
            'anulaciones': {'cantidad': anuladas, 'total': anuladas_total},
        },
    }


def analizar(summary):
    """Manda el resumen a OpenRouter y devuelve el dict del análisis."""
    if not OPENROUTER:
        raise RuntimeError('No hay OPENROUTER_API_KEY configurada en el servidor.')
    payload = {
        'model': MODELO,
        'messages': [
            {'role': 'system', 'content': PROMPT},
            {'role': 'user', 'content': 'Analizá este resumen de ventas:\n' + json.dumps(summary, ensure_ascii=False, indent=1, default=str)},
        ],
        'temperature': 0.3,
        'max_tokens': 2000,
        'reasoning': {'enabled': False},
    }
    req = urllib.request.Request(
        'https://openrouter.ai/api/v1/chat/completions',
        data=json.dumps(payload).encode(),
        headers={'Authorization': 'Bearer ' + OPENROUTER,
                 'Content-Type': 'application/json'},
    )
    with urllib.request.urlopen(req, timeout=60) as r:
        resp = json.loads(r.read().decode())
    texto = resp['choices'][0]['message']['content'].strip()
    m = re.search(r'\{.*\}', texto, re.S)
    if m:
        texto = m.group(0)
    data = json.loads(texto)
    return {
        'resumen': str(data.get('resumen') or ''),
        'alertas': [str(a) for a in (data.get('alertas') or [])][:5],
        'observaciones': [str(o) for o in (data.get('observaciones') or [])][:5],
        'recomendaciones': [str(r) for r in (data.get('recomendaciones') or [])][:5],
    }
