from django.views.generic import ListView, CreateView, UpdateView, DeleteView, DetailView
from django.contrib.auth.mixins import LoginRequiredMixin, PermissionRequiredMixin
from django.contrib.auth.decorators import login_required
from django.urls import reverse_lazy
from django.db import transaction
from django.contrib import messages
from django.http import JsonResponse, HttpResponse
from django.shortcuts import get_object_or_404, render
from core.erp.models import Remito, DetalleRemito, Product, Supplier, FacturaProveedor, CONDICION_IVA_CHOICES
from core.erp.services.stock_service import log_stock_movement
from core.erp.forms import RemitoForm
from core.erp.mixins import get_active_company_id
from decimal import Decimal
import json
import logging
import math

logger = logging.getLogger(__name__)


def _prod_iva_rate_frac(producto):
    """IVA del producto como fracción para el JS del formulario; None si no tiene."""
    if not producto or not producto.iva_rate:
        return None
    rate = Decimal(str(producto.iva_rate))
    return float(rate / 100) if rate > 1 else float(rate)


def _prod_impacto_data(p):
    """Datos del producto para proyectar stock/costo/PVP en el formulario."""
    if not p:
        return None
    return {
        'id': p.id,
        'name': p.name,
        'cat_id': p.cat_id,
        'unit': p.unit,
        'supplier_id': p.supplier_id,
        'stock': float(p.stock or 0),
        'cost_price': float(p.cost_price or 0),
        'margin_percentage': float(p.margin_percentage or 0),
        'freight_percentage': float(p.freight_percentage or 0),
        'supplier_discount': float(p.supplier_discount or 0),
        'supplier_default_discount': float(p.supplier.default_discount_percentage or 0)
        if (p.supplier_id and p.supplier.default_discount_percentage) else 0.0,
        'iva_rate': float(p.iva_rate or 0),
        'pvp': float(p.pvp or 0),
        'pvp_final': float(p.pvp_final or 0),
    }


def _line_iva_rate(remito, prod):
    """Alicuota de IVA de una linea como fraccion (0.21, 0.105...).
    Usa la tasa propia del producto; si no hay producto o la tasa es
    None/0 (= sin dato, en este sistema 0 nunca fue "exento"), cae al %
    declarado en el remito."""
    rate = getattr(prod, 'iva_rate', None) if prod else None
    if not rate:
        rate = (remito.iva_porcentaje or Decimal('0')) / Decimal('100')
    if rate and rate > Decimal('1'):   # valores legacy guardados en %
        rate = rate / Decimal('100')
    return rate or Decimal('0')


class RemitoListView(LoginRequiredMixin, PermissionRequiredMixin, ListView):
    model = Remito
    template_name = 'remito/list.html'
    permission_required = 'erp.view_remito'
    paginate_by = 20

    def get_queryset(self):
        queryset = super().get_queryset()
        # Filtrar por empresa activa
        active_cid = get_active_company_id(self.request)
        if active_cid:
            queryset = queryset.filter(company_id=active_cid)
        else:
            queryset = queryset.none()
        # Filtros
        tipo = self.request.GET.get('tipo')
        supplier_id = self.request.GET.get('supplier')
        estado = self.request.GET.get('estado')
        
        if tipo:
            queryset = queryset.filter(tipo=tipo)
        if supplier_id:
            queryset = queryset.filter(supplier_id=supplier_id)
        if estado:
            queryset = queryset.filter(estado=estado)
        
        return queryset.select_related('supplier', 'company', 'created_by')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['title'] = 'Remitos'
        context['entity'] = 'Remito'
        context['create_url'] = reverse_lazy('erp:remito_create')
        context['list_url'] = reverse_lazy('erp:remito_list')
        context['suppliers'] = Supplier.objects.filter(is_active=True)
        active_cid = get_active_company_id(self.request)
        if active_cid:
            context['suppliers'] = context['suppliers'].filter(company_id=active_cid)
        context['estados'] = Remito.ESTADO_CHOICES
        context['tipos'] = Remito.TIPO_CHOICES
        return context

    def post(self, request, *args, **kwargs):
        action = request.POST.get('action')
        if action == 'searchdata':
            data = []
            queryset = self.get_queryset()
            for obj in queryset:
                item = {
                    'id': obj.id,
                    'numero': obj.numero,
                    'tipo': obj.tipo,
                    'supplier': {'name': obj.supplier.name if obj.supplier else '-'},
                    'fecha': obj.fecha.isoformat() if obj.fecha else None,
                    'estado': obj.estado,
                    'created_by': {'username': obj.created_by.username if obj.created_by else '-'},
                }
                data.append(item)
            return JsonResponse(data, safe=False)
        return JsonResponse({'error': 'Acción no válida'}, status=400)


