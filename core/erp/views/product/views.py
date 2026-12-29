from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib import messages
from django.http import JsonResponse, HttpResponse
from django.urls import reverse_lazy
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_exempt
from django.views.generic import ListView, CreateView, UpdateView, DeleteView, TemplateView

import json
import logging
import os
from datetime import datetime
from django.db import transaction
from decimal import Decimal

# Importar librerías para manejo de Excel/CSV
import numpy
NUMPY_AVAILABLE = True

import pandas as pd
PANDAS_AVAILABLE = True

import openpyxl
OPENPYXL_AVAILABLE = True

from core.erp.forms import ProductForm
from core.erp.models import Product, Category, Company, Supplier, Client, PriceList, StockMovement
from core.erp.services.stock_service import adjust_stock, log_stock_movement
from core.erp.mixins import ValidatePermissionRequiredMixin, CompanyInitialMixin, get_active_company_id
from core.erp.services.server_sync_service import ServerSyncService

# Configurar logging para importación de productos
def setup_import_logger():
    """Configura y retorna un logger para registrar errores de importación"""
    logger = logging.getLogger('import_inventory')
    
    # Si ya tiene handlers, no agregar duplicados
    if logger.handlers:
        return logger
    
    # Crear directorio de logs si no existe
    log_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), 'logs')
    if not os.path.exists(log_dir):
        os.makedirs(log_dir)
    
    # Configurar archivo de log con fecha
    log_file = os.path.join(log_dir, f'import_inventory_{datetime.now().strftime("%Y%m")}.log')
    
    # Crear handler para archivo
    file_handler = logging.FileHandler(log_file, encoding='utf-8')
    file_handler.setLevel(logging.DEBUG)
    
    # Crear formato de log
    formatter = logging.Formatter(
        '%(asctime)s - %(levelname)s - %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )
    file_handler.setFormatter(formatter)
    
    # Configurar logger
    logger.setLevel(logging.DEBUG)
    logger.addHandler(file_handler)
    
    return logger

# Logger global para importación
import_logger = setup_import_logger()

try:
    import mercadopago
except Exception:
    mercadopago = None


class ProductListView(ValidatePermissionRequiredMixin, LoginRequiredMixin, ListView):
    model = Product
    template_name = 'product/list.html'
    permission_required = 'erp.view_product'
    
    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['import_url'] = reverse_lazy('erp:product_import')
        return ctx

    def post(self, request, *args, **kwargs):
        data = {}
        try:
            action = request.POST['action']
            print(f"DEBUG Product: Action received: {action}")
            if action == 'searchdata':
                data = []
                active_cid = get_active_company_id(request)
                qs = Product.objects.all()
                if active_cid:
                    qs = qs.filter(company_id=active_cid)
                else:
                    qs = qs.none()
                # Filtro opcional por proveedor (usado desde remitos)
                supplier_id = request.POST.get('supplier_id')
                if supplier_id:
                    qs = qs.filter(supplier_id=supplier_id)
                # Filtro opcional por término de búsqueda
                term = request.POST.get('term', '').strip()
                if term:
                    from django.db.models import Q
                    q = (
                        Q(name__icontains=term) |
                        Q(code__icontains=term) |
                        Q(external_code__icontains=term) |
                        Q(codigo_proveedor__icontains=term)
                    )
                    # Código de sistema "X-<id>" visible en la grilla (ej: F-5657),
                    # solo para productos sin code real
                    sys_id = term.split('-')[-1]
                    if sys_id.isdigit():
                        q |= Q(pk=int(sys_id)) & (Q(code__isnull=True) | Q(code=''))
                    qs = qs.filter(q)
                print(f"DEBUG Product: Found {qs.count()} products")
                for i in qs:
                    product_data = i.toJSON()
                    # Formatear valores monetarios con separadores de miles
                    if 'pvp' in product_data:
                        product_data['pvp_formatted'] = "${:,.2f}".format(float(product_data['pvp']))
                    if 'pvp_final' in product_data:
                        product_data['pvp_final_formatted'] = "${:,.2f}".format(float(product_data['pvp_final']))
                    data.append(product_data)
                print(f"DEBUG Product: Returning {len(data)} products")
            elif action == 'delete_all':
                # Eliminar todos los productos de la empresa activa
                active_cid = get_active_company_id(request)
                
                qs = Product.objects.all()
                if active_cid:
                    qs = qs.filter(company_id=active_cid)
                else:
                    qs = qs.none()
                count = qs.count()
                qs.delete()
                data = {'success': True, 'count': count}
            elif action == 'adjust_margin':
                from core.erp.models import MarginAdjustmentHistory
                import math

                percentage = Decimal(request.POST.get('percentage', '0'))
                if not percentage:
                    data = {'error': 'Debe ingresar un porcentaje'}
                else:
                    active_cid = get_active_company_id(request)
                    qs = Product.objects.all()
                    if active_cid:
                        qs = qs.filter(company_id=active_cid)
                    else:
                        qs = qs.none()

                    snapshot = []
                    count = 0
                    with transaction.atomic():
                        for prod in qs:
                            if prod.cost_price and prod.cost_price > 0:
                                # Guardar snapshot antes de modificar
                                snapshot.append({
                                    'id': prod.id,
                                    'margin_percentage': str(prod.margin_percentage),
                                    'pvp': str(prod.pvp),
                                    'pvp_final': str(prod.pvp_final),
                                })

                                # Sumar el porcentaje al margen existente
                                prod.margin_percentage = (prod.margin_percentage or Decimal('0')) + percentage

                                # Recalcular PVP: costo * (1 - descuento%) * (1 + flete%) * (1 + margen%)
                                discount = prod.get_supplier_discount()
                                cost_after_discount = prod.cost_price * (1 - discount / 100)
                                cost_with_freight = cost_after_discount * (1 + (prod.freight_percentage or Decimal('0')) / 100)
                                margin_rate = prod.margin_percentage / 100
                                new_pvp = (cost_with_freight * (1 + margin_rate)).quantize(Decimal('0.01'))
                                # Redondear hacia arriba al entero
                                prod.pvp = Decimal(math.ceil(float(new_pvp)))

                                # Recalcular pvp_final
                                rate = prod.iva_rate if prod.iva_rate is not None else Decimal('0.21')
                                if rate > Decimal('1'):
                                    rate = rate / 100
                                prod.pvp_final = (prod.pvp * (1 + rate)).quantize(Decimal('0.01'))

                                prod.synced_to_server = False
                                prod.save()
                                count += 1

                        # Guardar historial
                        MarginAdjustmentHistory.objects.create(
                            company_id=active_cid,
                            percentage=percentage,
                            product_count=count,
                            snapshot=snapshot,
                            created_by=request.user,
                        )

                    data = {'success': True, 'count': count, 'message': f'Se ajustó el margen de {count} productos en +{percentage}%'}
            elif action == 'increase_cost':
                # Aumento de costo directo por proveedor o productos seleccionados
                from core.erp.models import MarginAdjustmentHistory
                import math

                percentage = Decimal(request.POST.get('percentage', '0'))
                mode = request.POST.get('mode', '')
                if not percentage or percentage <= 0:
                    data = {'error': 'Debe ingresar un porcentaje válido'}
                elif mode not in ('supplier', 'selected'):
                    data = {'error': 'Debe elegir un modo de aplicación'}
                else:
                    active_cid = get_active_company_id(request)
                    qs = Product.objects.all()
                    if active_cid:
                        qs = qs.filter(company_id=active_cid)
                    else:
                        qs = qs.none()

                    if mode == 'supplier':
                        supplier_id = request.POST.get('supplier_id')
                        if not supplier_id:
                            data = {'error': 'Debe seleccionar un proveedor'}
                            return JsonResponse(data)
                        qs = qs.filter(supplier_id=supplier_id)
                    else:
                        product_ids = request.POST.getlist('product_ids[]') or request.POST.getlist('product_ids')
                        if not product_ids:
                            data = {'error': 'Debe seleccionar al menos un producto'}
                            return JsonResponse(data)
                        qs = qs.filter(pk__in=product_ids)

                    factor = Decimal('1') + percentage / Decimal('100')
                    snapshot = []
                    count = 0
                    with transaction.atomic():
                        for prod in qs:
                            if prod.cost_price and prod.cost_price > 0:
                                snapshot.append({
                                    'id': prod.id,
                                    'cost_price': str(prod.cost_price),
                                    'margin_percentage': str(prod.margin_percentage),
                                    'pvp': str(prod.pvp),
                                    'pvp_final': str(prod.pvp_final),
                                })

                                # Aumentar el costo directamente
                                prod.cost_price = (prod.cost_price * factor).quantize(Decimal('0.01'))

                                # Recalcular PVP manteniendo descuento, flete y margen
                                discount = prod.get_supplier_discount()
                                cost_after_discount = prod.cost_price * (1 - discount / 100)
                                cost_with_freight = cost_after_discount * (1 + (prod.freight_percentage or Decimal('0')) / 100)
                                margin_rate = (prod.margin_percentage or Decimal('0')) / 100
                                new_pvp = (cost_with_freight * (1 + margin_rate)).quantize(Decimal('0.01'))
                                prod.pvp = Decimal(math.ceil(float(new_pvp)))
                                rate = prod.iva_rate if prod.iva_rate is not None else Decimal('0.21')
                                if rate > Decimal('1'):
                                    rate = rate / 100
                                prod.pvp_final = (prod.pvp * (1 + rate)).quantize(Decimal('0.01'))

                                prod.synced_to_server = False
                                prod.save()
                                count += 1

                        if count == 0:
                            data = {'error': 'No se encontraron productos con costo para actualizar'}
                        else:
                            MarginAdjustmentHistory.objects.create(
                                company_id=active_cid,
                                percentage=percentage,
                                product_count=count,
                                snapshot=snapshot,
                                created_by=request.user,
                            )
                            data = {'success': True, 'count': count, 'message': f'Se aumentó el costo de {count} productos en +{percentage}%'}
            elif action == 'undo_margin':
                from core.erp.models import MarginAdjustmentHistory

                active_cid = get_active_company_id(request)
                history_id = request.POST.get('history_id')
                if not history_id:
                    # Obtener el último ajuste no deshecho
                    hist = MarginAdjustmentHistory.objects.filter(
                        undone=False,
                        company_id=active_cid
                    ).order_by('-created_at').first()
                else:
                    hist = MarginAdjustmentHistory.objects.filter(pk=history_id, company_id=active_cid).first()

                if not hist:
                    data = {'error': 'No hay ajustes para deshacer'}
                else:
                    count = 0
                    with transaction.atomic():
                        for item in hist.snapshot:
                            try:
                                prod = Product.objects.get(pk=item['id'])
                                prod.margin_percentage = Decimal(item['margin_percentage'])
                                prod.pvp = Decimal(item['pvp'])
                                prod.pvp_final = Decimal(item['pvp_final'])
                                if 'cost_price' in item:
                                    prod.cost_price = Decimal(item['cost_price'])
                                prod.synced_to_server = False
                                prod.save()
                                count += 1
                            except Product.DoesNotExist:
                                pass

                        hist.undone = True
                        hist.save()

                    data = {'success': True, 'count': count, 'message': f'Se deshizo el ajuste de {count} productos'}
            elif action == 'last_margin_adjustment':
                from core.erp.models import MarginAdjustmentHistory

                active_cid = get_active_company_id(request)
                hist = MarginAdjustmentHistory.objects.filter(
                    undone=False,
                    company_id=active_cid
                ).order_by('-created_at').first()

                if hist:
                    data = {
                        'id': hist.id,
                        'percentage': str(hist.percentage),
                        'product_count': hist.product_count,
                        'created_at': timezone.localtime(hist.created_at).strftime('%d/%m/%Y %H:%M'),
                    }
                else:
                    data = {}
            elif action == 'adjust_stock':
                if not request.user.has_perm('erp.change_product'):
                    return JsonResponse({'error': 'No tiene permisos para ajustar stock'}, status=403)
                active_cid = get_active_company_id(request)
                prod = Product.objects.filter(pk=request.POST.get('product_id')).first()
                if not prod or (active_cid and prod.company_id != active_cid):
                    data = {'error': 'Producto no encontrado'}
                    return JsonResponse(data)
                try:
                    new_stock = Decimal(str(request.POST.get('new_stock', '')).replace(',', '.'))
                except Exception:
                    data = {'error': 'Cantidad inválida'}
                    return JsonResponse(data)
                reason = (request.POST.get('reason') or '').strip()
                if not reason:
                    data = {'error': 'Debe indicar el motivo del ajuste'}
                    return JsonResponse(data)
                obs = (request.POST.get('notes') or '').strip()
                # Delta calculado bajo lock: si llegan dos requests en paralelo,
                # la segunda ve el stock ya ajustado y resulta no-op (idempotente).
                with transaction.atomic():
                    prod = Product.objects.select_for_update().get(pk=prod.pk)
                    delta = new_stock - Decimal(str(prod.stock or 0))
                    if delta == 0:
                        data = {'success': True, 'stock': float(prod.stock or 0),
                                'message': f'Stock de {prod.name} sin cambios ({prod.stock})'}
                    else:
                        resultante = adjust_stock(
                            prod.id, delta, movement_type='manual', user=request.user,
                            ref=f'Ajuste manual - {prod.name}',
                            notes=reason + (f': {obs}' if obs else ''))
                        data = {'success': True, 'stock': float(resultante),
                                'message': f'Stock de {prod.name} actualizado a {resultante}'}
            elif action == 'stock_history':
                movs = StockMovement.objects.filter(product_id=request.POST.get('product_id'))
                active_cid = get_active_company_id(request)
                if active_cid:
                    movs = movs.filter(company_id=active_cid)
                movs = (movs
                        .select_related('user')
                        .order_by('-created_at')[:50])
                data = [{
                    'fecha': timezone.localtime(m.created_at).strftime('%d/%m/%Y %H:%M'),
                    'tipo': m.get_movement_type_display(),
                    'cantidad': float(m.quantity),
                    'stock_before': float(m.stock_before),
                    'stock_after': float(m.stock_after),
                    'usuario': (m.user.get_full_name() or m.user.username) if m.user else '-',
                    'ref': m.ref,
                    'notes': m.notes,
                } for m in movs]
            else:
                data = {'error': 'Ha ocurrido un error'}
        except Exception as e:
            print(f"DEBUG Product: Exception: {e}")
            data = {'error': str(e)}
        print(f"DEBUG Product: Final data length: {len(data) if isinstance(data, list) else 'error'}")
        return JsonResponse(data, safe=False)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['title'] = 'Listado de Productos'
        context['create_url'] = reverse_lazy('erp:product_create')
        context['list_url'] = reverse_lazy('erp:product_list')
        context['entity'] = 'Productos'
        return context


class ProductCreateView(LoginRequiredMixin, ValidatePermissionRequiredMixin, CompanyInitialMixin, CreateView):
    model = Product
    form_class = ProductForm
    template_name = 'product/create.html'
    success_url = reverse_lazy('erp:product_list')
    permission_required = 'erp.add_product'
    url_redirect = success_url

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_superuser:
            return super(LoginRequiredMixin, self).dispatch(request, *args, **kwargs)
        return super().dispatch(request, *args, **kwargs)

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['request'] = self.request
        return kwargs

    def post(self, request, *args, **kwargs):
         data = {}
         try:
             action = request.POST['action']
             if action == 'add':
                 with transaction.atomic():
                     form = self.get_form()
                     if form.is_valid():
                         from core.subscriptions.services import check_product_limit
                         from core.erp.mixins import get_active_company_id
                         limit_error = check_product_limit(get_active_company_id(request))
                         if limit_error:
                             data['error'] = limit_error
                             return JsonResponse(data)
                         product = form.save(commit=False)
                         if not product.company_id:
                             product.company_id = get_active_company_id(request)
                         product.save()
                         form.save_m2m()
                         if Decimal(str(product.stock or 0)) != 0:
                             log_stock_movement(
                                 product, 0, movement_type='manual',
                                 user=request.user,
                                 ref='Alta de producto',
                                 notes='Stock inicial cargado desde el formulario')
                         data = {
                             'id': product.id,
                             'name': product.name,
                             'pvp': str(product.pvp),
                             'pvp_final': str(product.pvp_final),
                             'cost_price': str(product.cost_price),
                             'iva_rate': str(product.iva_rate),
                         }
                     else:
                         data = {'error': 'Formulario inválido', 'errors': form.errors}
             else:
                 data['error'] = 'No ha ingresado a ninguna opción'
         except Exception as e:
             data['error'] = str(e)
         return JsonResponse(data)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['title'] = 'Creación de un Producto'
        context['entity'] = 'Productos'
        context['list_url'] = reverse_lazy('erp:product_list')
        context['action'] = 'add'
        return context


class ProductUpdateView(LoginRequiredMixin, ValidatePermissionRequiredMixin, UpdateView):
    model = Product
    form_class = ProductForm
    template_name = 'product/create.html'
    success_url = reverse_lazy('erp:product_list')
    permission_required = 'erp.change_product'
    url_redirect = success_url

    def dispatch(self, request, *args, **kwargs):
        self.object = self.get_object()
        if request.user.is_superuser:
            return super(LoginRequiredMixin, self).dispatch(request, *args, **kwargs)
        return super().dispatch(request, *args, **kwargs)

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['request'] = self.request
        return kwargs

    def post(self, request, *args, **kwargs):
        data = {}
        try:
            action = request.POST.get('action')
            if action == 'edit':
                with transaction.atomic():
                    stock_antes = Decimal(str(self.object.stock or 0))
                    form = self.get_form()
                    if form.is_valid():
                        product = form.save()
                        if Decimal(str(product.stock or 0)) != stock_antes:
                            log_stock_movement(
                                product, stock_antes, movement_type='manual',
                                user=request.user,
                                ref='Edicion de producto',
                                notes='Stock modificado desde el formulario')
                        data = {
                            'id': product.id,
                            'name': product.name,
                            'pvp': str(product.pvp),
                            'pvp_final': str(product.pvp_final),
                            'cost_price': str(product.cost_price),
                        }
                    else:
                        data = {'error': 'Formulario inválido', 'errors': form.errors}
            elif action == 'quick_update':
                # Edicion rapida desde el modal del remito: solo los campos
                # del modal, el form completo pisaria campos no enviados.
                prod = self.object
                for f in ('name', 'unit', 'cost_price', 'margin_percentage',
                          'iva_rate', 'supplier_discount', 'freight_percentage',
                          'pvp', 'pvp_final'):
                    val = request.POST.get(f)
                    if val in (None, ''):
                        continue
                    if f in ('name', 'unit'):
                        setattr(prod, f, val)
                    else:
                        setattr(prod, f, Decimal(str(val)))
                cat = request.POST.get('cat')
                if cat:
                    prod.cat_id = int(cat)
                prod.synced_to_server = False
                prod.save()
                data = {
                    'id': prod.id,
                    'name': prod.name,
                    'pvp': str(prod.pvp),
                    'pvp_final': str(prod.pvp_final),
                    'cost_price': str(prod.cost_price),
                    'margin_percentage': str(prod.margin_percentage),
                    'iva_rate': str(prod.iva_rate),
                    'freight_percentage': str(prod.freight_percentage),
                    'supplier_discount': str(prod.supplier_discount),
                }
            else:
                data['error'] = 'No ha ingresado a ninguna opción'
        except Exception as e:
            data['error'] = str(e)
        return JsonResponse(data)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['title'] = 'Edición de un Producto'
        context['entity'] = 'Productos'
        context['list_url'] = self.success_url
        context['action'] = 'edit'
        return context


class ProductLabelsView(LoginRequiredMixin, ValidatePermissionRequiredMixin, TemplateView):
    permission_required = 'erp.view_product'
    template_name = 'product/labels.html'
    paginate_by = 20

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        active_cid = get_active_company_id(self.request)
        qs = Product.objects.all().select_related('cat')
        if active_cid:
            qs = qs.filter(company_id=active_cid)
        cat_id = self.request.GET.get('cat')
        if cat_id:
            qs = qs.filter(cat_id=cat_id)
        for p in qs:
            if not p.qr_token:
                p.save()
        
        # Paginación
        from django.core.paginator import Paginator
        paginator = Paginator(qs.order_by('cat__name', 'name'), self.paginate_by)
        page_number = self.request.GET.get('page', 1)
        page_obj = paginator.get_page(page_number)
        
        ctx['products'] = page_obj
        ctx['page_obj'] = page_obj
        ctx['categories'] = Category.objects.all().order_by('name')
        ctx['title'] = 'Etiquetas de Productos'
        ctx['entity'] = 'Productos'
        return ctx


class ProductPublicDetailView(TemplateView):
    template_name = 'product/product_detail.html'

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        token = self.kwargs.get('token')
        prod = Product.objects.filter(qr_token=token).select_related('cat', 'company').first()
        ctx['product'] = prod
        return ctx


class QuickCartView(TemplateView):
    template_name = 'product/quick_cart.html'

    def _get_cart(self, request):
        cart = request.session.get('quick_cart') or {}
        if not isinstance(cart, dict):
            cart = {}
        return cart

    def _save_cart(self, request, cart):
        request.session['quick_cart'] = cart
        request.session.modified = True

    def get(self, request, *args, **kwargs):
        cart = self._get_cart(request)

        token = request.GET.get('add')
        if token:
            prod = Product.objects.filter(qr_token=token).first()
            if prod:
                key = str(prod.id)
                cart[key] = int(cart.get(key, 0) or 0) + 1
                self._save_cart(request, cart)

        if request.GET.get('clear') == '1':
            cart = {}
            self._save_cart(request, cart)

        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        cart = self._get_cart(self.request)
        ids = [int(k) for k in cart.keys() if str(k).isdigit()]
        items = []
        total = 0
        company = None
        if ids:
            prods = Product.objects.filter(id__in=ids).select_related('company')
            for p in prods:
                qty = int(cart.get(str(p.id), 0) or 0)
                if qty <= 0:
                    continue
                if company is None:
                    company = p.company
                line_total = float(p.pvp_final or p.pvp or 0) * qty
                total += line_total
                items.append({
                    'product': p,
                    'qty': qty,
                    'line_total': line_total,
                })
        ctx['items'] = items
        ctx['total'] = total
        mp_config = None
        if company is not None:
            mp_config = getattr(company, 'mp_config', None)
        ctx['mp_enabled'] = bool(mp_config and mp_config.enabled and mp_config.access_token)
        return ctx


@csrf_exempt
def quick_cart_mp_checkout(request):
    if request.method != 'POST':
        return JsonResponse({'error': 'Método no permitido'}, status=405)

    cart = request.session.get('quick_cart') or {}
    if not isinstance(cart, dict) or not cart:
        return JsonResponse({'error': 'Carrito vacío'}, status=400)

    ids = [int(k) for k in cart.keys() if str(k).isdigit()]
    prods = list(Product.objects.filter(id__in=ids).select_related('company'))
    if not prods:
        return JsonResponse({'error': 'Carrito inválido'}, status=400)

    company = prods[0].company
    mp_config = getattr(company, 'mp_config', None) if company else None
    if not (mp_config and mp_config.enabled and mp_config.access_token):
        return JsonResponse({'error': 'Mercado Pago no está configurado para esta empresa'}, status=400)

    # Cobro por QR habilitado según el plan de suscripción
    from core.subscriptions.services import get_company_limits
    limits = get_company_limits(company.id if company else None)
    if not limits.get('allow_mp_qr', True):
        return JsonResponse({
            'error': f"El cobro por QR de Mercado Pago no está incluido en su plan ({limits.get('plan_name')})."
        }, status=403)

    if mercadopago is None:
        return JsonResponse({'error': 'SDK de Mercado Pago no está instalado en el servidor'}, status=500)

    sdk = mercadopago.SDK(mp_config.access_token)

    items = []
    for p in prods:
        qty = int(cart.get(str(p.id), 0) or 0)
        if qty <= 0:
            continue
        price = float(p.pvp_final or p.pvp or 0)
        items.append({
            "title": p.name,
            "quantity": qty,
            "currency_id": "ARS",
            "unit_price": price,
        })

    if not items:
        return JsonResponse({'error': 'Carrito vacío'}, status=400)

    base_url = request.build_absolute_uri('/')[:-1]
    preference_data = {
        "items": items,
        "back_urls": {
            "success": f"{base_url}/erp/quick-cart/",
            "pending": f"{base_url}/erp/quick-cart/",
            "failure": f"{base_url}/erp/quick-cart/",
        },
        "auto_return": "approved",
    }

    pref = sdk.preference().create(preference_data)
    init_point = pref.get("response", {}).get("init_point")
    if not init_point:
        return JsonResponse({'error': 'No se pudo crear preferencia de pago'}, status=500)

    return JsonResponse({"init_point": init_point})


class ImportInventoryView(LoginRequiredMixin, ValidatePermissionRequiredMixin, TemplateView):
    permission_required = 'erp.add_product'
    template_name = 'product/import.html'
    url_redirect = reverse_lazy('erp:product_list')

    def get(self, request, *args, **kwargs):
        print(f"DEBUG IMPORT: Accediendo a la página de importación")
        print(f"DEBUG IMPORT: numpy disponible: {NUMPY_AVAILABLE}")
        print(f"DEBUG IMPORT: pandas disponible: {PANDAS_AVAILABLE}")
        print(f"DEBUG IMPORT: openpyxl disponible: {OPENPYXL_AVAILABLE}")
        if NUMPY_AVAILABLE:
            print(f"DEBUG IMPORT: Versión numpy: {numpy.__version__}")
        if PANDAS_AVAILABLE:
            print(f"DEBUG IMPORT: Versión pandas: {pd.__version__}")
        if OPENPYXL_AVAILABLE:
            print(f"DEBUG IMPORT: Versión openpyxl: {openpyxl.__version__}")
        
        # Registrar en log
        import_logger.info(f"Usuario {request.user.username} accedió a página de importación")
        import_logger.info(f"Librerías - numpy: {NUMPY_AVAILABLE}, pandas: {PANDAS_AVAILABLE}, openpyxl: {OPENPYXL_AVAILABLE}")
        if NUMPY_AVAILABLE:
            import_logger.info(f"Versión numpy: {numpy.__version__}")
        if PANDAS_AVAILABLE:
            import_logger.info(f"Versión pandas: {pd.__version__}")
        if OPENPYXL_AVAILABLE:
            import_logger.info(f"Versión openpyxl: {openpyxl.__version__}")
        
        return super().get(request, *args, **kwargs)

    def post(self, request, *args, **kwargs):
        if not NUMPY_AVAILABLE or not PANDAS_AVAILABLE or not OPENPYXL_AVAILABLE:
            missing_libs = []
            if not NUMPY_AVAILABLE:
                missing_libs.append("numpy")
            if not PANDAS_AVAILABLE:
                missing_libs.append("pandas")
            if not OPENPYXL_AVAILABLE:
                missing_libs.append("openpyxl")
            
            error_msg = f"""
            ERROR: Las librerías para importación de Excel/CSV no están instaladas.
            Faltan: {', '.join(missing_libs)}
            
            Solución:
            1. Abre una terminal o símbolo del sistema
            2. Activa el entorno virtual: venv\\Scripts\\activate
            3. Instala las librerías: pip install numpy pandas openpyxl
            4. O ejecuta el script: fix_pandas_windows.bat
            
            Si el problema persiste, ejecuta el instalador completo: instalador_pos_bat.bat
            """
            messages.error(request, error_msg)
            return self.get(request, *args, **kwargs)
        action = request.POST.get('action')
        
        # Nueva acción: Importar desde servidor
        if action == 'import_from_server':
            return self.import_from_server(request)
        
        # Nueva acción: Clonar productos seleccionados
        if action == 'clone_server_products':
            return self.clone_server_products(request)
        
        # Paso 1: analizar columnas y mostrar mapeo (archivo "limpio")
        if action == 'analyze':
            file = request.FILES.get('file')
            if not file:
                messages.error(request, 'Debe seleccionar un archivo CSV o Excel')
                return self.get(request, *args, **kwargs)
            try:
                print(f"DEBUG: Intentando leer archivo: {file.name}")
                print(f"DEBUG: Tamaño del archivo: {file.size} bytes")
                print(f"DEBUG: Tipo de contenido: {file.content_type}")
                print(f"DEBUG: pandas disponible: {PANDAS_AVAILABLE}")
                print(f"DEBUG: openpyxl disponible: {OPENPYXL_AVAILABLE}")
                
                # Registrar en log
                import_logger.info(f"Usuario {request.user.username} iniciando análisis de archivo")
                import_logger.info(f"Archivo: {file.name}, Tamaño: {file.size} bytes, Content-Type: {file.content_type}")
                import_logger.info(f"Librerías disponibles - pandas: {PANDAS_AVAILABLE}, openpyxl: {OPENPYXL_AVAILABLE}")
                
                # Detectar sistema operativo para usar método adecuado
                import platform
                is_windows = platform.system() == 'Windows'
                
                if file.name.lower().endswith(('.xlsx', '.xls')):
                    print("DEBUG: Detectado archivo Excel, intentando leer con pandas...")
                    import_logger.info("Detectado archivo Excel, iniciando lectura con pandas...")
                    
                    if is_windows:
                        # MÉTODO WINDOWS: Usar archivo temporal para evitar bloqueos
                        print("DEBUG: Usando método para Windows...")
                        import_logger.info("Usando método de lectura para Windows")
                        
                        try:
                            import tempfile
                            import os
                            
                            # Crear archivo temporal
                            temp_dir = tempfile.gettempdir()
                            temp_file_path = os.path.join(temp_dir, f"temp_import_{request.user.id}_{os.getpid()}.xlsx")
                            
                            # Guardar archivo subido temporalmente
                            with open(temp_file_path, 'wb') as temp_file:
                                for chunk in file.chunks():
                                    temp_file.write(chunk)
                            
                            print(f"DEBUG: Archivo guardado temporalmente en: {temp_file_path}")
                            import_logger.info(f"Archivo guardado temporalmente: {temp_file_path}")
                            
                            # Leer desde archivo temporal
                            df = pd.read_excel(temp_file_path, header=0)
                            print(f"DEBUG: Excel leído desde temporal. Columnas: {list(df.columns)}")
                            
                            # Si hay columnas "Unnamed", intentar detectar encabezados
                            if any(col.startswith('Unnamed:') for col in df.columns):
                                print("DEBUG: Detectadas columnas Unnamed, intentando detectar encabezados...")
                                df_temp = pd.read_excel(temp_file_path, header=None)
                                
                                # Buscar fila de encabezados
                                header_row = None
                                for i in range(min(5, len(df_temp))):
                                    row = df_temp.iloc[i]
                                    if not row.isna().all():
                                        row_str = [str(val).lower() for val in row if pd.notna(val)]
                                        header_keywords = ['nombre', 'codigo', 'precio', 'costo', 'cantidad', 'iva', 'venta', 'proveedor']
                                        if any(keyword in ' '.join(row_str) for keyword in header_keywords):
                                            header_row = i
                                            break
                                
                                if header_row is not None:
                                    df = pd.read_excel(temp_file_path, header=header_row)
                                    print(f"DEBUG: Encabezados encontrados en fila {header_row}")
                                else:
                                    df.columns = [f"Column_{i}" for i in range(len(df.columns))]
                                    print("DEBUG: Usando nombres genéricos")
                            
                            # Limpiar archivo temporal
                            try:
                                os.unlink(temp_file_path)
                                print(f"DEBUG: Archivo temporal eliminado")
                            except Exception as cleanup_error:
                                print(f"WARNING: No se pudo eliminar archivo temporal: {cleanup_error}")
                            
                        except Exception as e:
                            print(f"DEBUG: Método Windows falló: {e}")
                            # Fallback al método Linux
                            print("DEBUG: Intentando fallback al método Linux...")
                            df = pd.read_excel(file, header=0)
                            print(f"DEBUG: Fallback exitoso. Columnas: {list(df.columns)}")
                    
                    else:
                        # MÉTODO LINUX: Lectura directa (método actual)
                        print("DEBUG: Usando método para Linux...")
                        import_logger.info("Usando método de lectura para Linux")
                        
                        # Intentar diferentes métodos para leer el archivo Excel
                        try:
                            # Método 1: Leer con encabezado en la primera fila
                            df = pd.read_excel(file, header=0)
                            print(f"DEBUG: Método 1 - Excel leído con header=0. Columnas: {list(df.columns)}")
                            
                            # Si hay columnas "Unnamed" o la primera fila tiene NaN, intentar detectar encabezados reales
                            if any(col.startswith('Unnamed:') for col in df.columns) or (len(df) > 0 and df.iloc[0].isna().all()):
                                print("DEBUG: Detectadas columnas Unnamed o primera fila vacía, intentando detectar encabezados...")
                                # Volver a leer el archivo desde el principio
                                file.seek(0)
                                df_temp = pd.read_excel(file, header=None)
                                print(f"DEBUG: Excel leído sin encabezado. Columnas: {list(df_temp.columns)}")
                                
                                # Buscar la fila que contiene los encabezados reales
                                header_row = None
                                for i in range(min(5, len(df_temp))):  # Revisar primeras 5 filas
                                    row = df_temp.iloc[i]
                                    # Si la fila tiene datos válidos y no todos son NaN
                                    if not row.isna().all() and any(str(val) not in ['NaN', 'nan', ''] for val in row if pd.notna(val)):
                                        # Si contiene palabras típicas de encabezados
                                        row_str = [str(val).lower() for val in row if pd.notna(val)]
                                        header_keywords = ['nombre', 'codigo', 'precio', 'costo', 'cantidad', 'iva', 'venta', 'proveedor']
                                        if any(keyword in ' '.join(row_str) for keyword in header_keywords):
                                            header_row = i
                                            print(f"DEBUG: Encabezados encontrados en fila {i}: {list(row)}")
                                            break
                                
                                if header_row is not None:
                                    # Usar la fila encontrada como encabezados
                                    df = pd.read_excel(file, header=header_row)
                                    print(f"DEBUG: Excel leído con header={header_row}. Columnas: {list(df.columns)}")
                                else:
                                    # Si no se encuentran encabezados, usar nombres genéricos
                                    file.seek(0)
                                    df = pd.read_excel(file, header=None)
                                    df.columns = [f"Column_{i}" for i in range(len(df.columns))]
                                    print(f"DEBUG: Columnas renombradas genéricamente: {list(df.columns)}")
                        
                        except Exception as e1:
                            print(f"DEBUG: Método 1 falló: {e1}")
                            try:
                                # Método 2: Leer sin encabezado
                                file.seek(0)
                                df = pd.read_excel(file, header=None)
                                print(f"DEBUG: Método 2 - Excel leído sin encabezado. Columnas: {list(df.columns)}")
                                
                                # Asignar nombres genéricos a las columnas
                                df.columns = [f"Column_{i}" for i in range(len(df.columns))]
                                print(f"DEBUG: Columnas renombradas: {list(df.columns)}")
                                
                            except Exception as e2:
                                print(f"DEBUG: Método 2 falló: {e2}")
                                # Método 3: Último intento con parámetros por defecto
                                file.seek(0)
                                df = pd.read_excel(file)
                                print(f"DEBUG: Método 3 - Excel leído con parámetros por defecto. Columnas: {list(df.columns)}")
                    
                    print(f"DEBUG: Excel leído exitosamente. Filas: {len(df)}, Columnas: {len(df.columns)}")
                    import_logger.info(f"Excel leído exitosamente - Filas: {len(df)}, Columnas: {len(df.columns)}")
                    
                else:
                    # Manejo de CSV
                    sep = request.POST.get('sep') or ','
                    print(f"DEBUG: Detectado archivo CSV, usando separador: '{sep}'")
                    import_logger.info(f"Detectado archivo CSV, separador: '{sep}'")
                    
                    if is_windows:
                        # MÉTODO WINDOWS: Usar archivo temporal y múltiples codificaciones
                        print("DEBUG: Usando método CSV para Windows...")
                        import_logger.info("Usando método CSV para Windows")
                        
                        try:
                            import tempfile
                            import os
                            
                            # Crear archivo temporal
                            temp_dir = tempfile.gettempdir()
                            temp_file_path = os.path.join(temp_dir, f"temp_import_{request.user.id}_{os.getpid()}.csv")
                            
                            # Guardar archivo subido temporalmente
                            with open(temp_file_path, 'wb') as temp_file:
                                for chunk in file.chunks():
                                    temp_file.write(chunk)
                            
                            print(f"DEBUG: CSV guardado temporalmente en: {temp_file_path}")
                            
                            # Intentar diferentes codificaciones para Windows
                            encodings_to_try = ['utf-8', 'latin-1', 'cp1252', 'iso-8859-1']
                            df = None
                            
                            for encoding in encodings_to_try:
                                try:
                                    print(f"DEBUG: Intentando encoding: {encoding}")
                                    df = pd.read_csv(temp_file_path, sep=sep, encoding=encoding)
                                    print(f"DEBUG: CSV leído con encoding {encoding}. Columnas: {list(df.columns)}")
                                    break
                                except Exception as encoding_error:
                                    print(f"DEBUG: Encoding {encoding} falló: {encoding_error}")
                                    continue
                            
                            if df is None:
                                # Último intento con configuración por defecto
                                print("DEBUG: Todos los encodings fallaron, intentando con configuración por defecto")
                                df = pd.read_csv(temp_file_path, sep=sep)
                            
                            # Limpiar archivo temporal
                            try:
                                os.unlink(temp_file_path)
                                print(f"DEBUG: Archivo temporal CSV eliminado")
                            except Exception as cleanup_error:
                                print(f"WARNING: No se pudo eliminar archivo temporal CSV: {cleanup_error}")
                            
                        except Exception as e:
                            print(f"DEBUG: Método CSV Windows falló: {e}")
                            # Fallback al método Linux
                            print("DEBUG: Intentando fallback CSV al método Linux...")
                            df = pd.read_csv(file, sep=sep)
                            print(f"DEBUG: Fallback CSV exitoso. Columnas: {list(df.columns)}")
                    
                    else:
                        # MÉTODO LINUX: Lectura directa con UTF-8
                        print("DEBUG: Usando método CSV para Linux...")
                        import_logger.info("Usando método CSV para Linux")
                        df = pd.read_csv(file, sep=sep, encoding='utf-8')
                        print(f"DEBUG: CSV leído con UTF-8. Columnas: {list(df.columns)}")
                    
                    print(f"DEBUG: CSV leído exitosamente. Filas: {len(df)}, Columnas: {len(df.columns)}")
                    import_logger.info(f"CSV leído exitosamente - Filas: {len(df)}, Columnas: {len(df.columns)}")
                
                print(f"DEBUG: Columnas encontradas: {list(df.columns)}")
                print(f"DEBUG: Primeras 5 filas:")
                print(df.head().to_string())
                
                # Registrar información del archivo en log
                import_logger.info(f"Columnas encontradas: {list(df.columns)}")
                import_logger.debug(f"Primeras 5 filas:\n{df.head().to_string()}")
                
            except Exception as e:
                print(f"DEBUG ERROR: Error al leer archivo: {type(e).__name__}: {e}")
                print(f"DEBUG ERROR: Args: {e.args}")
                import traceback
                print(f"DEBUG ERROR: Traceback completo:")
                traceback.print_exc()
                
                # Información adicional para Windows
                import sys
                print(f"DEBUG: Versión de Python: {sys.version}")
                print(f"DEBUG: Versión de pandas: {pd.__version__ if pd else 'No disponible'}")
                print(f"DEBUG: Versión de openpyxl: {openpyxl.__version__ if openpyxl else 'No disponible'}")
                
                # Análisis específico para Windows
                error_str = str(e).lower()
                windows_solution = ""
                
                if 'no module named' in error_str or 'modulenotfounderror' in error_str:
                    if 'pandas' in error_str:
                        windows_solution = """
                        ❌ ERROR: Pandas no está instalado
                        💡 SOLUCIÓN PARA WINDOWS:
                        1. Abrir Símbolo del sistema COMO ADMINISTRADOR
                        2. Ejecutar: pip install pandas
                        3. O ejecutar: pip install --user pandas
                        4. Reiniciar el servidor
                        
                        🚀 SOLUCIÓN AUTOMÁTICA:
                        Ejecutar: instalador_pos_bat.bat
                        """
                    elif 'openpyxl' in error_str:
                        windows_solution = """
                        ❌ ERROR: Openpyxl no está instalado
                        💡 SOLUCIÓN PARA WINDOWS:
                        1. Abrir Símbolo del sistema COMO ADMINISTRADOR
                        2. Ejecutar: pip install openpyxl
                        3. O ejecutar: pip install --user openpyxl
                        4. Reiniciar el servidor
                        
                        🚀 SOLUCIÓN AUTOMÁTICA:
                        Ejecutar: instalador_pos_bat.bat
                        """
                    else:
                        windows_solution = f"""
                        ❌ ERROR: Módulo faltante - {e}
                        💡 SOLUCIÓN PARA WINDOWS:
                        1. Abrir Símbolo del sistema COMO ADMINISTRADOR
                        2. Ejecutar: pip install <nombre_del_módulo>
                        3. O ejecutar: pip install --user <nombre_del_módulo>
                        4. Reiniciar el servidor
                        
                        🚀 SOLUCIÓN AUTOMÁTICA:
                        Ejecutar: instalador_pos_bat.bat
                        """
                
                elif 'permission denied' in error_str or 'access is denied' in error_str:
                    windows_solution = """
                    ❌ ERROR: Permisos denegados
                    💡 SOLUCIÓN PARA WINDOWS:
                    1. Cerrar Excel si está abierto
                    2. Ejecutar el servidor COMO ADMINISTRADOR
                    3. Mover el archivo a una carpeta sin permisos especiales
                    4. Verificar que el archivo no esté de solo lectura
                    
                    📁 CARPETA RECOMENDADA:
                    C:\\Users\\TuUsuario\\Desktop\\importar\\
                    """
                
                elif 'invalid file' in error_str or 'badzipfile' in error_str:
                    windows_solution = f"""
                    ❌ ERROR: Archivo Excel inválido o corrupto
                    💡 SOLUCIÓN PARA WINDOWS:
                    1. Abrir el archivo en Excel y guardarlo como ".xlsx"
                    2. Asegurarse que no esté protegido con contraseña
                    3. Verificar que no esté abierto en otro programa
                    4. Intentar guardar una copia nueva del archivo
                    
                    📋 DETALLES DEL ERROR: {e}
                    """
                
                elif 'memory' in error_str or 'out of memory' in error_str:
                    windows_solution = f"""
                    ❌ ERROR: Sin memoria suficiente
                    💡 SOLUCIÓN PARA WINDOWS:
                    1. Cerrar otros programas
                    2. Dividir el archivo en partes más pequeñas
                    3. Reiniciar el servidor
                    4. Aumentar memoria virtual del sistema
                    
                    📊 ARCHIVO DEMASIADO GRANDE: {file.size} bytes
                    """
                
                elif 'encoding' in error_str or 'utf' in error_str:
                    windows_solution = """
                    ❌ ERROR: Problemas de codificación
                    💡 SOLUCIÓN PARA WINDOWS:
                    1. Guardar el archivo como CSV UTF-8
                    2. O usar Excel y guardarlo como ".xlsx"
                    3. Evitar caracteres especiales en los nombres
                    
                    🔤 CODIFICACIÓN RECOMENDADA: UTF-8
                    """
                
                # Si no se identificó el error específico
                if not windows_solution:
                    windows_solution = f"""
                    ❌ ERROR DESCONOCIDO: {e}
                    💡 SOLUCIÓN GENERAL PARA WINDOWS:
                    1. Ejecutar diagnóstico completo: python diagnostic_excel.py
                    2. Verificar instalación de librerías
                    3. Reiniciar el servidor
                    4. Ejecutar: instalador_pos_bat.bat
                    
                    📋 PARA SOPORTE TÉCNICO:
                    Enviar captura de este error completo
                    """
                
                # Mostrar solución específica
                print("=" * 80)
                print("🔍 DIAGNÓSTICO PARA WINDOWS:")
                print(windows_solution)
                print("=" * 80)
                
                # Registrar error detallado en log
                import_logger.error(f"Error al leer archivo - Usuario: {request.user.username}")
                import_logger.error(f"Archivo: {file.name}, Tamaño: {file.size} bytes")
                import_logger.error(f"Error: {type(e).__name__}: {e}")
                import_logger.error(f"Args: {e.args}")
                import_logger.error(f"Python: {sys.version}")
                import_logger.error(f"Pandas: {pd.__version__ if pd else 'No disponible'}")
                import_logger.error(f"Openpyxl: {openpyxl.__version__ if openpyxl else 'No disponible'}")
                import_logger.error(f"Solución Windows: {windows_solution}")
                import_logger.error(f"Traceback:\n{traceback.format_exc()}")
                
                # En lugar de mostrar solo el error, mostrar la solución
                error_msg = f"""
                ❌ ERROR AL PROCESAR ARCHIVO: {e}
                
                💡 SOLUCIÓN PARA WINDOWS:
                {windows_solution}
                
                📋 PASOS ADICIONALES:
                1. Ejecutar: python diagnostic_excel.py
                2. Seguir las instrucciones específicas
                3. Reiniciar el servidor después de instalar
                4. Intentar nuevamente
                """
                messages.error(request, error_msg)
                return self.get(request, *args, **kwargs)

            columns = list(df.columns)
            
            # Verificar que las columnas sean únicas
            if len(columns) != len(set(columns)):
                print(f"DEBUG: Columnas duplicadas encontradas: {columns}")
                # Hacer únicas las columnas duplicadas
                column_counts = {}
                unique_columns = []
                for i, col in enumerate(columns):
                    if col in column_counts:
                        column_counts[col] += 1
                        unique_col = f"{col}_{column_counts[col]}"
                        unique_columns.append(unique_col)
                        print(f"DEBUG: Renombrando columna duplicada '{col}' a '{unique_col}'")
                    else:
                        column_counts[col] = 0
                        unique_columns.append(col)
                
                # Renombrar las columnas del DataFrame
                df.columns = unique_columns
                columns = unique_columns
                print(f"DEBUG: Columnas únicas finales: {columns}")
            
            request.session['import_df'] = df.to_json(orient='records')
            request.session['import_cols'] = columns
            ctx = {
                'columns': columns,
                'unit_choices': Product.UNIT_CHOICES,
                'fields': ['name', 'cat', 'pvp', 'iva_rate', 'pvp_final', 'unit', 'stock', 'company'],
                'entity_type': request.POST.get('entity_type', 'product'),
                'client_type_choices': Client.TIPO_CLIENTE_CHOICES,
                'price_lists': list(PriceList.objects.filter(is_active=True).values('id', 'name')),
            }
            return self.render_to_response(ctx)

        # Paso 1b: analizar lista de proveedor y devolver CSV limpio para completar
        if action == 'analyze_supplier':
            file = request.FILES.get('file')
            if not file:
                messages.error(request, 'Debe seleccionar un archivo CSV o Excel')
                return self.get(request, *args, **kwargs)
            if not PANDAS_AVAILABLE or not OPENPYXL_AVAILABLE:
                missing_libs = []
                if not PANDAS_AVAILABLE:
                    missing_libs.append("pandas")
                if not OPENPYXL_AVAILABLE:
                    missing_libs.append("openpyxl")
                
                error_msg = f"""
                ERROR: Las librerías para importación de Excel/CSV no están instaladas.
                Faltan: {', '.join(missing_libs)}
                
                Solución:
                1. Abre una terminal o símbolo del sistema
                2. Activa el entorno virtual: venv\\Scripts\\activate
                3. Instala las librerías: pip install pandas openpyxl
                4. O ejecuta el script: fix_pandas_windows.bat
                
                Si el problema persiste, ejecuta el instalador completo: instalador_pos_bat.bat
                """
                messages.error(request, error_msg)
                return self.get(request, *args, **kwargs)
            try:
                print(f"DEBUG PROVEEDOR: Intentando leer archivo: {file.name}")
                print(f"DEBUG PROVEEDOR: Tamaño del archivo: {file.size} bytes")
                print(f"DEBUG PROVEEDOR: Tipo de contenido: {file.content_type}")
                
                # Registrar en log
                import_logger.info(f"Usuario {request.user.username} iniciando análisis de proveedor")
                import_logger.info(f"Archivo proveedor: {file.name}, Tamaño: {file.size} bytes")
                
                if file.name.lower().endswith(('.xlsx', '.xls')):
                    print("DEBUG PROVEEDOR: Detectado archivo Excel, leyendo sin encabezados...")
                    import_logger.info("Detectado archivo Excel de proveedor, leyendo sin encabezados...")
                    raw_df = pd.read_excel(file, header=None)
                    print(f"DEBUG PROVEEDOR: Excel leído. Filas: {len(raw_df)}, Columnas: {len(raw_df.columns)}")
                    import_logger.info(f"Excel leído - Filas: {len(raw_df)}, Columnas: {len(raw_df.columns)}")
                else:
                    sep = request.POST.get('sep') or ','
                    print(f"DEBUG PROVEEDOR: Detectado archivo CSV, usando separador: '{sep}'")
                    import_logger.info(f"Detectado archivo CSV de proveedor, separador: '{sep}'")
                    raw_df = pd.read_csv(file, sep=sep, header=None)
                    print(f"DEBUG PROVEEDOR: CSV leído. Filas: {len(raw_df)}, Columnas: {len(raw_df.columns)}")
                    import_logger.info(f"CSV leído - Filas: {len(raw_df)}, Columnas: {len(raw_df.columns)}")
                
                print(f"DEBUG PROVEEDOR: Primeras 10 filas del archivo original:")
                print(raw_df.head(10).to_string())
                
                # Registrar información del archivo original en log
                import_logger.debug(f"Primeras 10 filas del archivo original:\n{raw_df.head(10).to_string()}")
                
            except Exception as e:
                print(f"DEBUG PROVEEDOR ERROR: Error al leer archivo: {type(e).__name__}: {e}")
                print(f"DEBUG PROVEEDOR ERROR: Args: {e.args}")
                import traceback
                print(f"DEBUG PROVEEDOR ERROR: Traceback completo:")
                traceback.print_exc()
                
                # Registrar error en log
                import_logger.error(f"Error al leer archivo de proveedor - Usuario: {request.user.username}")
                import_logger.error(f"Archivo: {file.name}, Error: {type(e).__name__}: {e}")
                import_logger.error(f"Traceback:\n{traceback.format_exc()}")
                
                messages.error(request, f'No se pudo leer el archivo: {e}')
                return self.get(request, *args, **kwargs)

            # Localizar fila de encabezados (donde aparezca DESCRIPCION)
            header_row = None
            for i, row in raw_df.iterrows():
                values = row.astype(str).str.upper().tolist()
                if any('DESCRIPCION' in v for v in values):
                    header_row = i
                    break
            if header_row is None:
                messages.error(request, 'No se encontró una fila de encabezados con la columna DESCRIPCION.')
                return self.get(request, *args, **kwargs)

            # Releer con encabezados reales
            try:
                print(f"DEBUG PROVEEDOR: Releyendo archivo con encabezados en fila {header_row}")
                import_logger.info(f"Releyendo archivo con encabezados en fila {header_row}")
                
                if file.name.lower().endswith(('.xlsx', '.xls')):
                    print("DEBUG PROVEEDOR: Leyendo Excel con encabezados...")
                    import_logger.info("Leyendo Excel con encabezados...")
                    df = pd.read_excel(file, header=header_row)
                    print(f"DEBUG PROVEEDOR: Excel con encabezados leído. Filas: {len(df)}, Columnas: {len(df.columns)}")
                    import_logger.info(f"Excel con encabezados leído - Filas: {len(df)}, Columnas: {len(df.columns)}")
                else:
                    sep = request.POST.get('sep') or ','
                    print(f"DEBUG PROVEEDOR: Leyendo CSV con encabezados, separador: '{sep}'")
                    import_logger.info(f"Leyendo CSV con encabezados, separador: '{sep}'")
                    df = pd.read_csv(file, sep=sep, header=header_row)
                    print(f"DEBUG PROVEEDOR: CSV con encabezados leído. Filas: {len(df)}, Columnas: {len(df.columns)}")
                    import_logger.info(f"CSV con encabezados leído - Filas: {len(df)}, Columnas: {len(df.columns)}")
                
                print(f"DEBUG PROVEEDOR: Columnas con encabezados: {list(df.columns)}")
                print(f"DEBUG PROVEEDOR: Primeras 5 filas con encabezados:")
                print(df.head().to_string())
                
                # Registrar información con encabezados en log
                import_logger.info(f"Columnas con encabezados: {list(df.columns)}")
                import_logger.debug(f"Primeras 5 filas con encabezados:\n{df.head().to_string()}")
                
            except Exception as e:
                print(f"DEBUG PROVEEDOR ERROR: Error al releer archivo con encabezados: {type(e).__name__}: {e}")
                print(f"DEBUG PROVEEDOR ERROR: Args: {e.args}")
                import traceback
                print(f"DEBUG PROVEEDOR ERROR: Traceback completo:")
                traceback.print_exc()
                
                # Registrar error en log
                import_logger.error(f"Error al releer archivo con encabezados - Usuario: {request.user.username}")
                import_logger.error(f"Archivo: {file.name}, Fila encabezados: {header_row}")
                import_logger.error(f"Error: {type(e).__name__}: {e}")
                import_logger.error(f"Traceback:\n{traceback.format_exc()}")
                
                messages.error(request, f'No se pudo releer el archivo con encabezados: {e}')
                return self.get(request, *args, **kwargs)

            # Normalizar nombres de columnas para buscar equivalentes
            norm_cols = {str(c).strip().upper(): c for c in df.columns}
            col_desc = norm_cols.get('DESCRIPCION') or norm_cols.get('DESCRIPCIÓN')
            col_emp = norm_cols.get('EMPAQUE')
            col_iva = norm_cols.get('IVA')
            col_p_sin = None
            col_p_con = None
            for key, orig in norm_cols.items():
                if 'PRECIO' in key and 'SIN' in key and col_p_sin is None:
                    col_p_sin = orig
                if 'PRECIO' in key and 'SIN' not in key and col_p_con is None:
                    col_p_con = orig

            if col_desc is None or col_p_con is None:
                messages.error(request, 'No se pudieron identificar columnas de DESCRIPCION y PRECIO.')
                return self.get(request, *args, **kwargs)

            # Construir filas normalizadas desde la lista del proveedor
            salida = []
            categoria_actual = None
            for _, row in df.iterrows():
                desc_val = row.get(col_desc)
                emp_val = row.get(col_emp) if col_emp in df.columns else None
                iva_val = row.get(col_iva) if col_iva in df.columns else None
                p_sin_val = row.get(col_p_sin) if col_p_sin in df.columns else None
                p_con_val = row.get(col_p_con)

                # Fila de categoría: solo descripción con resto vacío
                if (pd.notna(desc_val) and str(desc_val).strip() and
                    (col_emp is None or pd.isna(emp_val)) and
                    (col_p_con is None or pd.isna(p_con_val))):
                    categoria_actual = str(desc_val).strip()
                    continue

                # Fila de producto: tiene descripción y precio
                if pd.notna(desc_val) and pd.notna(p_con_val):
                    salida.append({
                        'categoria': categoria_actual,
                        'empaque': str(emp_val).strip() if (col_emp and not pd.isna(emp_val)) else '',
                        'descripcion': str(desc_val).strip(),
                        'iva_raw': str(iva_val).strip() if (col_iva and not pd.isna(iva_val)) else '',
                        'precio_sin': p_sin_val,
                        'precio_con': p_con_val,
                    })

            if not salida:
                messages.error(request, 'No se detectaron filas de productos en la lista del proveedor.')
                return self.get(request, *args, **kwargs)

            norm_df = pd.DataFrame(salida)

            # Armar DataFrame en formato de importación, dejando columnas para completar
            def parse_iva(val):
                try:
                    if not val or pd.isna(val):
                        return ''
                    iva_str = str(val).replace('%', '').replace(',', '.').strip()
                    # Si es un número válido
                    if iva_str.replace('.', '', 1).isdigit():
                        iva_num = float(iva_str)
                        # Si es mayor a 1, asumir que es porcentaje (21 -> 0.21)
                        if iva_num > 1:
                            return iva_num / 100
                        else:
                            return iva_num
                    else:
                        # Mapear valores de texto
                        iva_text = iva_str.lower()
                        iva_map = {
                            'exento': 0, 'exenta': 0, 'no gravado': 0, 'no gravada': 0,
                            '0': 0, '0%': 0,
                            '21': 0.21, '21%': 0.21, '21.0': 0.21, '21.0%': 0.21,
                            '10.5': 0.105, '10.5%': 0.105, '10.50': 0.105, '10.50%': 0.105,
                            '27': 0.27, '27%': 0.27, '27.0': 0.27, '27.0%': 0.27,
                            'iva 21': 0.21, 'iva 10.5': 0.105, 'iva 27': 0.27,
                            'responsable inscripto': 0.21, 'ri': 0.21,
                            'monotributista': 0.105, 'm': 0.105
                        }
                        return iva_map.get(iva_text, 0)
                except Exception:
                    return ''

            import_df = pd.DataFrame()
            import_df['code'] = ''  # para que completes el código
            import_df['name'] = norm_df['descripcion']
            import_df['cat'] = norm_df['categoria']
            import_df['pvp'] = norm_df['precio_con']
            import_df['iva_rate'] = norm_df['iva_raw'].apply(parse_iva)
            import_df['pvp_final'] = ''
            import_df['unit'] = ''
            import_df['stock'] = ''
            import_df['company'] = ''

            # Generar CSV como respuesta descargable
            from django.http import HttpResponse
            import csv as _csv
            response = HttpResponse(content_type='text/csv')
            base_name = file.name.rsplit('.', 1)[0]
            response['Content-Disposition'] = f'attachment; filename="{base_name}_limpio.csv"'

            writer = _csv.writer(response)
            writer.writerow(list(import_df.columns))
            for _, r in import_df.iterrows():
                writer.writerow([r.get(col, '') for col in import_df.columns])

            return response

        # Paso 2: importar usando mapeo
        if action == 'import':
            import_logger.info(f"Usuario {request.user.username} iniciando proceso de importación")

            import_cols = request.session.get('import_cols')
            import_json = request.session.get('import_df')
            if not import_json or not import_cols:
                import_logger.error(f"Sesión de importación no encontrada para usuario {request.user.username}")
                messages.error(request, 'Sesión de importación no encontrada. Analice el archivo nuevamente.')
                return self.get(request, *args, **kwargs)

            def parse_number(val):
                """Parsea valores numéricos en formato argentino o internacional.
                Ej: '$ 5300,00' -> 5300.0, '4240,00' -> 4240.0, '21%' -> 21.0
                """
                if val is None or (isinstance(val, float) and pd.isna(val)):
                    return None
                if isinstance(val, (int, float)) and not pd.isna(val):
                    return float(val)
                s = str(val).strip()
                if not s:
                    return None
                s = s.replace('$', '').replace('€', '').replace('%', '').strip()
                if ',' in s and '.' in s:
                    s = s.replace('.', '').replace(',', '.')
                elif ',' in s:
                    s = s.replace(',', '.')
                try:
                    return float(s)
                except ValueError:
                    return None

            df = pd.read_json(import_json)
            import_logger.info(f"DataFrame cargado desde sesión - Filas: {len(df)}, Columnas: {len(df.columns)}")

            # Dispatch por tipo de entidad
            entity_type = request.POST.get('entity_type', 'product')

            # Límite de productos según el plan de suscripción
            if entity_type == 'product':
                from core.subscriptions.services import get_company_limits
                from core.erp.mixins import get_active_company_id
                active_cid = get_active_company_id(request)
                limits = get_company_limits(active_cid)
                max_products = limits.get('max_products')
                if max_products:
                    current = Product.objects.filter(company_id=active_cid).count()
                    remaining = max_products - current
                    if remaining <= 0:
                        messages.error(request, f"Llegó al límite de {max_products} productos de su plan ({limits.get('plan_name')}). Amplíe su suscripción para cargar más.")
                        return self.get(request, *args, **kwargs)
                    if len(df) > remaining:
                        messages.error(request, f"La importación tiene {len(df)} productos pero su plan ({limits.get('plan_name')}) solo permite {remaining} más (máx. {max_products}).")
                        return self.get(request, *args, **kwargs)

            # --- Importar clientes ---
            if entity_type == 'client':
                map_names = request.POST.get('map_names')
                map_surnames = request.POST.get('map_surnames')
                map_dni = request.POST.get('map_dni')
                map_cuit_cuil = request.POST.get('map_cuit_cuil')
                map_email = request.POST.get('map_email')
                map_telefono = request.POST.get('map_telefono')
                map_address = request.POST.get('map_address')
                map_ciudad = request.POST.get('map_ciudad')
                map_provincia = request.POST.get('map_provincia')
                map_condicion_iva = request.POST.get('map_condicion_iva')
                map_external_code = request.POST.get('map_external_code')
                default_tipo_cliente = request.POST.get('default_tipo_cliente') or None
                default_precio_lista_id = request.POST.get('default_precio_lista') or None

                active_cid = get_active_company_id(request)

                created, updated = 0, 0
                errors = []
                iva_map = {'ri': 'RI', 'responsable inscripto': 'RI', 'm': 'M', 'monotributista': 'M',
                           'cf': 'CF', 'consumidor final': 'CF', 'ex': 'EX', 'exento': 'EX',
                           'nc': 'NC', 'no categorizado': 'NC'}

                for idx, row in df.iterrows():
                    try:
                        raw_names = row.get(map_names) if map_names else None
                        names = str(raw_names).strip() if raw_names is not None and not pd.isna(raw_names) else ''
                        if not names:
                            errors.append(f'Fila {idx+1}: Nombre vacío.')
                            continue

                        raw_dni = row.get(map_dni) if map_dni else None
                        dni = str(raw_dni).strip() if raw_dni is not None and not pd.isna(raw_dni) else ''
                        if not dni:
                            errors.append(f'Fila {idx+1}: DNI vacío.')
                            continue
                        if dni.endswith('.0'):
                            dni = dni[:-2]

                        surnames = ''
                        if map_surnames and not pd.isna(row.get(map_surnames)):
                            surnames = str(row.get(map_surnames)).strip()

                        cuit_cuil = ''
                        if map_cuit_cuil and not pd.isna(row.get(map_cuit_cuil)):
                            cuit_cuil = str(row.get(map_cuit_cuil)).strip()

                        email = ''
                        if map_email and not pd.isna(row.get(map_email)):
                            email = str(row.get(map_email)).strip()

                        telefono = ''
                        if map_telefono and not pd.isna(row.get(map_telefono)):
                            telefono = str(row.get(map_telefono)).strip()

                        address = ''
                        if map_address and not pd.isna(row.get(map_address)):
                            address = str(row.get(map_address)).strip()

                        ciudad = ''
                        if map_ciudad and not pd.isna(row.get(map_ciudad)):
                            ciudad = str(row.get(map_ciudad)).strip()

                        provincia = ''
                        if map_provincia and not pd.isna(row.get(map_provincia)):
                            provincia = str(row.get(map_provincia)).strip()

                        condicion_iva = 'CF'
                        if map_condicion_iva and not pd.isna(row.get(map_condicion_iva)):
                            iva_text = str(row.get(map_condicion_iva)).strip().lower()
                            condicion_iva = iva_map.get(iva_text, 'CF')

                        external_code = ''
                        if map_external_code and not pd.isna(row.get(map_external_code)):
                            external_code = str(row.get(map_external_code)).strip()

                        client = Client.objects.filter(dni=dni).first()
                        if client is None:
                            client = Client(
                                names=names, surnames=surnames, dni=dni,
                                cuit_cuil=cuit_cuil or None, email=email or None,
                                telefono=telefono or None, address=address or None,
                                ciudad=ciudad or None, provincia=provincia or None,
                                condicion_iva=condicion_iva, company_id=active_cid,
                                external_code=external_code or None,
                                tipo_cliente=default_tipo_cliente or 'minorista',
                                precio_lista_id=default_precio_lista_id or None,
                                is_active=True,
                            )
                            client.save()
                            created += 1
                        else:
                            client.names = names
                            if surnames: client.surnames = surnames
                            if cuit_cuil: client.cuit_cuil = cuit_cuil
                            if email: client.email = email
                            if telefono: client.telefono = telefono
                            if address: client.address = address
                            if ciudad: client.ciudad = ciudad
                            if provincia: client.provincia = provincia
                            if external_code: client.external_code = external_code
                            client.condicion_iva = condicion_iva
                            if active_cid: client.company_id = active_cid
                            if default_tipo_cliente: client.tipo_cliente = default_tipo_cliente
                            if default_precio_lista_id: client.precio_lista_id = default_precio_lista_id
                            client.save()
                            updated += 1
                    except Exception as e:
                        errors.append(f'Fila {idx+1}: {e}')
                        import_logger.error(f"Error procesando cliente fila {idx+1}: {e}")

                ctx = {'result': True, 'created': created, 'updated': updated, 'errors': errors}
                for k in ('import_cols', 'import_df'):
                    request.session.pop(k, None)
                return self.render_to_response(ctx)

            # --- Importar proveedores ---
            if entity_type == 'supplier':
                map_name = request.POST.get('map_supplier_name')
                map_code = request.POST.get('map_supplier_code')
                map_cuit = request.POST.get('map_supplier_cuit')
                map_address = request.POST.get('map_supplier_address')
                map_phone = request.POST.get('map_supplier_phone')
                map_email = request.POST.get('map_supplier_email')
                map_external_code = request.POST.get('map_supplier_external_code')
                map_supplier_discount = request.POST.get('map_supplier_discount')

                active_cid = get_active_company_id(request)

                created, updated = 0, 0
                errors = []

                for idx, row in df.iterrows():
                    try:
                        # Saltar filas completamente vacías
                        if row.isna().all():
                            continue

                        raw_name = row.get(map_name) if map_name else None
                        name = str(raw_name).strip() if raw_name is not None and not pd.isna(raw_name) else ''
                        if not name:
                            continue

                        code = ''
                        if map_code and not pd.isna(row.get(map_code)):
                            code = str(row.get(map_code)).strip()

                        cuit = ''
                        if map_cuit and not pd.isna(row.get(map_cuit)):
                            cuit = str(row.get(map_cuit)).strip()

                        address = ''
                        if map_address and not pd.isna(row.get(map_address)):
                            address = str(row.get(map_address)).strip()

                        phone = ''
                        if map_phone and not pd.isna(row.get(map_phone)):
                            phone = str(row.get(map_phone)).strip()

                        email = ''
                        if map_email and not pd.isna(row.get(map_email)):
                            email = str(row.get(map_email)).strip()

                        external_code = ''
                        if map_external_code and not pd.isna(row.get(map_external_code)):
                            external_code = str(row.get(map_external_code)).strip()

                        supplier_discount_val = 0
                        if map_supplier_discount and not pd.isna(row.get(map_supplier_discount)):
                            parsed_sd = parse_number(row.get(map_supplier_discount))
                            if parsed_sd is not None:
                                supplier_discount_val = parsed_sd

                        supplier = None
                        if code:
                            supplier = Supplier.objects.filter(code=code).first()
                        if supplier is None and cuit:
                            supplier = Supplier.objects.filter(cuit=cuit).first()
                        if supplier is None and external_code:
                            supplier = Supplier.objects.filter(external_code=external_code).first()
                        if supplier is None:
                            supplier = Supplier.objects.filter(name__iexact=name).first()

                        if supplier is None:
                            supplier = Supplier(
                                name=name, code=code or None, cuit=cuit or None, address=address or None,
                                phone=phone or None, email=email or None, company_id=active_cid,
                                external_code=external_code or None,
                                default_discount_percentage=supplier_discount_val,
                            )
                            supplier.save()
                            created += 1
                        else:
                            supplier.name = name
                            if code: supplier.code = code
                            if cuit: supplier.cuit = cuit
                            if address: supplier.address = address
                            if phone: supplier.phone = phone
                            if email: supplier.email = email
                            if external_code: supplier.external_code = external_code
                            if supplier_discount_val: supplier.default_discount_percentage = supplier_discount_val
                            if active_cid: supplier.company_id = active_cid
                            supplier.save()
                            updated += 1
                    except Exception as e:
                        errors.append(f'Fila {idx+1}: {e}')
                        import_logger.error(f"Error procesando proveedor fila {idx+1}: {e}")

                ctx = {'result': True, 'created': created, 'updated': updated, 'errors': errors}
                for k in ('import_cols', 'import_df'):
                    request.session.pop(k, None)
                return self.render_to_response(ctx)

            # --- Importar categorías/marcas ---
            if entity_type == 'category':
                map_name = request.POST.get('map_cat_name')
                map_type = request.POST.get('map_cat_type')
                map_type_fixed = (request.POST.get('map_cat_type_fixed') or 'category').strip()
                if map_type_fixed not in ('category', 'brand'):
                    map_type_fixed = 'category'
                map_external_code = request.POST.get('map_cat_external_code')
                map_desc = request.POST.get('map_cat_desc')

                active_cid = get_active_company_id(request)

                created, updated = 0, 0
                errors = []

                for idx, row in df.iterrows():
                    try:
                        if row.isna().all():
                            continue
                        raw_name = row.get(map_name) if map_name else None
                        name = str(raw_name).strip() if raw_name is not None and not pd.isna(raw_name) else ''
                        if not name:
                            errors.append(f'Fila {idx+1}: Nombre vacío.')
                            continue

                        cat_type = map_type_fixed
                        if map_type and not pd.isna(row.get(map_type)):
                            tval = str(row.get(map_type)).strip().lower()
                            if tval in ('brand', 'marca'):
                                cat_type = 'brand'
                            elif tval in ('category', 'categoria', 'categoría'):
                                cat_type = 'category'

                        external_code = ''
                        if map_external_code and not pd.isna(row.get(map_external_code)):
                            external_code = str(row.get(map_external_code)).strip()

                        desc = ''
                        if map_desc and not pd.isna(row.get(map_desc)):
                            desc = str(row.get(map_desc)).strip()

                        # Buscar existente por external_code o nombre
                        cat = None
                        if external_code:
                            cat = Category.objects.filter(external_code=external_code).first()
                        if cat is None:
                            cat = Category.objects.filter(name__iexact=name).first()

                        if cat is None:
                            cat = Category(
                                name=name.upper(),
                                category_type=cat_type,
                                external_code=external_code or None,
                                desc=desc or None,
                                company_id=active_cid,
                            )
                            cat.save()
                            created += 1
                        else:
                            cat.name = name.upper()
                            cat.category_type = cat_type
                            if external_code:
                                cat.external_code = external_code
                            if desc:
                                cat.desc = desc
                            if active_cid:
                                cat.company_id = active_cid
                            cat.save()
                            updated += 1
                    except Exception as e:
                        errors.append(f'Fila {idx+1}: {e}')
                        import_logger.error(f"Error procesando categoria fila {idx+1}: {e}")

                ctx = {'result': True, 'created': created, 'updated': updated, 'errors': errors}
                for k in ('import_cols', 'import_df'):
                    request.session.pop(k, None)
                return self.render_to_response(ctx)

            # --- Conteo/actualización masiva de stock ---
            if entity_type == 'stock':
                from django.db.models import Q

                map_stock_code = request.POST.get('map_stock_code')
                map_stock_qty = request.POST.get('map_stock_qty')
                map_stock_name = request.POST.get('map_stock_name')
                stock_mode = request.POST.get('stock_mode', 'replace')

                if not map_stock_code or not map_stock_qty:
                    messages.error(request, 'Debe mapear el código del producto y la cantidad contada.')
                    return self.get(request, *args, **kwargs)

                active_cid = get_active_company_id(request)

                def norm_code(val):
                    if pd.isna(val):
                        return ''
                    s = str(val).strip()
                    if s.endswith('.0'):
                        s = s[:-2]
                    return s

                # Precargar códigos presentes en el archivo
                codes_in_file = set()
                names_in_file = set()
                for _, row in df.iterrows():
                    c = norm_code(row.get(map_stock_code))
                    if c:
                        codes_in_file.add(c)
                    if map_stock_name and not pd.isna(row.get(map_stock_name)):
                        n = str(row.get(map_stock_name)).strip()
                        if n:
                            names_in_file.add(n.upper())

                prods = Product.objects.filter(
                    Q(code__in=codes_in_file) |
                    Q(external_code__in=codes_in_file) |
                    Q(codigo_proveedor__in=codes_in_file) |
                    Q(name__in=names_in_file)
                )
                if active_cid:
                    prods = prods.filter(company_id=active_cid)

                by_code = {}
                by_ext = {}
                by_prov = {}
                by_name = {}
                for p in prods:
                    if p.code:
                        by_code.setdefault(str(p.code).strip(), p)
                    if p.external_code:
                        by_ext.setdefault(str(p.external_code).strip(), p)
                    if p.codigo_proveedor:
                        by_prov.setdefault(str(p.codigo_proveedor).strip(), p)
                    if p.name:
                        by_name.setdefault(p.name.strip().upper(), p)

                updated = 0
                errors = []
                updated_items = []
                not_found_items = []
                now = timezone.now()

                for idx, row in df.iterrows():
                    try:
                        if row.isna().all():
                            continue
                        code = norm_code(row.get(map_stock_code))
                        if not code:
                            continue

                        qty = parse_number(row.get(map_stock_qty))
                        if qty is None:
                            errors.append(f'Fila {idx+1}: cantidad inválida ({row.get(map_stock_qty)}).')
                            continue

                        name_disp = ''
                        if map_stock_name and not pd.isna(row.get(map_stock_name)):
                            name_disp = str(row.get(map_stock_name)).strip()

                        # Match: código barras -> external_code -> codigo_proveedor -> nombre
                        prod = by_code.get(code) or by_ext.get(code) or by_prov.get(code)
                        if prod is None and name_disp:
                            prod = by_name.get(name_disp.upper())
                        if prod is None:
                            not_found_items.append({'code': code, 'name': name_disp, 'qty': qty})
                            continue

                        old_stock = float(prod.stock or 0)
                        new_stock = qty if stock_mode == 'replace' else old_stock + qty
                        if new_stock < 0:
                            errors.append(f'Fila {idx+1}: stock resultante negativo para {code} ({new_stock}).')
                            continue

                        prod.stock = new_stock
                        prod.stock_modified_locally = now
                        prod.synced_to_server = False
                        prod.save()
                        log_stock_movement(
                            prod, Decimal(str(old_stock)), movement_type='import',
                            user=request.user,
                            ref=f'Importación masiva ({stock_mode})',
                            notes='Actualización de stock por archivo')
                        updated += 1
                        updated_items.append({
                            'code': code,
                            'name': prod.name,
                            'old_stock': old_stock,
                            'stock': new_stock,
                        })
                    except Exception as e:
                        errors.append(f'Fila {idx+1}: {e}')
                        import_logger.error(f"Error procesando stock fila {idx+1}: {e}")

                import_logger.info(f"Conteo de stock finalizado - Usuario: {request.user.username}")
                import_logger.info(f"Resultados - Actualizados: {updated}, No encontrados: {len(not_found_items)}, Errores: {len(errors)}")

                ctx = {
                    'result': True,
                    'entity_type': 'stock',
                    'created': 0,
                    'updated': updated,
                    'errors': errors,
                    'updated_items': updated_items,
                    'not_found_items': not_found_items,
                    'stock_mode': stock_mode,
                }
                for k in ('import_cols', 'import_df'):
                    request.session.pop(k, None)
                return self.render_to_response(ctx)

            # --- Importar productos (default) ---
            # Mapeo desde POST
            map_name = request.POST.get('map_name')
            map_code = request.POST.get('map_code')
            map_cat = request.POST.get('map_cat')
            map_pvp = request.POST.get('map_pvp')
            map_iva = request.POST.get('map_iva_rate')
            map_pvp_final = request.POST.get('map_pvp_final')
            map_unit = request.POST.get('map_unit')
            map_stock = request.POST.get('map_stock')
            map_company = request.POST.get('map_company')
            map_supplier = request.POST.get('map_supplier')
            map_codigo_proveedor = request.POST.get('map_codigo_proveedor')
            map_margin = request.POST.get('map_margin')
            map_cost_price = request.POST.get('map_cost_price')
            map_freight_percentage = request.POST.get('map_freight_percentage')
            map_brand = request.POST.get('map_brand')
            map_supplier_discount = request.POST.get('map_supplier_discount')
            map_external_code = request.POST.get('map_external_code')

            import_logger.info(f"Mapeo de columnas - name: {map_name}, code: {map_code}, cat: {map_cat}, pvp: {map_pvp}, stock: {map_stock}")

            # Validar que los campos mínimos estén mapeados
            missing_fields = []
            # El código ya no es obligatorio ya que se puede generar automáticamente
            if not map_name:
                missing_fields.append("Nombre")
            if not map_pvp:
                missing_fields.append("Precio")
                
            if missing_fields:
                import_logger.error(f"Campos obligatorios no mapeados: {', '.join(missing_fields)}")
                messages.error(request, f'Debe mapear los campos obligatorios: {", ".join(missing_fields)}')
                return self.get(request, *args, **kwargs)
            active_cid = get_active_company_id(request)
            # Asegurar que active_cid no sea None para categorías
            if not active_cid and hasattr(request.user, 'company_id') and request.user.company_id:
                active_cid = request.user.company_id
            created, updated = 0, 0
            errors = []
            unit_choices = dict(Product.UNIT_CHOICES)

            # Pre-cargar productos existentes por código para evitar duplicados y reducir queries
            codes_in_file = set()
            for _, row in df.iterrows():
                val = row.get(map_code)
                if pd.isna(val):
                    continue
                code_val = str(val).strip()
                if code_val:
                    codes_in_file.add(code_val)

            existing_products = Product.objects.filter(code__in=codes_in_file)
            products_by_code = {p.code: p for p in existing_products}

            # Pre-cargar productos existentes por nombre para evitar violacion de unique
            names_in_file = set()
            for _, row in df.iterrows():
                raw_n = row.get(map_name)
                if pd.isna(raw_n):
                    continue
                n = str(raw_n).strip()
                if n:
                    names_in_file.add(n)
            existing_by_name = Product.objects.filter(name__in=names_in_file)
            products_by_name = {p.name: p for p in existing_by_name}
            
            # Función para generar código automático si está vacío
            def generate_auto_code(name, company_id=None):
                """Genera código automático basado en el nombre y empresa"""
                import re
                # Limpiar el nombre: remover caracteres especiales y espacios
                clean_name = re.sub(r'[^a-zA-Z0-9]', '', str(name).upper())
                # Tomar primeras 6 letras del nombre limpio
                prefix = clean_name[:6] if clean_name else 'PROD'
                
                # Buscar el próximo número correlativo para este prefijo
                base_query = Product.objects.filter(code__startswith=prefix)
                if company_id:
                    base_query = base_query.filter(company_id=company_id)
                
                # Encontrar el mayor número existente para este prefijo
                existing_codes = base_query.values_list('code', flat=True)
                max_num = 0
                for code in existing_codes:
                    try:
                        # Extraer número del código (formato: PREFIX001)
                        suffix = code[len(prefix):]
                        if suffix.isdigit():
                            num = int(suffix)
                            if num > max_num:
                                max_num = num
                    except:
                        continue
                
                # Generar nuevo código con 3 dígitos
                new_num = max_num + 1
                return f"{prefix}{new_num:03d}"

            # Pre-cargar proveedores por nombre para evitar queries repetidas
            supplier_names = set()
            if map_supplier:
                for _, row in df.iterrows():
                    if pd.isna(row.get(map_supplier)):
                        continue
                    sname = str(row[map_supplier]).strip()
                    if sname:
                        supplier_names.add(sname)
            existing_suppliers = Supplier.objects.filter(name__in=supplier_names)
            if active_cid:
                existing_suppliers = existing_suppliers.filter(company_id=active_cid)
            suppliers_by_name = {s.name: s for s in existing_suppliers}

            # Listas para tracking de items creados y actualizados
            created_items = []
            updated_items = []

            # Pre-cargar categorías por nombre y empresa
            # El modelo Category guarda name en mayúsculas, por eso buscamos con upper()
            cat_names = set()
            if map_cat:
                for _, row in df.iterrows():
                    if pd.isna(row.get(map_cat)):
                        continue
                    cname = str(row[map_cat]).strip()
                    if cname:
                        cat_names.add(cname.upper())
            
            # Buscar categorías existentes por nombre (mayúsculas) y empresa activa
            existing_cats = Category.objects.filter(name__in=cat_names)
            if active_cid:
                existing_cats = existing_cats.filter(company_id=active_cid)
            cats_by_name = {}
            for c in existing_cats:
                cats_by_name[c.name] = c

            for idx, row in df.iterrows():
                try:
                    # Saltar filas completamente vacías (basura al final del Excel)
                    if row.isna().all():
                        continue

                    # Saltar filas sin nombre (filas basura con algunos campos pero sin nombre)
                    raw_name_check = row.get(map_name)
                    if pd.isna(raw_name_check) or str(raw_name_check).strip() == '':
                        continue

                    # Código: si está vacío, generar automático; si tiene valor, limpiar .0
                    raw_code = row.get(map_code)
                    code = None
                    
                    if pd.isna(raw_code) or str(raw_code).strip() == '':
                        # Generar código automático usando el nombre
                        raw_name_for_code = row.get(map_name)
                        name_for_code = str(raw_name_for_code).strip() if not pd.isna(raw_name_for_code) else ''
                        if not name_for_code:
                            errors.append(f'Fila {idx+1}: Nombre vacío (necesario para generar código automático).')
                            continue
                        code = generate_auto_code(name_for_code, active_cid)
                        import_logger.info(f"Fila {idx+1}: Código generado automáticamente: {code}")
                    else:
                        # Limpiar el código: convertir a string y remover .0 si es numérico
                        code = str(raw_code).strip()
                        # Si termina en .0, removerlo (ej: "123.0" -> "123")
                        if code.endswith('.0'):
                            code = code[:-2]
                        # Asegurar que no tenga decimales
                        if '.' in code:
                            parts = code.split('.')
                            if len(parts) == 2 and parts[1] == '0':
                                code = parts[0]

                    # Nombre obligatorio
                    raw_name = row.get(map_name)
                    name = str(raw_name).strip() if not pd.isna(raw_name) else ''
                    if not name:
                        errors.append(f'Fila {idx+1}: Nombre vacío.')
                        continue

                    # Precio obligatorio
                    raw_pvp = row.get(map_pvp)
                    if pd.isna(raw_pvp):
                        errors.append(f'Fila {idx+1}: Precio vacío.')
                        continue
                    pvp = parse_number(raw_pvp)
                    if pvp is None:
                        errors.append(f'Fila {idx+1}: Precio no numérico ({raw_pvp}).')
                        continue

                    # Stock opcional (default 0)
                    stock = 0
                    if map_stock and not pd.isna(row.get(map_stock)):
                        parsed_stock = parse_number(row.get(map_stock))
                        if parsed_stock is not None:
                            stock = parsed_stock

                    # Campos opcionales
                    iva_rate = 0  # Default: 0 (exento / no gravado)
                    if map_iva and not pd.isna(row.get(map_iva)):
                        iva_val = row.get(map_iva)
                        if iva_val is not None and iva_val != '':
                            # Intentar parsear como número primero
                            try:
                                # Remover signos % y convertir a string
                                iva_str = str(iva_val).replace('%', '').replace(',', '.').strip()
                                # Si es un número válido
                                if iva_str.replace('.', '', 1).isdigit():
                                    iva_num = float(iva_str)
                                    # Si es mayor a 1, asumir que es porcentaje (21 -> 0.21)
                                    if iva_num > 1:
                                        iva_rate = iva_num / 100
                                    else:
                                        iva_rate = iva_num
                                else:
                                    # No es número, intentar mapear texto
                                    iva_text = iva_str.lower()
                                    iva_map = {
                                        'exento': 0, 'exenta': 0, 'no gravado': 0, 'no gravada': 0,
                                        '0': 0, '0%': 0,
                                        '21': 0.21, '21%': 0.21, '21.0': 0.21, '21.0%': 0.21,
                                        '10.5': 0.105, '10.5%': 0.105, '10.50': 0.105, '10.50%': 0.105,
                                        '27': 0.27, '27%': 0.27, '27.0': 0.27, '27.0%': 0.27,
                                        'iva 21': 0.21, 'iva 10.5': 0.105, 'iva 27': 0.27,
                                        'responsable inscripto': 0.21, 'ri': 0.21,
                                        'monotributista': 0.105, 'm': 0.105
                                    }
                                    iva_rate = iva_map.get(iva_text, 0)  # Default 0 si no se reconoce
                            except Exception:
                                # Si falla todo, default 0
                                iva_rate = 0

                    pvp_final = None
                    if map_pvp_final and not pd.isna(row.get(map_pvp_final)):
                        pvp_final = parse_number(row.get(map_pvp_final))
                        if pvp_final is None:
                            errors.append(f'Fila {idx+1}: Precio final no numérico ({row.get(map_pvp_final)}), se ignora.')

                    unit = 'unit'
                    if map_unit and not pd.isna(row.get(map_unit)):
                        unit_val = str(row.get(map_unit)).strip().lower()
                        unit = unit_val if unit_val in unit_choices else 'unit'

                    cat = None
                    if map_cat and not pd.isna(row.get(map_cat)):
                        cat_name = str(row.get(map_cat)).strip()
                        if cat_name:
                            # El modelo Category guarda name en mayúsculas
                            cat_name_upper = cat_name.upper()
                            cat = cats_by_name.get(cat_name_upper) or cats_by_name.get(cat_name)
                            if not cat:
                                # Crear categoría con empresa activa
                                cat, created_cat = Category.objects.get_or_create(
                                    name__iexact=cat_name,
                                    company_id=active_cid,
                                    defaults={'name': cat_name_upper}
                                )
                                cats_by_name[cat_name_upper] = cat
                                cats_by_name[cat_name] = cat

                    comp_name = None
                    if map_company and not pd.isna(row.get(map_company)):
                        comp_name = str(row.get(map_company)).strip()

                    # Resolver empresa: por nombre en archivo, o empresa del usuario logueado
                    company_id = None
                    if comp_name:
                        comp = Company.objects.filter(name__iexact=comp_name).first()
                        if comp:
                            company_id = comp.id
                    else:
                        # Si no hay empresa en el archivo, usar la empresa del usuario logueado
                        if active_cid:
                            company_id = active_cid
                        elif hasattr(request.user, 'company') and request.user.company:
                            company_id = request.user.company.id
                        # Si no pertenece a ninguna, company_id queda None (vacio)

                    # Proveedor (opcional): buscar por nombre, si no existe se ignora
                    supplier_obj = None
                    if map_supplier and not pd.isna(row.get(map_supplier)):
                        sup_name = str(row[map_supplier]).strip()
                        if sup_name:
                            # Buscar por nombre primero
                            supplier_obj = suppliers_by_name.get(sup_name)
                            if not supplier_obj:
                                supplier_obj = Supplier.objects.filter(name__iexact=sup_name).first()
                                if supplier_obj:
                                    suppliers_by_name[sup_name] = supplier_obj

                    # Código de proveedor (opcional)
                    codigo_prov = None
                    if map_codigo_proveedor and not pd.isna(row.get(map_codigo_proveedor)):
                        raw_cod = str(row[map_codigo_proveedor]).strip()
                        if raw_cod:
                            # Limpiar .0 si es numérico (ej: "123.0" -> "123")
                            if raw_cod.endswith('.0'):
                                raw_cod = raw_cod[:-2]
                            if '.' in raw_cod:
                                parts = raw_cod.split('.')
                                if len(parts) == 2 and parts[1] == '0':
                                    raw_cod = parts[0]
                            codigo_prov = raw_cod

                    # Margen de ganancia (opcional, default 0)
                    margin_pct = 0
                    if map_margin and not pd.isna(row.get(map_margin)):
                        parsed_margin = parse_number(row.get(map_margin))
                        if parsed_margin is not None:
                            margin_pct = parsed_margin

                    # Precio de costo (opcional)
                    cost_price = None
                    if map_cost_price and not pd.isna(row.get(map_cost_price)):
                        cost_price = parse_number(row.get(map_cost_price))
                        if cost_price is None:
                            errors.append(f'Fila {idx+1}: Precio de costo no numérico ({row.get(map_cost_price)}), se ignora.')

                    # Flete (opcional, default 0)
                    freight_pct = 0
                    if map_freight_percentage and not pd.isna(row.get(map_freight_percentage)):
                        parsed_freight = parse_number(row.get(map_freight_percentage))
                        if parsed_freight is not None:
                            freight_pct = parsed_freight

                    # Marca (opcional): buscar o crear Category tipo brand
                    brand_obj = None
                    if map_brand and not pd.isna(row.get(map_brand)):
                        brand_name = str(row[map_brand]).strip()
                        if brand_name:
                            brand_obj = Category.objects.filter(name__iexact=brand_name, category_type='brand').first()
                            if not brand_obj:
                                brand_obj = Category.objects.create(
                                    name=brand_name.upper(),
                                    category_type='brand',
                                    company_id=company_id or active_cid,
                                )

                    # Descuento de proveedor (opcional, default 0)
                    supplier_discount_val = 0
                    if map_supplier_discount and not pd.isna(row.get(map_supplier_discount)):
                        parsed_sd = parse_number(row.get(map_supplier_discount))
                        if parsed_sd is not None:
                            supplier_discount_val = parsed_sd

                    # Código externo (opcional)
                    external_code_val = None
                    if map_external_code and not pd.isna(row.get(map_external_code)):
                        external_code_val = str(row[map_external_code]).strip() or None

                    # Upsert: primero por código, luego por nombre (unique constraint)
                    prod = products_by_code.get(code)
                    if prod is None and name:
                        prod = products_by_name.get(name)
                        if prod is None:
                            prod = Product.objects.filter(name=name).first()
                            if prod:
                                products_by_name[name] = prod
                    if prod is None:
                        # Fallback de categoría: buscar una de la empresa activa
                        fallback_cat = cat
                        if not fallback_cat:
                            if active_cid:
                                fallback_cat = Category.objects.filter(company_id=active_cid).first()
                            else:
                                fallback_cat = Category.objects.first()
                        prod = Product(
                            code=code,
                            name=name,
                            cat=fallback_cat,
                            pvp=pvp,
                            unit=unit,
                            stock=stock,
                            company_id=company_id,
                            synced_to_server=False,  # Marcar para sincronizar
                        )
                        if supplier_obj:
                            prod.supplier = supplier_obj
                        if codigo_prov:
                            prod.codigo_proveedor = codigo_prov
                        if brand_obj:
                            prod.brand = brand_obj
                        prod.supplier_discount = supplier_discount_val
                        if external_code_val:
                            prod.external_code = external_code_val
                        prod.margin_percentage = margin_pct
                        if cost_price is not None:
                            prod.cost_price = cost_price
                        if freight_pct:
                            prod.freight_percentage = freight_pct
                        if iva_rate is not None:
                            prod.iva_rate = iva_rate
                        # Solo asignar pvp_final si se proporcionó un valor
                        if pvp_final is not None:
                            prod.pvp_final = pvp_final
                        prod.save()
                        if prod.stock:
                            log_stock_movement(
                                prod, Decimal('0'), movement_type='import',
                                user=request.user,
                                ref='Importación de productos',
                                notes='Stock inicial por importación')
                        products_by_code[code] = prod
                        created += 1
                        created_items.append({
                            'code': code,
                            'name': name,
                            'pvp': pvp,
                            'stock': stock,
                            'cat': cat.name if cat else '-',
                            'iva': f"{iva_rate*100:.1f}%" if iva_rate else '0%',
                        })
                    else:
                        stock_antes_import = Decimal(str(prod.stock or 0))
                        if name:
                            prod.name = name
                        if cat:
                            prod.cat = cat
                        prod.pvp = pvp
                        if iva_rate is not None:
                            prod.iva_rate = iva_rate
                        # Solo actualizar pvp_final si se proporcionó un valor
                        if pvp_final is not None:
                            prod.pvp_final = pvp_final
                        prod.unit = unit
                        prod.stock = stock
                        if supplier_obj:
                            prod.supplier = supplier_obj
                        if codigo_prov:
                            prod.codigo_proveedor = codigo_prov
                        if brand_obj:
                            prod.brand = brand_obj
                        if supplier_discount_val:
                            prod.supplier_discount = supplier_discount_val
                        if external_code_val:
                            prod.external_code = external_code_val
                        prod.margin_percentage = margin_pct
                        if cost_price is not None:
                            prod.cost_price = cost_price
                        if freight_pct:
                            prod.freight_percentage = freight_pct
                        prod.stock_modified_locally = timezone.now()  # Marcar modificación de stock
                        if company_id:
                            prod.company_id = company_id
                        elif not prod.company_id and hasattr(request.user, 'company') and request.user.company:
                            # Si el producto no tiene empresa y el usuario sí, asignar la del usuario
                            prod.company_id = request.user.company.id
                            import_logger.info(f"Fila {idx+1}: Actualizando producto '{code}' con empresa del usuario {request.user.username} (ID: {request.user.company.id})")
                        prod.synced_to_server = False  # Marcar para sincronizar stock actualizado
                        prod.save()
                        if prod.stock != stock_antes_import:
                            log_stock_movement(
                                prod, stock_antes_import, movement_type='import',
                                user=request.user,
                                ref='Importación de productos',
                                notes='Stock actualizado por importación')
                        updated += 1
                        updated_items.append({
                            'code': code,
                            'name': name,
                            'pvp': pvp,
                            'stock': stock,
                            'cat': cat.name if cat else '-',
                            'iva': f"{iva_rate*100:.1f}%" if iva_rate else '0%',
                        })
                except Exception as e:
                    errors.append(f'Fila {idx+1}: {e}')
                    import_logger.error(f"Error procesando fila {idx+1}: {e}")
            
            # Registrar resultados finales en log
            import_logger.info(f"Importación finalizada - Usuario: {request.user.username}")
            import_logger.info(f"Resultados - Creados: {created}, Actualizados: {updated}, Errores: {len(errors)}")

            ctx = {
                'result': True,
                'created': created,
                'updated': updated,
                'errors': errors,
                'created_items': created_items,
                'updated_items': updated_items,
            }
            
            # Mensaje informativo sobre asignación de empresas
            if hasattr(request.user, 'company') and request.user.company:
                messages.info(request, f'Los productos sin empresa especificada se asignaron automáticamente a: {request.user.company.name}')
            
            # Sincronización automática en modo servidor
            if ServerSyncService.is_server_mode():
                try:
                    # Obtener empresas que tienen productos en esta importación
                    companies_with_products = set()
                    for _, row in df.iterrows():
                        comp_name = None
                        if map_company and not pd.isna(row.get(map_company)):
                            comp_name = str(row.get(map_company)).strip()
                        
                        if comp_name:
                            comp = Company.objects.filter(name__iexact=comp_name).first()
                            if comp:
                                companies_with_products.add(comp.id)
                        else:
                            # Usar empresa del usuario o activa
                            company_id = active_cid
                            if not company_id and hasattr(request.user, 'company') and request.user.company:
                                company_id = request.user.company.id
                            if company_id:
                                companies_with_products.add(company_id)
                    
                    # Sincronizar productos para cada empresa
                    sync_results = []
                    for company_id in companies_with_products:
                        success, message = ServerSyncService.sync_products_for_company(company_id)
                        sync_results.append(f"Empresa {company_id}: {message}")
                    
                    if sync_results:
                        sync_message = "Sincronización con servidor: " + "; ".join(sync_results)
                        messages.info(request, sync_message)
                        import_logger.info(f"Sincronización completada: {sync_message}")
                
                except Exception as e:
                    error_msg = f"Error en sincronización automática: {e}"
                    messages.warning(request, error_msg)
                    import_logger.error(error_msg)
            
            ctx = {
                'result': True,
                'created': created,
                'updated': updated,
                'errors': errors,
            }
            # Limpiar sesión
            for k in ('import_cols', 'import_df'):
                request.session.pop(k, None)
            return self.render_to_response(ctx)

    def import_from_server(self, request):
        """Importar datos desde el servidor remoto según el tipo de entidad"""
        entity_type = request.POST.get('entity_type', 'product')
        
        if entity_type == 'product':
            return self.import_products_from_server(request)
        elif entity_type == 'client':
            return self.import_clients_from_server(request)
        elif entity_type == 'supplier':
            return self.import_suppliers_from_server(request)
        elif entity_type == 'category':
            return self.import_categories_from_server(request)
        else:
            return JsonResponse({
                'success': False,
                'message': f'Tipo de entidad no válido: {entity_type}'
            })

    def import_products_from_server(self, request):
        """Importar productos desde el servidor remoto usando sync_products_safe"""
        from django.core.management import call_command
        from core.erp.models import Product, Company
        import io
        import sys
        from contextlib import redirect_stdout
        
        try:
            # Obtener empresa del usuario
            user = request.user
            if not hasattr(user, 'company') or not user.company:
                return JsonResponse({
                    'success': False,
                    'message': 'El usuario no tiene una empresa asignada'
                })
            
            company = user.company
            
            # Obtener conteo antes de sincronizar
            local_count_before = Product.objects.filter(company=company).count()
            
            # Ejecutar sync_products_safe con parámetro de empresa
            captured_output = io.StringIO()
            with redirect_stdout(captured_output):
                call_command("sync_products_safe", "--company-id", str(company.id))
            
            output = captured_output.getvalue()
            
            # Obtener conteo después de sincronizar
            local_count_after = Product.objects.filter(company=company).count()
            new_products = local_count_after - local_count_before
            
            # Obtener productos recién importados (con server_product_id)
            imported_products = Product.objects.filter(
                company=company,
                server_product_id__isnull=False
            ).values('id', 'name', 'code', 'pvp', 'stock', 'unit')
            
            products_list = []
            for product in imported_products:
                products_list.append({
                    'server_id': product['id'],
                    'name': product['name'],
                    'code': product['code'] or '',
                    'pvp': float(product['pvp']),
                    'stock': float(product['stock']),
                    'unit': product['unit']
                })
            
            return JsonResponse({
                'success': True,
                'items': products_list,
                'message': f'Sincronización completada para {company.name}. {new_products} productos nuevos importados.',
                'output': output,
                'stats': {
                    'before': local_count_before,
                    'after': local_count_after,
                    'new': new_products,
                    'company': company.name
                }
            })
            
        except Exception as e:
            # Log detallado del error
            import traceback
            error_details = f"Error: {str(e)}\nTipo: {type(e).__name__}\nTraceback: {traceback.format_exc()}"
            print(f"ERROR IMPORT PRODUCTS FROM SERVER: {error_details}")
            
            return JsonResponse({
                'success': False,
                'message': f'Error al sincronizar productos: {str(e)}',
                'error_type': type(e).__name__,
                'debug_info': error_details if settings.DEBUG else None
            })

    def import_clients_from_server(self, request):
        """Importar clientes desde el servidor remoto"""
        from django.core.management import call_command
        from core.erp.models import Client, Company
        import io
        from contextlib import redirect_stdout
        
        try:
            # Obtener empresa del usuario
            user = request.user
            if not hasattr(user, 'company') or not user.company:
                return JsonResponse({
                    'success': False,
                    'message': 'El usuario no tiene una empresa asignada'
                })
            
            company = user.company
            
            # Obtener conteo antes de sincronizar
            local_count_before = Client.objects.filter(company=company).count()
            
            # Ejecutar sincronización de clientes desde el servidor
            captured_output = io.StringIO()
            with redirect_stdout(captured_output):
                call_command("sync_clients_from_remote_to_local", "--company-id", str(company.id))
            
            output = captured_output.getvalue()
            
            # Obtener conteo después de sincronizar
            local_count_after = Client.objects.filter(company=company).count()
            new_clients = local_count_after - local_count_before
            
            # Obtener clientes importados
            imported_clients = Client.objects.filter(company=company).values(
                'id', 'names', 'surnames', 'dni', 'email', 'telefono', 'ciudad'
            )
            
            clients_list = []
            for client in imported_clients:
                clients_list.append({
                    'id': client['id'],
                    'names': client['names'],
                    'surnames': client['surnames'] or '',
                    'dni': client['dni'] or '',
                    'email': client['email'] or '',
                    'telefono': client['telefono'] or '',
                    'ciudad': client['ciudad'] or ''
                })
            
            return JsonResponse({
                'success': True,
                'items': clients_list,
                'message': f'Sincronización completada para {company.name}. {new_clients} clientes nuevos importados.',
                'output': output,
                'stats': {
                    'before': local_count_before,
                    'after': local_count_after,
                    'new': new_clients,
                    'company': company.name
                }
            })
            
        except Exception as e:
            import traceback
            error_details = f"Error: {str(e)}\nTipo: {type(e).__name__}\nTraceback: {traceback.format_exc()}"
            print(f"ERROR IMPORT CLIENTS FROM SERVER: {error_details}")
            
            return JsonResponse({
                'success': False,
                'message': f'Error al sincronizar clientes: {str(e)}',
                'error_type': type(e).__name__,
                'debug_info': error_details if settings.DEBUG else None
            })

    def import_suppliers_from_server(self, request):
        """Importar proveedores desde el servidor remoto"""
        from django.core.management import call_command
        from core.erp.models import Supplier, Company
        import io
        from contextlib import redirect_stdout
        
        try:
            # Obtener empresa del usuario
            user = request.user
            if not hasattr(user, 'company') or not user.company:
                return JsonResponse({
                    'success': False,
                    'message': 'El usuario no tiene una empresa asignada'
                })
            
            company = user.company
            
            # Obtener conteo antes de sincronizar
            local_count_before = Supplier.objects.filter(company=company).count()
            
            # Ejecutar sincronización de proveedores desde el servidor
            captured_output = io.StringIO()
            with redirect_stdout(captured_output):
                call_command("sync_suppliers_from_remote_to_local", "--company-id", str(company.id))
            
            output = captured_output.getvalue()
            
            # Obtener conteo después de sincronizar
            local_count_after = Supplier.objects.filter(company=company).count()
            new_suppliers = local_count_after - local_count_before
            
            # Obtener proveedores importados
            imported_suppliers = Supplier.objects.filter(company=company).values(
                'id', 'name', 'code', 'cuit', 'email', 'phone'
            )
            
            suppliers_list = []
            for supplier in imported_suppliers:
                suppliers_list.append({
                    'id': supplier['id'],
                    'name': supplier['name'],
                    'code': supplier['code'] or '',
                    'cuit': supplier['cuit'] or '',
                    'email': supplier['email'] or '',
                    'phone': supplier['phone'] or ''
                })
            
            return JsonResponse({
                'success': True,
                'items': suppliers_list,
                'message': f'Sincronización completada para {company.name}. {new_suppliers} proveedores nuevos importados.',
                'output': output,
                'stats': {
                    'before': local_count_before,
                    'after': local_count_after,
                    'new': new_suppliers,
                    'company': company.name
                }
            })
            
        except Exception as e:
            import traceback
            error_details = f"Error: {str(e)}\nTipo: {type(e).__name__}\nTraceback: {traceback.format_exc()}"
            print(f"ERROR IMPORT SUPPLIERS FROM SERVER: {error_details}")
            
            return JsonResponse({
                'success': False,
                'message': f'Error al sincronizar proveedores: {str(e)}',
                'error_type': type(e).__name__,
                'debug_info': error_details if settings.DEBUG else None
            })

    def import_categories_from_server(self, request):
        """Importar categorías/marcas desde el servidor remoto"""
        from django.core.management import call_command
        from core.erp.models import Category, Company
        import io
        from contextlib import redirect_stdout

        try:
            user = request.user
            if not hasattr(user, 'company') or not user.company:
                return JsonResponse({
                    'success': False,
                    'message': 'El usuario no tiene una empresa asignada'
                })

            company = user.company
            local_count_before = Category.objects.filter(company=company).count()

            # Sincronizar categorías desde el servidor
            captured_output = io.StringIO()
            with redirect_stdout(captured_output):
                call_command("sync_categories_from_remote_to_local", "--company-id", str(company.id))

            output = captured_output.getvalue()
            local_count_after = Category.objects.filter(company=company).count()
            new_cats = local_count_after - local_count_before

            imported_cats = Category.objects.filter(company=company).values(
                'id', 'name', 'category_type', 'external_code', 'desc'
            )

            cats_list = []
            for cat in imported_cats:
                cats_list.append({
                    'id': cat['id'],
                    'name': cat['name'],
                    'category_type': cat.get('category_type', 'category') or 'category',
                    'external_code': cat.get('external_code') or '',
                    'desc': cat.get('desc') or ''
                })

            return JsonResponse({
                'success': True,
                'items': cats_list,
                'message': f'Sincronización completada para {company.name}. {new_cats} categorías/marcas nuevas importadas.',
                'output': output,
                'stats': {
                    'before': local_count_before,
                    'after': local_count_after,
                    'new': new_cats,
                    'company': company.name
                }
            })

        except Exception as e:
            import traceback
            error_details = f"Error: {str(e)}\nTipo: {type(e).__name__}\nTraceback: {traceback.format_exc()}"
            print(f"ERROR IMPORT CATEGORIES FROM SERVER: {error_details}")

            return JsonResponse({
                'success': False,
                'message': f'Error al sincronizar categorías: {str(e)}',
                'error_type': type(e).__name__,
                'debug_info': error_details if settings.DEBUG else None
            })

    def clone_server_products(self, request):
        """Clonar productos seleccionados del servidor"""
        from django.db import connections, transaction
        from core.erp.models import Product, Category, Company
        import json
        
        try:
            data = json.loads(request.body)
            selected_products = data.get('products', [])
            
            if not selected_products:
                return JsonResponse({
                    'success': False,
                    'message': 'No se seleccionaron productos'
                })
            
            user = request.user
            company = user.company
            
            created_count = 0
            errors = []
            
            with transaction.atomic():
                for product_id in selected_products:
                    try:
                        # Obtener producto del servidor
                        with connections['remote'].cursor() as cursor:
                            cursor.execute("""
                                SELECT id, name, code, pvp, pvp_final, cost_price, unit, stock, 
                                       min_stock, iva_rate, cat_id, supplier_id,
                                       freight_percentage, margin_percentage, codigo_proveedor, descripcion, vat_code
                                FROM erp_product 
                                WHERE id = %s AND company_id = %s
                            """, [product_id, company.id])
                            server_product = cursor.fetchone()
                        
                        if not server_product:
                            errors.append(f'Producto ID {product_id} no encontrado en servidor')
                            continue
                        
                        # Obtener o crear categoría
                        cat = None
                        if server_product[10]:  # cat_id
                            cat, created = Category.objects.get_or_create(
                                id=server_product[10],
                                company=company,
                                defaults={'name': f'Categoría {server_product[10]}'}
                            )
                        
                        # Obtener proveedor local
                        local_supplier = None
                        if server_product[11]:  # supplier_id remoto
                            with connections['remote'].cursor() as cursor:
                                cursor.execute("""
                                    SELECT code, cuit, name
                                    FROM erp_supplier
                                    WHERE id = %s
                                """, [server_product[11]])
                                sup_row = cursor.fetchone()
                            if sup_row:
                                from core.erp.models import Supplier
                                sup_code, sup_cuit, sup_name = sup_row
                                if sup_code:
                                    local_supplier = Supplier.objects.filter(
                                        company_id=company.id, code=sup_code
                                    ).first()
                                if not local_supplier and sup_cuit:
                                    local_supplier = Supplier.objects.filter(
                                        company_id=company.id, cuit=sup_cuit
                                    ).first()
                                if not local_supplier and sup_name:
                                    local_supplier = Supplier.objects.filter(
                                        company_id=company.id, name=sup_name
                                    ).first()
                        
                        # Crear producto local
                        Product.objects.create(
                            company=company,
                            cat=cat,
                            supplier=local_supplier,
                            name=server_product[1],
                            code=server_product[2] or '',
                            pvp=server_product[3],
                            pvp_final=server_product[4],
                            cost_price=server_product[5] or 0,
                            freight_percentage=server_product[12] or 0,
                            margin_percentage=server_product[13] or 0,
                            iva_rate=server_product[9],
                            vat_code=server_product[16] or '5',
                            codigo_proveedor=server_product[14] or '',
                            descripcion=server_product[15] or '',
                            unit=server_product[6],
                            stock=server_product[7],
                            min_stock=server_product[8] or 5,
                            server_product_id=server_product[0],
                            synced_from_server=True,
                            synced_to_server=True,  # Marcar como sincronizado para no volver a subirlo
                            track_stock=True
                        )
                        
                        created_count += 1
                        
                    except Exception as e:
                        errors.append(f'Error al crear producto ID {product_id}: {str(e)}')
            
            return JsonResponse({
                'success': True,
                'created': created_count,
                'errors': errors,
                'message': f'Se importaron {created_count} productos correctamente'
            })
            
        except Exception as e:
            return JsonResponse({
                'success': False,
                'message': f'Error al importar productos: {str(e)}'
            })


class ProductDeleteView(LoginRequiredMixin, ValidatePermissionRequiredMixin, DeleteView):
    model = Product
    template_name = 'product/delete.html'
    success_url = reverse_lazy('erp:product_list')
    permission_required = 'erp.delete_product'
    url_redirect = success_url


    def dispatch(self, request, *args, **kwargs):
        self.object = self.get_object()
        if request.user.is_superuser:
            return super(LoginRequiredMixin, self).dispatch(request, *args, **kwargs)
        return super().dispatch(request, *args, **kwargs)

    def post(self, request, *args, **kwargs):
        data = {}
        try:
            self.object.delete()
        except Exception as e:
            data['error'] = str(e)
        return JsonResponse(data)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['title'] = 'Eliminación de un Producto'
        context['entity'] = 'Productos'
        context['list_url'] = reverse_lazy('erp:product_list')
        return context


class CategorySuggestView(LoginRequiredMixin, ValidatePermissionRequiredMixin, TemplateView):
    """Vista para sugerir y crear categorías automáticamente desde nombres de productos."""
    permission_required = 'erp.add_category'
    template_name = 'product/category_suggest.html'
    url_redirect = reverse_lazy('erp:product_list')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['title'] = 'Sugerir Categorías Automáticamente'
        context['entity'] = 'Categorías'
        context['list_url'] = reverse_lazy('erp:category_list')
        return context

    def post(self, request, *args, **kwargs):
        from core.erp.utils.category_suggester import suggest_categories
        from core.erp.models import Product, Category
        from core.erp.mixins import get_active_company_id
        import json

        action = request.POST.get('action', '')

        if action == 'analyze':
            # Analizar productos sin categoría o todos (según parámetro)
            active_cid = get_active_company_id(request)
            only_uncategorized = request.POST.get('only_uncategorized') == 'true'
            min_freq = int(request.POST.get('min_frequency', 3))

            qs = Product.objects.all()
            if active_cid:
                qs = qs.filter(company_id=active_cid)
            if only_uncategorized:
                qs = qs.filter(cat__isnull=True) | qs.filter(cat__name__iexact='SIN CATEGORIA') | qs.filter(cat__name__iexact='SIN CATEGORÍA')
            else:
                qs = qs.all()

            products = list(qs.only('id', 'name', 'cat_id'))
            result = suggest_categories(products, min_frequency=min_freq)

            # Adjuntar nombres de productos para previsualizar
            prod_map = {p.id: p.name for p in products}
            for sug in result['suggestions']:
                sug['product_names'] = [
                    {'id': pid, 'name': prod_map.get(pid, '?')}
                    for pid in sug['product_ids'][:10]  # solo primeros 10 para preview
                ]
                sug['product_ids'] = sug['product_ids']

            return JsonResponse(result)

        elif action == 'apply':
            # Crear categorías y asignar productos
            data = json.loads(request.POST.get('data', '[]'))
            active_cid = get_active_company_id(request)
            created = 0
            updated = 0
            errors = []

            for item in data:
                cat_name = item.get('category_name', '').strip().upper()
                product_ids = item.get('product_ids', [])
                if not cat_name or not product_ids:
                    continue

                # Buscar o crear categoría
                cat_qs = Category.objects.filter(name__iexact=cat_name)
                if active_cid:
                    cat_qs = cat_qs.filter(company_id=active_cid)
                cat = cat_qs.first()
                if not cat:
                    cat = Category.objects.create(
                        name=cat_name,
                        company_id=active_cid,
                    )
                    created += 1

                # Asignar productos
                prod_qs = Product.objects.filter(id__in=product_ids)
                if active_cid:
                    prod_qs = prod_qs.filter(company_id=active_cid)
                updated += prod_qs.update(cat=cat)

            return JsonResponse({
                'success': True,
                'categories_created': created,
                'products_updated': updated,
                'errors': errors,
            })

        return JsonResponse({'error': 'Acción no válida'}, status=400)


class StockMovementListView(ValidatePermissionRequiredMixin, LoginRequiredMixin, ListView):
    """Listado global de movimientos de stock (auditoría).

    Filtros por fecha, tipo de movimiento, usuario y producto. Permite
    responder preguntas como "qué ajustes manuales hizo X usuario".
    """
    model = StockMovement
    template_name = 'stock_movement/list.html'
    permission_required = 'erp.view_product'

    def get_queryset(self):
        return StockMovement.objects.none()

    def post(self, request, *args, **kwargs):
        try:
            action = request.POST.get('action')
            if action != 'searchdata':
                return JsonResponse({'error': 'Ha ocurrido un error'})

            qs = (StockMovement.objects
                  .select_related('product', 'user')
                  .order_by('-created_at'))

            active_cid = get_active_company_id(request)
            if active_cid:
                qs = qs.filter(company_id=active_cid)

            movement_type = (request.POST.get('movement_type') or '').strip()
            if movement_type:
                qs = qs.filter(movement_type=movement_type)

            user_id = (request.POST.get('user_id') or '').strip()
            if user_id.isdigit():
                qs = qs.filter(user_id=int(user_id))

            product_term = (request.POST.get('product') or '').strip()
            if product_term:
                from django.db.models import Q
                qs = qs.filter(
                    Q(product__name__icontains=product_term) |
                    Q(product__code__icontains=product_term) |
                    Q(product__external_code__icontains=product_term)
                )

            date_from = (request.POST.get('date_from') or '').strip()
            date_to = (request.POST.get('date_to') or '').strip()
            try:
                if date_from:
                    qs = qs.filter(created_at__date__gte=datetime.strptime(date_from, '%Y-%m-%d').date())
                if date_to:
                    qs = qs.filter(created_at__date__lte=datetime.strptime(date_to, '%Y-%m-%d').date())
            except ValueError:
                return JsonResponse({'error': 'Rango de fechas inválido'})

            data = [{
                'id': m.id,
                'fecha': timezone.localtime(m.created_at).strftime('%d/%m/%Y %H:%M'),
                'tipo': m.get_movement_type_display(),
                'movement_type': m.movement_type,
                'producto': m.product.name if m.product else '(producto eliminado)',
                'cantidad': float(m.quantity),
                'stock_before': float(m.stock_before),
                'stock_after': float(m.stock_after),
                'usuario': (m.user.get_full_name() or m.user.username) if m.user else '-',
                'ref': m.ref,
                'notes': m.notes,
            } for m in qs[:500]]
            return JsonResponse(data, safe=False)
        except Exception as e:
            return JsonResponse({'error': str(e)})

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['title'] = 'Movimientos de Stock'
        context['list_url'] = reverse_lazy('erp:stock_movement_list')
        context['entity'] = 'Movimientos'
        context['movement_types'] = StockMovement.MOVEMENT_TYPES
        users_qs = StockMovement.objects.filter(user__isnull=False)
        active_cid = get_active_company_id(self.request)
        if active_cid:
            users_qs = users_qs.filter(company_id=active_cid)
        context['movement_users'] = (
            users_qs
            .values_list('user_id', 'user__username', 'user__first_name', 'user__last_name')
            .distinct()
            .order_by('user__username')
        )
        return context


class ConsignmentBalanceView(ValidatePermissionRequiredMixin, LoginRequiredMixin, TemplateView):
    """Balance de consignaciones: deuda con cada dueño de mercadería.

    Convención: productos en categoría CONSIGNACION; `cost_price` = monto
    que se le debe al dueño al vender. El dueño se resuelve del proveedor
    (si no es el genérico 'CONSIGNACIONES y USADOS') o de
    `codigo_proveedor` (teléfono/nombre del dueño).
    """
    template_name = 'consignment/balance.html'
    permission_required = 'erp.manage_employee_accounts'

    @staticmethod
    def _norm(text):
        return ''.join(ch for ch in (text or '').upper() if ch.isalnum())

    # Claves genéricas que no identifican a un dueño (matchearian todo egreso)
    _GENERIC_OWNERS = {'CONSIGNACION', 'CONSIGNACIONES', 'CONSIGNACIONESYUSADOS',
                       'SINIDENTIFICAR'}

    @classmethod
    def _owner_of(cls, prod):
        sup = (prod.supplier.name or '').strip() if prod.supplier_id and prod.supplier else ''
        if sup and 'CONSIGN' not in cls._norm(sup):
            return sup
        cod = (prod.codigo_proveedor or '').strip()
        if cod and cls._norm(cod) not in cls._GENERIC_OWNERS:
            return cod.upper()
        return 'SIN IDENTIFICAR'

    def get_context_data(self, **kwargs):
        from collections import defaultdict
        from django.db.models import Sum
        from core.erp.models import DetSale, CashMovement

        context = super().get_context_data(**kwargs)
        context['title'] = 'Consignaciones — Balance'
        active_cid = get_active_company_id(self.request)

        from django.db.models import Q
        prods = (Product.objects
                 .filter(Q(cat__name__icontains='CONSIGN') |
                         Q(supplier__name__icontains='CONSIGN'))
                 .select_related('cat', 'supplier')
                 .order_by('name'))
        if active_cid:
            prods = prods.filter(company_id=active_cid)
        prods = list(prods)

        sold_qs = DetSale.objects.filter(prod__in=prods, sale__status='confirmed')
        if active_cid:
            sold_qs = sold_qs.filter(sale__company_id=active_cid)
        sold_map = {r['prod_id']: r['qty'] for r in
                    sold_qs.values('prod_id').annotate(qty=Sum('cant'))}

        owners = {}
        for p in prods:
            owner = self._owner_of(p)
            entry = owners.setdefault(owner, {
                'en_local': Decimal(0), 'vendido': Decimal(0),
                'items_local': [], 'items_vendidos': []})
            cost = p.cost_price or Decimal(0)
            stock = p.stock or Decimal(0)
            if stock:
                entry['en_local'] += stock * cost
                entry['items_local'].append({
                    'name': p.name, 'stock': stock,
                    'cost': cost, 'value': stock * cost})
            qty = sold_map.get(p.id)
            if qty:
                deuda = qty * cost
                entry['vendido'] += deuda
                entry['items_vendidos'].append({
                    'name': p.name, 'qty': qty, 'cost': cost, 'value': deuda})

        # Pagos registrados: egresos de caja marcados CONSIGNACION
        pays = CashMovement.objects.filter(
            movement_type='out', description__icontains='CONSIGN'
        ).select_related('cash_register').order_by('-created_at')
        if active_cid:
            pays = pays.filter(cash_register__company_id=active_cid)

        payments = []
        # Excluir claves genéricas (matchean todo) y preferir la más larga
        # (MARTIN SALTO LUTHIER antes que MARTIN SALTO)
        match_order = sorted(
            ((o, k) for o in owners
             for k in [self._norm(o)] if k and k not in self._GENERIC_OWNERS),
            key=lambda kv: -len(kv[1]))
        paid_by_owner = defaultdict(lambda: Decimal(0))
        for m in pays:
            desc = m.description or ''
            ndesc = self._norm(desc)
            manual = (m.consignment_owner or '').strip()
            # Asignación manual (movimiento vinculado desde el panel) tiene
            # prioridad sobre la detección por nombre en la descripción
            if manual:
                owner_hit = manual
            else:
                owner_hit = next((o for o, k in match_order if k in ndesc), None)
            if owner_hit:
                paid_by_owner[owner_hit] += m.amount
                if owner_hit not in owners:
                    owners[owner_hit] = {'en_local': Decimal(0), 'vendido': Decimal(0),
                                         'items_local': [], 'items_vendidos': []}
            payments.append({
                'id': m.id,
                'fecha': m.created_at, 'amount': m.amount,
                'description': desc,
                'owner': owner_hit or '— sin asignar —',
                'manual': manual,
                'effective': owner_hit or ''})

        rows = []
        total_local = total_vendido = total_pagado = Decimal(0)
        for owner, e in sorted(owners.items()):
            pagado = paid_by_owner.get(owner, Decimal(0))
            rows.append({
                'owner': owner,
                'en_local': e['en_local'],
                'vendido': e['vendido'],
                'pagado': pagado,
                'neto': e['vendido'] - pagado,
                'items_local': e['items_local'],
                'items_vendidos': e['items_vendidos']})
            total_local += e['en_local']
            total_vendido += e['vendido']
            total_pagado += pagado

        total_pays = sum((m.amount for m in pays), Decimal(0))
        context['rows'] = rows
        context['payments'] = payments
        context['total_local'] = total_local
        context['total_vendido'] = total_vendido
        context['total_pagado'] = total_pagado
        context['total_pays'] = total_pays
        context['total_neto'] = total_vendido - total_pays
        context['pagos_sin_asignar'] = total_pays - total_pagado
        context['owner_names'] = sorted(owners.keys())
        return context

    def post(self, request, *args, **kwargs):
        # Vincula un egreso de caja CONSIGNACION a un dueño en particular:
        # el movimiento #N queda asignado manualmente y pisa la detección
        # por nombre en la descripción.
        from django.shortcuts import redirect
        from core.erp.models import CashMovement
        if request.POST.get('action') == 'assign_payment':
            mid = request.POST.get('movement_id')
            owner = (request.POST.get('owner') or '').strip()[:150] or None
            qs = CashMovement.objects.filter(
                id=mid, movement_type='out', description__icontains='CONSIGN')
            cid = get_active_company_id(request)
            if cid:
                qs = qs.filter(cash_register__company_id=cid)
            mv = qs.first()
            if mv:
                mv.consignment_owner = owner
                mv.save(update_fields=['consignment_owner'])
        return redirect('erp:consignment_balance')