class RemitoCreateView(LoginRequiredMixin, PermissionRequiredMixin, CreateView):
    model = Remito
    template_name = 'remito/create.html'
    form_class = RemitoForm
    permission_required = 'erp.add_remito'
    success_url = reverse_lazy('erp:remito_list')

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['request'] = self.request
        return kwargs

    def form_valid(self, form):
        form.instance.created_by = self.request.user
        if not form.instance.company_id:
            form.instance.company_id = get_active_company_id(self.request)

        with transaction.atomic():
            self.object = form.save()

            # Procesar detalles enviados en JSON
            detalles_json = self.request.POST.get('detalles_json', '')
            if detalles_json:
                try:
                    detalles = json.loads(detalles_json)
                    for det in detalles:
                        producto = Product.objects.get(pk=det['prod_id'])
                        DetalleRemito.objects.create(
                            remito=self.object,
                            prod=producto,
                            cantidad=det['cantidad'],
                            precio_unitario=det['precio_unitario']
                        )
                except Exception as e:
                    messages.error(self.request, f'Error al guardar detalles: {e}')
                    raise

        messages.success(self.request, 'Remito creado exitosamente.')
        return super().form_valid(form)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['title'] = 'Nuevo Remito'
        context['entity'] = 'Remito'
        context['list_url'] = self.success_url
        return context


class RemitoDetailView(LoginRequiredMixin, PermissionRequiredMixin, DetailView):
    model = Remito
    template_name = 'remito/detail.html'
    permission_required = 'erp.view_remito'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['title'] = f'Detalle Remito {self.object.numero}'
        context['entity'] = 'Remito'
        detalles = list(self.object.detalleremito_set.select_related('prod'))
        subtotal_lineas = sum(d.subtotal for d in detalles)
        context['total'] = subtotal_lineas
        if self.object.iva_porcentaje and self.object.iva_porcentaje > 0:
            # IVA por linea: cada producto tributa con su propia alicuota
            for d in detalles:
                d.line_iva_rate = _line_iva_rate(self.object, d.prod)
                d.line_iva_label = '%g' % float(d.line_iva_rate * 100)
            if getattr(self.object, 'iva_modo', 'incluido') == 'agregado':
                # Precios netos: el IVA se suma sobre el subtotal por alicuota
                for d in detalles:
                    d.neto = d.subtotal
                    d.iva_monto = (d.subtotal * d.line_iva_rate).quantize(Decimal('0.01'))
                # Liquidar IVA por grupo (como AFIP) y repartir la diferencia
                # de redondeo en la ultima linea de cada alicuota
                groups = {}
                for d in detalles:
                    groups.setdefault(d.line_iva_rate, []).append(d)
                for rate, lines in groups.items():
                    iva_grupo = (sum(d.subtotal for d in lines) * rate).quantize(Decimal('0.01'))
                    diff = iva_grupo - sum(d.iva_monto for d in lines)
                    if diff:
                        lines[-1].iva_monto += diff
                context['total_neto'] = subtotal_lineas
                context['total_iva'] = sum(d.iva_monto for d in detalles)
                context['total'] = context['total_neto'] + context['total_iva']
            else:
                # Precios con IVA incluido: se extrae con la tasa de cada linea
                for d in detalles:
                    d.neto = (d.subtotal / (Decimal('1') + d.line_iva_rate)).quantize(Decimal('0.01'))
                    d.iva_monto = d.subtotal - d.neto
                context['total_neto'] = sum(d.neto for d in detalles)
                context['total_iva'] = sum(d.iva_monto for d in detalles)
            # Desglose por alicuota para el footer
            breakdown = {}
            for d in detalles:
                b = breakdown.setdefault(d.line_iva_rate, {'neto': Decimal('0'), 'iva': Decimal('0')})
                b['neto'] += d.neto
                b['iva'] += d.iva_monto
            context['iva_breakdown'] = [
                {'rate': '%g' % float(rate * 100), 'neto': b['neto'], 'iva': b['iva']}
                for rate, b in sorted(breakdown.items(), key=lambda x: x[0], reverse=True)
            ]
        context['detalles'] = detalles
        # Proyeccion del impacto al procesar (solo remitos pendientes):
        # misma logica que procesar_remito para stock, costo y PVP.
        context['show_impacto'] = self.object.estado == 'pending'
        if self.object.estado == 'pending':
            iva_incluido = (
                self.object.iva_porcentaje and self.object.iva_porcentaje > 0
                and getattr(self.object, 'iva_modo', 'incluido') != 'agregado'
            )
            ajuste = Decimal('1') + (self.object.ajuste_costo_pct or Decimal('0')) / Decimal('100')
            for d in detalles:
                p = d.prod
                if not p:
                    continue
                stock_antes = p.stock or Decimal('0')
                d.stock_antes = stock_antes
                d.stock_despues = (stock_antes + d.cantidad) if self.object.tipo == 'entrada' \
                    else (stock_antes - d.cantidad)
                if self.object.tipo == 'entrada' and d.precio_unitario and d.precio_unitario > 0:
                    iva_divisor = (Decimal('1') + _line_iva_rate(self.object, p)) if iva_incluido else Decimal('1')
                    d.costo_antes = p.cost_price or Decimal('0')
                    d.costo_nuevo = (d.precio_unitario / iva_divisor * ajuste).quantize(Decimal('0.01'))
                    discount = p.get_supplier_discount()
                    cost_eff = d.costo_nuevo * (Decimal('1') - discount / Decimal('100')) \
                        * (Decimal('1') + (p.freight_percentage or Decimal('0')) / Decimal('100'))
                    margin = p.margin_percentage or Decimal('0')
                    nuevo_pvp = Decimal(math.ceil(float(cost_eff * (Decimal('1') + margin / Decimal('100')))))
                    rate = p.iva_rate if p.iva_rate is not None else Decimal('0.21')
                    if rate > Decimal('1'):
                        rate = rate / Decimal('100')
                    d.pvp_antes = p.pvp_final or Decimal('0')
                    d.pvp_nuevo = (nuevo_pvp * (Decimal('1') + rate)).quantize(Decimal('0.01'))
        # Datos para el modal de ajuste de margen/precio de venta
        productos_margen = []
        for d in detalles:
            p = d.prod
            if not p:
                continue
            # Remito pendiente de entrada: el PVP preview debe calcularse sobre
            # el costo que va a quedar al procesar, no el costo actual.
            cost_base = getattr(d, 'costo_nuevo', None) or p.cost_price
            discount = p.get_supplier_discount()
            cost_after_discount = cost_base * (Decimal('1') - discount / Decimal('100'))
            cost_efectivo = cost_after_discount * (Decimal('1') + (p.freight_percentage or Decimal('0')) / Decimal('100'))
            iva_rate = p.iva_rate if p.iva_rate is not None else Decimal('0.21')
            if iva_rate > Decimal('1'):
                iva_rate = iva_rate / 100
            productos_margen.append({
                'prod_id': p.id,
                'name': p.name,
                'cantidad': str(d.cantidad),
                'cost_efectivo': str(cost_efectivo.quantize(Decimal('0.01'))),
                'margin': str(p.margin_percentage or Decimal('0')),
                'iva_rate': str(iva_rate),
                'pvp': str(p.pvp or Decimal('0')),
                'pvp_final': str(p.pvp_final or Decimal('0')),
            })
        context['productos_margen'] = productos_margen
        return context


class RemitoUpdateView(LoginRequiredMixin, PermissionRequiredMixin, UpdateView):
    model = Remito
    template_name = 'remito/create.html'
    form_class = RemitoForm
    permission_required = 'erp.change_remito'
    success_url = reverse_lazy('erp:remito_list')

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['request'] = self.request
        return kwargs

    def form_valid(self, form):
        with transaction.atomic():
            self.object = form.save()

            # Solo se reemplazan detalles si el remito sigue pendiente —
            # en un procesado/facturado cambiar lineas desincronizaria el stock
            if self.object.estado == 'pending':
                detalles_json = self.request.POST.get('detalles_json', '')
                if detalles_json:
                    try:
                        detalles = json.loads(detalles_json)
                        self.object.detalleremito_set.all().delete()
                        for det in detalles:
                            producto = Product.objects.get(pk=det['prod_id'])
                            DetalleRemito.objects.create(
                                remito=self.object,
                                prod=producto,
                                cantidad=det['cantidad'],
                                precio_unitario=det['precio_unitario']
                            )
                    except Exception as e:
                        messages.error(self.request, f'Error al guardar detalles: {e}')
                        raise
            else:
                messages.warning(self.request, 'Solo se actualizó la cabecera: el remito ya está procesado/facturado y sus líneas no se pueden modificar.')

        messages.success(self.request, 'Remito actualizado exitosamente.')
        return super(UpdateView, self).form_valid(form)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['title'] = 'Editar Remito'
        context['entity'] = 'Remito'
        context['list_url'] = self.success_url
        context['detalles_iniciales'] = [
            {
                'prod_id': d.prod_id,
                'prod_name': d.prod.name if d.prod else '-',
                'cantidad': float(d.cantidad),
                'precio_unitario': float(d.precio_unitario),
                'iva_rate': _prod_iva_rate_frac(d.prod),
                'prod_data': _prod_impacto_data(d.prod),
            }
            for d in self.object.detalleremito_set.select_related('prod', 'prod__supplier')
        ]
        context['read_only_items'] = self.object.estado != 'pending'
        return context


class RemitoDeleteView(LoginRequiredMixin, PermissionRequiredMixin, DeleteView):
    model = Remito
    template_name = 'remito/delete.html'
    permission_required = 'erp.delete_remito'
    success_url = reverse_lazy('erp:remito_list')

    def delete(self, request, *args, **kwargs):
        remito = self.get_object()
        if remito.estado in ('processed', 'facturado'):
            messages.error(request, 'No se puede eliminar un remito procesado o facturado.')
            return JsonResponse({'error': 'No se puede eliminar un remito procesado o facturado'}, status=400)
        messages.success(request, 'Remito eliminado exitosamente.')
        return super().delete(request, *args, **kwargs)


def procesar_remito(request, pk):
    """Procesar un remito: actualizar stock de productos"""
    if not request.user.has_perm('erp.manage_remitos'):
        logger.warning("remito_process_permission_denied", extra={
            'user': request.user.username,
            'remito_id': pk
        })
        return JsonResponse({'error': 'No tiene permisos'}, status=403)

    remito = get_object_or_404(Remito, pk=pk)

    if remito.estado not in ('pending',):
        logger.warning("remito_process_invalid_state", extra={
            'remito_id': pk,
            'current_state': remito.estado
        })
        return JsonResponse({'error': f'El remito está {remito.get_estado_display()}, no se puede procesar'}, status=400)

    try:
        with transaction.atomic():
            iva_incluido = (
                remito.iva_porcentaje and remito.iva_porcentaje > 0
                and getattr(remito, 'iva_modo', 'incluido') != 'agregado'
            )
            for detalle in remito.detalleremito_set.all():
                # Usar select_for_update para evitar race conditions
                producto = Product.objects.select_for_update().get(pk=detalle.prod_id)
                stock_antes = producto.stock or Decimal('0')
                if remito.tipo == 'entrada':
                    # Entrada: sumar stock
                    producto.stock += detalle.cantidad
                    # Actualizar costo con el precio neto del remito (sin IVA)
                    # Extraccion por linea: cada producto usa su propia alicuota
                    # y recalcular precio de venta segun el margen del producto
                    if detalle.precio_unitario and detalle.precio_unitario > 0:
                        iva_divisor = (Decimal('1') + _line_iva_rate(remito, producto)) if iva_incluido else Decimal('1')
                        costo_pagado = detalle.precio_unitario / iva_divisor
                        # Ajuste de costo %: la factura se pago a precio viejo pero
                        # el costo de reposicion ya aumento (ej: +4% del proveedor)
                        ajuste = Decimal('1') + (remito.ajuste_costo_pct or Decimal('0')) / Decimal('100')
                        nuevo_costo = (costo_pagado * ajuste).quantize(Decimal('0.01'))
                        if nuevo_costo != producto.cost_price:
                            producto.cost_price = nuevo_costo
                        rate = producto.iva_rate if producto.iva_rate is not None else Decimal('0.21')
                        if rate > Decimal('1'):
                            rate = rate / Decimal('100')
                        discount = producto.get_supplier_discount()
                        cost_after_discount = producto.cost_price * (Decimal('1') - discount / Decimal('100'))
                        cost_with_freight = cost_after_discount * (Decimal('1') + (producto.freight_percentage or Decimal('0')) / Decimal('100'))
                        if detalle.pvp_final and detalle.pvp_final > 0:
                            # PVP fijado a mano en "Ajustar precios": aplicarlo
                            # tal cual (el margen queda implicito vs el costo nuevo)
                            producto.pvp_final = detalle.pvp_final
                            producto.pvp = (producto.pvp_final / (Decimal('1') + rate)).quantize(Decimal('0.01'))
                            if cost_with_freight > 0:
                                implied = ((producto.pvp / cost_with_freight) - Decimal('1')) * Decimal('100')
                                producto.margin_percentage = implied.quantize(Decimal('0.01'))
                        else:
                            margin = producto.margin_percentage or Decimal('0')
                            new_pvp = (cost_with_freight * (Decimal('1') + margin / Decimal('100'))).quantize(Decimal('0.01'))
                            producto.pvp = Decimal(math.ceil(float(new_pvp)))
                            producto.pvp_final = (producto.pvp * (Decimal('1') + rate)).quantize(Decimal('0.01'))
                        producto.synced_to_server = False
                else:
                    # Salida: restar stock. Se permite stock negativo: el remito
                    # documenta una salida física real; el negativo expone que el
                    # stock registrado era menor al real.
                    producto.stock -= detalle.cantidad
                    if producto.stock < 0:
                        logger.warning("remito_process_stock_negative", extra={
                            'remito_id': pk,
                            'product_id': producto.id,
                            'product_name': producto.name,
                            'resulting_stock': float(producto.stock),
                            'quantity': float(detalle.cantidad)
                        })
                producto.save()
                log_stock_movement(producto, stock_antes, movement_type='remito',
                                   user=request.user, remito=remito,
                                   ref=f'Remito {remito.get_tipo_display()} {remito.numero}')

            remito.estado = 'processed'
            remito.stock_applied = True
            remito.save()

            logger.info("remito_process_success", extra={
                'remito_id': pk,
                'tipo': remito.tipo,
                'user': request.user.username
            })

        return JsonResponse({'success': True, 'message': 'Remito procesado exitosamente'})
    except Exception as e:
        logger.error("remito_process_error", extra={
            'remito_id': pk,
            'user': request.user.username,
            'error': str(e)
        })
        return JsonResponse({'error': str(e)}, status=500)


def anular_remito(request, pk):
    """Anular un remito: revertir stock si está procesado, solo cancelar si está pendiente"""
    if not request.user.has_perm('erp.manage_remitos'):
        logger.warning("remito_anular_permission_denied", extra={
            'user': request.user.username,
            'remito_id': pk
        })
        return JsonResponse({'error': 'No tiene permisos'}, status=403)

    remito = get_object_or_404(Remito, pk=pk)

    if remito.estado == 'cancelled':
        logger.warning("remito_anular_already_cancelled", extra={
            'remito_id': pk
        })
        return JsonResponse({'error': 'El remito ya está anulado'}, status=400)

    try:
        with transaction.atomic():
            # Solo revertir stock si el remito realmente lo aplico al procesarse
            if remito.stock_applied and remito.estado in ('processed', 'facturado'):
                for detalle in remito.detalleremito_set.all():
                    # Usar select_for_update para evitar race conditions
                    producto = Product.objects.select_for_update().get(pk=detalle.prod_id)
                    stock_antes = producto.stock or Decimal('0')
                    if remito.tipo == 'entrada':
                        # Entrada anulado: restar stock. Se permite negativo: si la
                        # mercadería ya se vendió, el negativo muestra el faltante real.
                        producto.stock -= detalle.cantidad
                        if producto.stock < 0:
                            logger.warning("remito_anular_stock_negative", extra={
                                'remito_id': pk,
                                'product_id': producto.id,
                                'product_name': producto.name,
                                'resulting_stock': float(producto.stock),
                                'quantity': float(detalle.cantidad)
                            })
                    else:
                        # Salida anulado: sumar stock
                        producto.stock += detalle.cantidad
                    producto.save()
                    log_stock_movement(producto, stock_antes, movement_type='remito_cancel',
                                       user=request.user, remito=remito,
                                       ref=f'Anulación remito {remito.get_tipo_display()} {remito.numero}')

            remito.estado = 'cancelled'
            remito.stock_applied = False
            remito.save()

            logger.info("remito_anular_success", extra={
                'remito_id': pk,
                'previous_state': remito.estado,
                'user': request.user.username
            })

        return JsonResponse({'success': True, 'message': 'Remito anulado exitosamente'})
    except Exception as e:
        logger.error("remito_anular_error", extra={
            'remito_id': pk,
            'user': request.user.username,
            'error': str(e)
        })
        return JsonResponse({'error': str(e)}, status=500)


@login_required
def actualizar_margen_remito(request, pk):
    """Actualizar el margen de ganancia de los productos cargados en un remito"""
    from core.erp.models import MarginAdjustmentHistory

    if not request.user.has_perm('erp.manage_remitos'):
        return JsonResponse({'error': 'No tiene permisos'}, status=403)
    if request.method != 'POST':
        return JsonResponse({'error': 'Método no permitido'}, status=405)

    remito = get_object_or_404(Remito, pk=pk)
    try:
        data = json.loads(request.body)
        items = data.get('items')
        if items is None:
            # Formato anterior: {margins: {prod_id: margin}}
            items = [{'id': pid, 'margin': m} for pid, m in data.get('margins', {}).items()]
        prod_ids = {pid for pid in remito.detalleremito_set.values_list('prod_id', flat=True) if pid}
        detalles = {d.prod_id: d for d in remito.detalleremito_set.all()}
        ajuste = Decimal('1') + (remito.ajuste_costo_pct or Decimal('0')) / Decimal('100')
        iva_incluido = bool(
            remito.iva_porcentaje and remito.iva_porcentaje > 0
            and getattr(remito, 'iva_modo', 'incluido') != 'agregado'
        )

        snapshot = []
        count = 0
        with transaction.atomic():
            for item in items:
                try:
                    pid = int(item.get('id'))
                except (ValueError, TypeError):
                    continue
                if pid not in prod_ids:
                    continue
                prod = Product.objects.filter(pk=pid).first()
                if not prod:
                    continue
                if remito.company_id and prod.company_id and prod.company_id != remito.company_id:
                    continue

                rate = prod.iva_rate if prod.iva_rate is not None else Decimal('0.21')
                if rate > Decimal('1'):
                    rate = rate / Decimal('100')
                discount = prod.get_supplier_discount()
                # Base del calculo: el costo que va a quedar al procesar el
                # remito (PU de la linea), no el costo viejo del producto. Si
                # se usa prod.cost_price, el margen implicito queda calculado
                # sobre un costo viejo y procesar_remito "estira" el PVP por
                # el % de aumento del costo.
                costo_base = prod.cost_price or Decimal('0')
                detalle = detalles.get(pid)
                if detalle and detalle.precio_unitario and detalle.precio_unitario > 0:
                    iva_divisor = (Decimal('1') + _line_iva_rate(remito, prod)) if iva_incluido else Decimal('1')
                    costo_base = (detalle.precio_unitario / iva_divisor * ajuste).quantize(Decimal('0.01'))
                cost_after_discount = costo_base * (Decimal('1') - discount / Decimal('100'))
                cost_with_freight = cost_after_discount * (Decimal('1') + (prod.freight_percentage or Decimal('0')) / Decimal('100'))

                pvp_final_in = item.get('pvp_final')
                if pvp_final_in is not None:
                    # Precio de venta final fijado a mano (ej: precio que indica
                    # el encargado). Se persiste el PVP exacto y el margen
                    # implicito para que futuros recalculos no lo pisen.
                    try:
                        pvpf = Decimal(str(pvp_final_in))
                    except Exception:
                        continue
                    if pvpf < 0:
                        continue
                else:
                    margin_in = item.get('margin')
                    if margin_in is None:
                        continue
                    try:
                        new_margin = Decimal(str(margin_in))
                    except Exception:
                        continue
                    if new_margin < 0:
                        continue

                snapshot.append({
                    'id': prod.id,
                    'margin_percentage': str(prod.margin_percentage),
                    'pvp': str(prod.pvp),
                    'pvp_final': str(prod.pvp_final),
                })

                if pvp_final_in is not None:
                    prod.pvp_final = pvpf.quantize(Decimal('0.01'))
                    prod.pvp = (prod.pvp_final / (Decimal('1') + rate)).quantize(Decimal('0.01'))
                    if cost_with_freight > 0:
                        implied = ((prod.pvp / cost_with_freight) - Decimal('1')) * Decimal('100')
                        prod.margin_percentage = implied.quantize(Decimal('0.01'))
                    # El PVP acordado queda en la linea: procesar_remito lo
                    # aplica tal cual y no lo "estira" el ceil+IVA del recalculo
                    if detalle:
                        detalle.pvp_final = prod.pvp_final
                        detalle.save()
                else:
                    prod.margin_percentage = new_margin
                    if cost_with_freight > 0:
                        # Misma fórmula que adjust_margin: costo - descuento prov. + flete, x margen, redondeo
                        new_pvp = (cost_with_freight * (Decimal('1') + new_margin / Decimal('100'))).quantize(Decimal('0.01'))
                        prod.pvp = Decimal(math.ceil(float(new_pvp)))
                        prod.pvp_final = (prod.pvp * (Decimal('1') + rate)).quantize(Decimal('0.01'))
                    if detalle:
                        detalle.pvp_final = None
                        detalle.save()
                prod.synced_to_server = False
                prod.save()
                count += 1

            if snapshot:
                MarginAdjustmentHistory.objects.create(
                    company_id=remito.company_id,
                    percentage=Decimal('0'),
                    product_count=count,
                    snapshot=snapshot,
                    created_by=request.user,
                )

        return JsonResponse({'success': True, 'count': count, 'message': f'Se actualizaron los precios de {count} productos'})
    except Exception as e:
        logger.error("remito_margin_update_error", extra={
            'remito_id': pk,
            'user': request.user.username,
            'error': str(e)
        })
        return JsonResponse({'error': str(e)}, status=500)


def agregar_detalle_remito(request):
    """Agregar un producto al remito (AJAX)"""
    if not request.user.has_perm('erp.manage_remitos'):
        return JsonResponse({'error': 'No tiene permisos'}, status=403)
    
    if request.method == 'POST':
        data = json.loads(request.body)
        remito_id = data.get('remito_id')
        prod_id = data.get('prod_id')
        cantidad = data.get('cantidad')
        precio_unitario = data.get('precio_unitario')
        
        try:
            remito = Remito.objects.get(pk=remito_id)
            producto = Product.objects.get(pk=prod_id)
            
            # Si es entrada y no se especifica precio, usar precio de costo
            if remito.tipo == 'entrada' and not precio_unitario:
                precio_unitario = producto.cost_price or 0
            
            detalle = DetalleRemito(
                remito=remito,
                prod=producto,
                cantidad=cantidad,
                precio_unitario=precio_unitario
            )
            detalle.save()
            
            return JsonResponse({'success': True, 'detalle': detalle.toJSON()})
        except Exception as e:
            return JsonResponse({'error': str(e)}, status=500)
    
    return JsonResponse({'error': 'Método no permitido'}, status=405)


def eliminar_detalle_remito(request, detalle_id):
    """Eliminar un detalle del remito (AJAX)"""
    if not request.user.has_perm('erp.manage_remitos'):
        return JsonResponse({'error': 'No tiene permisos'}, status=403)
    
    try:
        detalle = DetalleRemito.objects.get(pk=detalle_id)
        if detalle.remito.estado != 'pending':
            return JsonResponse({'error': 'No se puede modificar un remito procesado'}, status=400)
        
        detalle.delete()
        return JsonResponse({'success': True})
    except DetalleRemito.DoesNotExist:
        return JsonResponse({'error': 'Detalle no encontrado'}, status=404)
    except Exception as e:
        return JsonResponse({'error': str(e)}, status=500)


@login_required
def facturar_remito(request, pk):
    """Facturar un remito procesado: crear FacturaProveedor, ajustar cost_price, marcar remito como facturado"""
    if not request.user.has_perm('erp.manage_remitos'):
        return JsonResponse({'error': 'No tiene permisos'}, status=403)

    remito = get_object_or_404(Remito, pk=pk)

    if remito.estado != 'processed':
        return JsonResponse({'error': f'El remito debe estar procesado para facturarlo (estado actual: {remito.get_estado_display()})'}, status=400)

    if remito.tipo != 'entrada':
        return JsonResponse({'error': 'Solo se pueden facturar remitos de entrada'}, status=400)

    detalles = list(remito.detalleremito_set.select_related('prod').all())
    if remito.iva_porcentaje and remito.iva_porcentaje > 0 and getattr(remito, 'iva_modo', 'incluido') != 'agregado':
        neto_remito = Decimal('0')
        for d in detalles:
            d.neto = (d.subtotal / (Decimal('1') + _line_iva_rate(remito, d.prod))).quantize(Decimal('0.01'))
            neto_remito += d.neto
    else:
        # Sin IVA o modo 'agregado': los precios ya son netos
        neto_remito = sum(d.subtotal for d in detalles)

    if request.method == 'POST':
        try:
            with transaction.atomic():
                tipo_comprobante = int(request.POST.get('tipo_comprobante', 6))
                punto_venta = int(request.POST.get('punto_venta', 0))
                numero_comprobante = int(request.POST.get('numero_comprobante', 0))
                fecha = request.POST.get('fecha')
                cuit_proveedor = request.POST.get('cuit_proveedor', '').strip()
                condicion_iva = request.POST.get('condicion_iva', 'RI').strip()
                neto_gravado = Decimal(request.POST.get('neto_gravado', '0') or '0')
                neto_no_gravado = Decimal(request.POST.get('neto_no_gravado', '0') or '0')
                neto_exento = Decimal(request.POST.get('neto_exento', '0') or '0')
                iva_21 = Decimal(request.POST.get('iva_21', '0') or '0')
                iva_10_5 = Decimal(request.POST.get('iva_10_5', '0') or '0')
                iva_27 = Decimal(request.POST.get('iva_27', '0') or '0')
                iva_2_5 = Decimal(request.POST.get('iva_2_5', '0') or '0')
                iva_0 = Decimal(request.POST.get('iva_0', '0') or '0')
                impuesto_interno = Decimal(request.POST.get('impuesto_interno', '0') or '0')
                total = Decimal(request.POST.get('total', '0') or '0')
                cae = request.POST.get('cae', '').strip() or None
                cae_vto = request.POST.get('cae_vto') or None

                if not punto_venta or not numero_comprobante or not fecha:
                    return JsonResponse({'error': 'Faltan datos obligatorios (punto de venta, número, fecha)'}, status=400)

                # Crear la factura
                factura = FacturaProveedor.objects.create(
                    company_id=remito.company_id,
                    supplier=remito.supplier,
                    fecha=fecha,
                    tipo_comprobante=tipo_comprobante,
                    punto_venta=punto_venta,
                    numero_comprobante=numero_comprobante,
                    cuit_proveedor=cuit_proveedor,
                    condicion_iva=condicion_iva,
                    neto_gravado=neto_gravado,
                    neto_no_gravado=neto_no_gravado,
                    neto_exento=neto_exento,
                    iva_21=iva_21,
                    iva_10_5=iva_10_5,
                    iva_27=iva_27,
                    iva_2_5=iva_2_5,
                    iva_0=iva_0,
                    impuesto_interno=impuesto_interno,
                    total=total,
                    cae=cae,
                    cae_vto=cae_vto,
                    remito=remito,
                )

                # Ajustar cost_price de los productos si el neto de la factura difiere del remito
                # Distribuir el neto_gravado proporcionalmente entre los productos del remito
                ajustes = []
                # Calcular neto_remito: 'incluido' saca el IVA, 'agregado' ya es neto
                iva_incluido = (
                    remito.iva_porcentaje and remito.iva_porcentaje > 0
                    and getattr(remito, 'iva_modo', 'incluido') != 'agregado'
                )
                if iva_incluido:
                    neto_remito = sum(
                        d.subtotal / (Decimal('1') + _line_iva_rate(remito, d.prod))
                        for d in detalles
                    )
                else:
                    neto_remito = sum(d.subtotal for d in detalles)
                if neto_gravado > 0 and neto_remito > 0 and neto_gravado != neto_remito:
                    factor = neto_gravado / neto_remito
                    for detalle in detalles:
                        if detalle.prod:
                            if iva_incluido:
                                precio_neto = detalle.precio_unitario / (Decimal('1') + _line_iva_rate(remito, detalle.prod))
                            else:
                                precio_neto = detalle.precio_unitario
                            nuevo_costo = (precio_neto * factor).quantize(Decimal('0.01'))
                            costo_anterior = detalle.prod.cost_price or Decimal('0')
                            if nuevo_costo != costo_anterior:
                                detalle.prod.cost_price = nuevo_costo
                                detalle.prod.save()
                                ajustes.append({
                                    'producto': detalle.prod.name,
                                    'costo_anterior': str(costo_anterior),
                                    'costo_nuevo': str(nuevo_costo),
                                })

                # Marcar remito como facturado
                remito.estado = 'facturado'
                remito.save()

                logger.info("remito_facturado", extra={
                    'remito_id': pk,
                    'factura_id': factura.id,
                    'user': request.user.username,
                    'ajustes_costo': len(ajustes),
                })

                return JsonResponse({
                    'success': True,
                    'factura_id': factura.id,
                    'ajustes': ajustes,
                    'message': f'Remito facturado correctamente. {len(ajustes)} producto(s) con costo ajustado.' if ajustes else 'Remito facturado correctamente.',
                })
        except Exception as e:
            logger.error("remito_facturar_error", extra={
                'remito_id': pk,
                'user': request.user.username,
                'error': str(e)
            })
            return JsonResponse({'error': str(e)}, status=500)

    # GET: mostrar formulario con datos pre-cargados
    context = {
        'title': f'Facturar Remito {remito.numero}',
        'entity': 'Remito',
        'remito': remito,
        'detalles': detalles,
        'neto_remito': neto_remito,
        'list_url': reverse_lazy('erp:remito_list'),
        'tipo_choices': FacturaProveedor.TIPO_COMPROBANTE_CHOICES,
        'condicion_iva_choices': CONDICION_IVA_CHOICES,
    }
    return render(request, 'remito/facturar.html', context)


@login_required
def escanear_remito(request):
    """Recibe un PDF/imagen de factura o remito del proveedor, lo lee con IA
    (core.erp.services.factura_vision) y devuelve el borrador precargado:
    proveedor, número, fecha, descuento y los ítems cruzados con el catálogo.
    Solo precarga la pantalla — no guarda nada."""
    if not request.user.has_perm('erp.manage_remitos'):
        return JsonResponse({'error': 'No tiene permisos'}, status=403)
    if request.method != 'POST':
        return JsonResponse({'error': 'Método no permitido'}, status=405)

    import os
    import re
    import tempfile
    from django.db.models import Q
    from core.erp.services import factura_vision

    archivo = request.FILES.get('archivo')
    if not archivo:
        return JsonResponse({'error': 'No se recibió el archivo.'}, status=400)

    sufijo = os.path.splitext(archivo.name)[1].lower() or '.pdf'
    with tempfile.NamedTemporaryFile(suffix=sufijo, delete=False) as tmp:
        for trozo in archivo.chunks():
            tmp.write(trozo)
        ruta = tmp.name

    try:
        datos = factura_vision.leer_factura(ruta)
    except Exception as e:
        logger.error("remito_escanear_error", extra={'user': request.user.username, 'error': str(e)})
        return JsonResponse({'error': 'No pude leer el comprobante: %s' % e}, status=422)
    finally:
        os.unlink(ruta)

    active_cid = get_active_company_id(request)
    suppliers_qs = Supplier.objects.filter(is_active=True)
    products_qs = Product.objects.all()
    if active_cid:
        suppliers_qs = suppliers_qs.filter(company_id=active_cid)
        products_qs = products_qs.filter(company_id=active_cid)

    # Proveedor: por CUIT primero (exacto), si no por nombre en las dos direcciones
    proveedor = None
    cuit_prov = datos.get('cuit_proveedor') or ''
    if cuit_prov:
        proveedor = suppliers_qs.filter(
            cuit__iregex=r'\D*'.join(map(re.escape, cuit_prov))).first()
    if not proveedor:
        nombre_prov = (datos.get('proveedor') or '').strip()
        if nombre_prov:
            # Comparación tolerante: sin puntuación ("HNOS. S.A." == "HNOS S.A.")
            norm = lambda s: re.sub(r'\s+', ' ', re.sub(r'[^\w\s]', '', (s or '').lower())).strip()
            prov_norm = norm(nombre_prov)
            for p in suppliers_qs:
                pn = norm(p.name)
                if pn and (pn in prov_norm or prov_norm in pn):
                    proveedor = p
                    break

    # Ítems: matchear por codigo_proveedor (del proveedor, luego único global),
    # código de barras (code) o SKU (external_code)
    items = []
    for it in datos.get('items') or []:
        codigo = it['codigo']
        barras = it['cod_barras']
        prod = None
        if codigo:
            if proveedor:
                prod = products_qs.filter(
                    codigo_proveedor__iexact=codigo, supplier=proveedor).first()
            if prod is None:
                q = products_qs.filter(codigo_proveedor__iexact=codigo)
                if q.count() == 1:
                    prod = q.first()
        if prod is None and barras:
            prod = products_qs.filter(code=barras).first()
        if prod is None and codigo:
            prod = products_qs.filter(external_code__iexact=codigo).first()

        items.append({
            'codigo': codigo,
            'cod_barras': barras,
            'descripcion': it['descripcion'],
            'cantidad': str(it['cantidad']),
            'costo': str(it['precio_unitario']),
            'costo_lista': str(it['precio_lista']) if it.get('precio_lista') is not None else None,
            'es_lista': bool(it.get('es_lista')),
            'estado': 'ok' if prod else 'nuevo',
            'producto_id': prod.id if prod else None,
            'nombre': prod.name if prod else it['descripcion'],
            'costo_actual': str(prod.cost_price) if prod else None,
            'stock_actual': str(prod.stock) if prod else None,
            'iva_rate': str(prod.iva_rate or 0) if prod else '0',
            'prod_data': prod.toJSON() if prod else None,
        })

    # Para los ítems sin match exacto: sugerir candidatos por similitud de
    # nombre (palabras de la descripción presentes en el nombre del producto),
    # así el usuario puede elegir el correcto a mano.
    import difflib
    for it in items:
        it['candidatos'] = []
        if it['estado'] == 'ok':
            continue
        desc = (it['descripcion'] or '').upper()
        words = [w for w in re.findall(r'\w{3,}', desc)][:6]
        if not words:
            continue
        # AND progresivo: todas las palabras juntas; si no hay resultados,
        # probar descartando una palabra a la vez (tolera un typo o una
        # palabra extra/menos en la descripción). Reorden no molesta.
        pool = []
        subsets = [words] + [[w for j, w in enumerate(words) if j != i]
                           for i in range(len(words))]
        for subset in subsets:
            if len(subset) < 2:
                continue
            qs_w = products_qs
            for w in subset:
                qs_w = qs_w.filter(name__icontains=w)
            pool = list(qs_w[:40])
            if pool:
                break
        if not pool:
            # Último recurso: OR acotado, se filtra por cantidad de palabras
            q = Q()
            for w in words:
                q |= Q(name__icontains=w)
            pool = list(products_qs.filter(q).order_by('name')[:500])

        def _score(p, _desc=desc, _words=words):
            nom = p.name.upper()
            hits = sum(1 for w in _words if w in nom)
            return (hits, difflib.SequenceMatcher(None, nom, _desc).ratio())

        pool.sort(key=_score, reverse=True)
        it['candidatos'] = [
            {'id': p.id, 'name': p.name, 'costo': str(p.cost_price or 0),
             'stock': str(p.stock or 0), 'iva_rate': str(p.iva_rate or 0),
             'prod_data': p.toJSON()}
            for p in pool if _score(p)[0] >= 2
        ][:5]

    # Fecha DD/MM/AAAA -> AAAA-MM-DD para el input date
    fecha_iso = ''
    m = re.match(r'(\d{1,2})/(\d{1,2})/(\d{4})', datos.get('fecha') or '')
    if m:
        fecha_iso = '%s-%02d-%02d' % (m.group(3), int(m.group(2)), int(m.group(1)))

    return JsonResponse({
        'proveedor': {'id': proveedor.id, 'name': proveedor.name} if proveedor else None,
        'proveedor_texto': datos.get('proveedor') or '',
        'numero': datos.get('numero') or '',
        'fecha': fecha_iso,
        'tipo': datos.get('tipo'),
        'iva_porcentaje': str(datos.get('iva_porcentaje') or ''),
        'descuento_pct': str(datos.get('descuento') or 0),
        'total_comprobante': str(datos.get('total') or ''),
        'items': items,
    })
