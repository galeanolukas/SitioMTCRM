from datetime import date
from decimal import Decimal

from django.views.generic import ListView, CreateView, UpdateView, DetailView, DeleteView
from django.urls import reverse_lazy
from django.contrib.auth.mixins import LoginRequiredMixin
from django.utils import timezone
from django.db.models import Sum, Q, F
from django.db import transaction
from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect
from django.http import JsonResponse

from core.erp.mixins import ValidatePermissionRequiredMixin, get_active_company_id
from core.erp.models import CashRegister, CashMovement, Sale, Expense, EmployeeAccountSale
from core.erp.sync_utils import sync_cash_register_immediately
import logging

logger = logging.getLogger(__name__)


def sale_payment_parts(sale):
    """Desglosa el total de la venta por método de pago real.
    Las ventas combinadas se reparten según payment_details."""
    method = sale.payment_method
    if method == 'combined':
        parts = {}
        breakdown = sale.payment_details or []
        if isinstance(breakdown, dict):
            breakdown = breakdown.get('payments') or [
                {'method': m, 'amount': breakdown.get(m, 0)}
                for m in ('cash', 'card', 'transfer', 'mp', 'check')
                if breakdown.get(m)
            ]
        if isinstance(breakdown, list):
            for payment in breakdown:
                if isinstance(payment, dict):
                    m = payment.get('method', '')
                    amt = Decimal(str(payment.get('amount_final') or payment.get('amount', 0)))
                    parts[m] = parts.get(m, Decimal('0')) + amt
        return parts
    return {method: Decimal(str(sale.total))} if method else {}


def compute_sales_totals(company_id, start_date, end_date):
    """Totales de ventas CONFIRMADAS por método de pago real en el rango de fechas."""
    sales_qs = Sale.objects.filter(
        date_joined__date__range=(start_date, end_date),
        company_id=company_id,
        is_budget=False,
        status='confirmed',
    )
    totals = {}
    for s in sales_qs:
        for m, amt in sale_payment_parts(s).items():
            totals[m] = totals.get(m, Decimal('0')) + amt
    return totals


def discount_sale_from_closed_registers(sale):
    """Resta los montos de una venta anulada de las cajas cerradas cuyo cierre
    la había contabilizado. Las cajas abiertas no necesitan ajuste: sus totales
    se calculan en vivo y ya excluyen ventas canceladas."""
    from core.erp.sync_utils import sync_cash_register_immediately
    sale_date = timezone.localtime(sale.date_joined).date()
    reg_field = {'cash': 'cash_sales', 'card': 'card_sales',
                 'transfer': 'transfer_sales', 'mp': 'mp_sales'}
    regs = CashRegister.objects.filter(
        company_id=sale.company_id, is_closed=True, date__lte=sale_date
    ).order_by('date')
    for reg in regs:
        # La caja cierra cuando se abre la siguiente; el snapshot incluyó la
        # venta si ocurrió antes de ese cierre dentro del rango de fechas.
        nxt = CashRegister.objects.filter(
            company_id=sale.company_id, date__gt=reg.date
        ).order_by('date').first()
        close_time = nxt.created_at if nxt else reg.updated_at
        if sale.date_joined > close_time:
            continue
        if sale_date > timezone.localtime(close_time).date():
            continue
        # Guardia: las cajas viejas se migraron en masa y su created_at no es la
        # apertura real; una sesión real no supera unos pocos días. Si el cierre
        # calculado queda muy lejos de la venta, no es la caja que la contabilizó.
        if (timezone.localtime(close_time).date() - sale_date).days > 5:
            continue
        parts = sale_payment_parts(sale)
        touched = False
        for m, field in reg_field.items():
            amt = parts.get(m)
            if amt:
                setattr(reg, field, (getattr(reg, field) or Decimal('0')) - amt)
                touched = True
        if touched:
            reg.is_synced = False
            reg.save(update_fields=list(reg_field.values()) + ['is_synced'])
            try:
                sync_cash_register_immediately(reg.id)
            except Exception as sync_e:
                logger.warning(f'Error al sincronizar caja {reg.id} tras anular venta: {sync_e}')


class CashRegisterListView(LoginRequiredMixin, ValidatePermissionRequiredMixin, ListView):
    model = CashRegister
    template_name = 'cash_register/list.html'
    permission_required = 'erp.view_cash_register'
    paginate_by = 10
    
    def get_queryset(self):
        # Determinar empresa activa igual que en la creación de caja
        active_cid = get_active_company_id(self.request)

        qs = CashRegister.objects.select_related('user', 'company').all()
        if active_cid:
            qs = qs.filter(company_id=active_cid)
        return qs.order_by('-date', '-created_at')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        qs = context.get('object_list') or []

        # Calcular totales en vivo para todas las cajas (abiertas y cerradas)
        current_date = timezone.localdate()
        active_cid = get_active_company_id(self.request)

        for cr in qs:
            # Una sola query con agregación condicional en vez de 4 separadas
            if cr.is_closed:
                sales_filter = {'date_joined__date': cr.date}
                expenses_filter = {'date': cr.date}
            else:
                # Caja abierta: acumular ventas/gastos desde la apertura hasta hoy
                sales_filter = {'date_joined__date__range': (cr.date, current_date)}
                expenses_filter = {'date__range': (cr.date, current_date)}
                cr.days_open = max((current_date - cr.date).days, 0)

            sales_agg = Sale.objects.filter(
                company_id=cr.company_id,
                is_budget=False,
                status='confirmed',
                **sales_filter,
            ).aggregate(
                live_cash=Sum('total', filter=Q(payment_method='cash')),
                live_card=Sum('total', filter=Q(payment_method='card')),
                live_transfer=Sum('total', filter=Q(payment_method='transfer')),
                live_mp=Sum('total', filter=Q(payment_method='mp')),
            )

            live_cash = sales_agg['live_cash'] or 0
            live_card = sales_agg['live_card'] or 0
            live_transfer = sales_agg['live_transfer'] or 0
            live_mp = sales_agg['live_mp'] or 0
            live_total_sales = live_cash + live_card + live_transfer + live_mp

            # Una sola query para gastos por método de pago
            expenses_agg = Expense.objects.filter(
                company_id=cr.company_id,
                is_active=True,
                **expenses_filter,
            ).aggregate(
                live_cash_exp=Sum('amount', filter=Q(payment_method='efectivo')),
                live_transfer_exp=Sum('amount', filter=Q(payment_method='transferencia')),
                live_mp_exp=Sum('amount', filter=Q(payment_method='mercadopago')),
                live_card_exp=Sum('amount', filter=Q(payment_method='tarjeta')),
                live_cheque_exp=Sum('amount', filter=Q(payment_method='cheque')),
                live_other_exp=Sum('amount', filter=Q(payment_method='otro')),
            )

            live_cash_expenses = expenses_agg['live_cash_exp'] or 0
            live_transfer_expenses = expenses_agg['live_transfer_exp'] or 0
            live_mp_expenses = expenses_agg['live_mp_exp'] or 0
            live_card_expenses = expenses_agg['live_card_exp'] or 0
            live_cheque_expenses = expenses_agg['live_cheque_exp'] or 0
            live_other_expenses = expenses_agg['live_other_exp'] or 0
            live_total_expenses = live_cash_expenses + live_transfer_expenses + live_mp_expenses + live_card_expenses + live_cheque_expenses + live_other_expenses

            # Asignar valores como atributos dinámicos (sin guardar en BD)
            cr.live_expenses = live_cash_expenses
            cr.live_cash_sales = live_cash
            cr.live_card_sales = live_card
            cr.live_transfer_sales = live_transfer
            cr.live_mp_sales = live_mp
            cr.live_total_sales = live_total_sales
            cr.live_cash_expenses = live_cash_expenses
            cr.live_transfer_expenses = live_transfer_expenses
            cr.live_mp_expenses = live_mp_expenses
            cr.live_card_expenses = live_card_expenses
            cr.live_cheque_expenses = live_cheque_expenses
            cr.live_other_expenses = live_other_expenses
            cr.live_total_expenses = live_total_expenses

        # Cajas abiertas de la empresa: advertencia y bloqueo de nueva apertura
        open_qs = CashRegister.objects.select_related('user').filter(is_closed=False)
        if active_cid:
            open_qs = open_qs.filter(company_id=active_cid)
        open_registers = list(open_qs.order_by('date', 'created_at'))
        for reg in open_registers:
            reg.days_open = max((current_date - reg.date).days, 0)
        context['open_registers'] = open_registers
        context['user_has_open_register'] = any(
            reg.user_id == self.request.user.id for reg in open_registers
        )

        context['title'] = 'Cierres de Caja'
        context['create_url'] = reverse_lazy('erp:cash_register_create')
        context['list_url'] = reverse_lazy('erp:cash_register_list')
        context['entity'] = 'Cierres de Caja'
        return context


class CashRegisterCreateView(LoginRequiredMixin, ValidatePermissionRequiredMixin, CreateView):
    model = CashRegister
    template_name = 'cash_register/create.html'
    fields = ['opening_balance', 'notes']
    success_url = reverse_lazy('erp:cash_register_list')
    permission_required = 'erp.add_cashregister'

    def _assign_company_and_user(self, obj):
        """Asigna company_id y user al objeto de caja usando la lógica de empresa activa."""
        active_cid = get_active_company_id(self.request)

        if not active_cid:
            raise ValueError('No hay una empresa activa asignada')

        obj.company_id = active_cid
        obj.user = self.request.user

    @transaction.atomic
    def post(self, request, *args, **kwargs):
        data = {}
        try:
            action = request.POST.get('action')
            if action == 'add':
                form = self.get_form()
                if form.is_valid():
                    cash_register = form.save(commit=False)
                    self._assign_company_and_user(cash_register)

                    # Verificar si el usuario ya tiene una caja abierta (en cualquier fecha)
                    today_local = timezone.localdate()
                    existing = CashRegister.objects.filter(
                        company=cash_register.company,
                        user=cash_register.user,
                        is_closed=False
                    ).first()

                    if existing:
                        data['error'] = f'Ya existe una caja abierta para {existing.user.get_full_name() or existing.user.username} con fecha {existing.date.strftime("%d/%m/%Y")}. Debe cerrarla antes de abrir una nueva.'
                    elif CashRegister.objects.filter(
                        company=cash_register.company,
                        date=today_local,
                    ).exists():
                        data['error'] = f'Ya existe una caja registrada con fecha {today_local.strftime("%d/%m/%Y")}. Una segunda caja en la misma fecha sumaría dos veces las ventas y los gastos del día.'
                    else:
                        # Establecer la fecha local del sistema, no UTC
                        cash_register.date = today_local
                        cash_register.save()
                        messages.success(request, 'Caja abierta correctamente')
                        data['success'] = True
                        # Sincronizar inmediatamente con el servidor remoto
                        try:
                            sync_cash_register_immediately(cash_register.id)
                        except Exception as sync_e:
                            logger.warning(f'Error al sincronizar caja recién creada: {sync_e}')
                else:
                    data['error'] = form.errors
            else:
                data['error'] = 'No ha ingresado a ninguna opción'
        except ValueError as e:
            # Empresa no asignada
            data['error'] = str(e)
        except Exception as e:
            data['error'] = str(e)
        return JsonResponse(data)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['title'] = 'Apertura de Caja'
        context['action'] = 'add'
        context['list_url'] = reverse_lazy('erp:cash_register_list')
        return context


class CashRegisterCloseView(LoginRequiredMixin, ValidatePermissionRequiredMixin, UpdateView):
    model = CashRegister
    template_name = 'cash_register/close.html'
    fields = ['closing_balance', 'notes']
    success_url = reverse_lazy('erp:cash_register_list')
    permission_required = 'erp.close_cash_register'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        cash_register = self.object

        # Totales "en vivo" para la fecha y empresa de esta caja (sin presupuestos)
        if cash_register.is_closed:
            sales_qs = Sale.objects.filter(
                date_joined__date=cash_register.date,
                company_id=cash_register.company_id,
                is_budget=False,
                status='confirmed',
            )
        else:
            # Caja abierta: acumular ventas desde la apertura hasta hoy
            sales_qs = Sale.objects.filter(
                date_joined__date__range=(cash_register.date, timezone.localdate()),
                company_id=cash_register.company_id,
                is_budget=False,
                status='confirmed',
            )

        dynamic_cash = sales_qs.filter(payment_method='cash').aggregate(total=Sum('total'))['total'] or 0
        dynamic_card = sales_qs.filter(payment_method='card').aggregate(total=Sum('total'))['total'] or 0
        dynamic_transfer = sales_qs.filter(payment_method='transfer').aggregate(total=Sum('total'))['total'] or 0
        dynamic_mp = sales_qs.filter(payment_method='mp').aggregate(total=Sum('total'))['total'] or 0
        dynamic_check = sales_qs.filter(payment_method='check').aggregate(total=Sum('total'))['total'] or 0
        dynamic_debt = sales_qs.filter(payment_method='debt').aggregate(total=Sum('total'))['total'] or 0

        # Desglosar ventas combinadas y sumar a los métodos individuales
        combined_sales = sales_qs.filter(payment_method='combined')
        for sale in combined_sales:
            if sale.payment_details:
                payment_breakdown = sale.payment_details
                # Normalizar a lista de tramos: puede venir como lista directa,
                # dict {'method_label':.., 'payments':[...]} (cobros de CC)
                # o dict de montos {'cash': x, 'mp': y}
                if isinstance(payment_breakdown, dict):
                    payment_breakdown = payment_breakdown.get('payments') or [
                        {'method': m, 'amount': payment_breakdown.get(m, 0)}
                        for m in ('cash', 'card', 'transfer', 'mp', 'check')
                        if payment_breakdown.get(m)
                    ]
                if isinstance(payment_breakdown, list):
                    for payment in payment_breakdown:
                        if isinstance(payment, dict):
                            method = payment.get('method', '')
                            amount = Decimal(str(payment.get('amount_final') or payment.get('amount', 0)))
                            if method == 'cash':
                                dynamic_cash += amount
                            elif method == 'card':
                                dynamic_card += amount
                            elif method == 'transfer':
                                dynamic_transfer += amount
                            elif method == 'mp':
                                dynamic_mp += amount
                            elif method == 'check':
                                dynamic_check += amount

        if cash_register.is_closed:
            expenses_qs = Expense.objects.filter(
                date=cash_register.date,
                company_id=cash_register.company_id,
                is_active=True,
            )
        else:
            # Caja abierta: acumular gastos desde la apertura hasta hoy
            expenses_qs = Expense.objects.filter(
                date__range=(cash_register.date, timezone.localdate()),
                company_id=cash_register.company_id,
                is_active=True,
            )
        dynamic_cash_expenses = expenses_qs.filter(payment_method='efectivo').aggregate(total=Sum('amount'))['total'] or 0
        dynamic_transfer_expenses = expenses_qs.filter(payment_method='transferencia').aggregate(total=Sum('amount'))['total'] or 0
        dynamic_mp_expenses = expenses_qs.filter(payment_method='mercadopago').aggregate(total=Sum('amount'))['total'] or 0
        dynamic_card_expenses = expenses_qs.filter(payment_method='tarjeta').aggregate(total=Sum('amount'))['total'] or 0
        dynamic_cheque_expenses = expenses_qs.filter(payment_method='cheque').aggregate(total=Sum('amount'))['total'] or 0
        dynamic_other_expenses = expenses_qs.filter(payment_method='otro').aggregate(total=Sum('amount'))['total'] or 0
        dynamic_total_expenses = dynamic_cash_expenses + dynamic_transfer_expenses + dynamic_mp_expenses + dynamic_card_expenses + dynamic_cheque_expenses + dynamic_other_expenses

        # Total = plata realmente cobrada (la deuda se muestra en su propio renglón)
        dynamic_total_sales = dynamic_cash + dynamic_card + dynamic_transfer + dynamic_mp + dynamic_check

        # Conteo de operaciones
        sales_count = sales_qs.count()
        expenses_count = expenses_qs.count()

        # Saldo esperado en caja solo para efectivo
        cash_movements = cash_register.movements.filter(payment_type='cash').aggregate(
            in_total=Sum('amount', filter=Q(movement_type='in')),
            out_total=Sum('amount', filter=Q(movement_type='out'))
        )
        dynamic_cash_movements_in = cash_movements['in_total'] or 0
        dynamic_cash_movements_out = cash_movements['out_total'] or 0
        dynamic_calculated_balance = (
            cash_register.opening_balance
            + dynamic_cash
            - dynamic_cash_expenses
            + dynamic_cash_movements_in
            - dynamic_cash_movements_out
        )

        context['movements'] = cash_register.movements.all()
        context['dynamic_cash_sales'] = dynamic_cash
        context['dynamic_card_sales'] = dynamic_card
        context['dynamic_transfer_sales'] = dynamic_transfer
        context['dynamic_mp_sales'] = dynamic_mp
        context['dynamic_check_sales'] = dynamic_check
        context['dynamic_debt_sales'] = dynamic_debt
        context['dynamic_cash_expenses'] = dynamic_cash_expenses
        context['dynamic_transfer_expenses'] = dynamic_transfer_expenses
        context['dynamic_mp_expenses'] = dynamic_mp_expenses
        context['dynamic_card_expenses'] = dynamic_card_expenses
        context['dynamic_cheque_expenses'] = dynamic_cheque_expenses
        context['dynamic_other_expenses'] = dynamic_other_expenses
        context['dynamic_total_expenses'] = dynamic_total_expenses
        context['dynamic_expenses'] = dynamic_cash_expenses
        context['dynamic_total_sales'] = dynamic_total_sales
        context['dynamic_calculated_balance'] = dynamic_calculated_balance
        context['sales_count'] = sales_count
        context['expenses_count'] = expenses_count
        context['title'] = 'Cierre de Caja'
        context['entity'] = 'Cierre de Caja'
        return context

    def form_valid(self, form):
        cash_register = self.get_object()
        
        # Usar la fecha de la caja, no la fecha actual
        cash_register_date = cash_register.date

        # Usar la empresa de la caja para consistencia con la vista de detalle
        company_id = cash_register.company_id

        # Totales de ventas CONFIRMADAS por forma de pago (las anuladas no cuentan;
        # las combinadas se desglosan en sus métodos componentes)
        sales_totals = compute_sales_totals(company_id, cash_register_date, timezone.localdate())
        cash_total = sales_totals.get('cash', 0)
        card_total = sales_totals.get('card', 0)
        transfer_total = sales_totals.get('transfer', 0)
        mp_total = sales_totals.get('mp', 0)
        check_total = sales_totals.get('check', 0)
        debt_total = sales_totals.get('debt', 0)

        # Calcular gastos por método de pago (si está abierta, desde la apertura hasta hoy)
        if cash_register.is_closed:
            expenses_qs = Expense.objects.filter(date=cash_register_date, company_id=company_id, is_active=True)
        else:
            expenses_qs = Expense.objects.filter(
                date__range=(cash_register_date, timezone.localdate()),
                company_id=company_id,
                is_active=True,
            )
        cash_expenses_total = expenses_qs.filter(payment_method='efectivo').aggregate(total=Sum('amount'))['total'] or 0
        transfer_expenses_total = expenses_qs.filter(payment_method='transferencia').aggregate(total=Sum('amount'))['total'] or 0
        mp_expenses_total = expenses_qs.filter(payment_method='mercadopago').aggregate(total=Sum('amount'))['total'] or 0
        card_expenses_total = expenses_qs.filter(payment_method='tarjeta').aggregate(total=Sum('amount'))['total'] or 0
        cheque_expenses_total = expenses_qs.filter(payment_method='cheque').aggregate(total=Sum('amount'))['total'] or 0
        other_expenses_total = expenses_qs.filter(payment_method='otro').aggregate(total=Sum('amount'))['total'] or 0
        expenses_total = cash_expenses_total + transfer_expenses_total + mp_expenses_total + card_expenses_total + cheque_expenses_total + other_expenses_total

        # Actualizar caja
        form.instance.cash_sales = cash_total
        form.instance.card_sales = card_total
        form.instance.transfer_sales = transfer_total
        form.instance.mp_sales = mp_total
        form.instance.expenses = expenses_total
        form.instance.cash_expenses = cash_expenses_total
        form.instance.transfer_expenses = transfer_expenses_total
        form.instance.mp_expenses = mp_expenses_total
        form.instance.card_expenses = card_expenses_total
        form.instance.cheque_expenses = cheque_expenses_total
        form.instance.other_expenses = other_expenses_total
        form.instance.is_closed = True
        # Resetear is_synced para forzar sincronización del cierre
        form.instance.is_synced = False
        
        # Debug: imprimir valores para verificar
        print(f"Cerrando caja ID {cash_register.id} - Fecha: {cash_register_date} - Empresa: {company_id}")
        print(f"Ventas efectivo: {cash_total}, tarjeta: {card_total}, transfer: {transfer_total}, MP: {mp_total}, cheque: {check_total}, deuda: {debt_total}")
        print(f"Gastos efectivo: {cash_expenses_total}, transfer: {transfer_expenses_total}, MP: {mp_expenses_total}, tarjeta: {card_expenses_total}, cheque: {cheque_expenses_total}, otro: {other_expenses_total}")
        print(f"Total gastos: {expenses_total}")
        cash_movements_total = cash_register.cash_movements_total
        print(f"Saldo calculado esperado (efectivo): {cash_register.opening_balance + cash_total - cash_expenses_total + cash_movements_total}")

        messages.success(self.request, 'Caja cerrada correctamente')
        
        # Disparar sincronización inmediata con el servidor
        try:
            result = super().form_valid(form)
            # Siempre sincronizar el cierre de caja, independientemente del entorno
            sync_cash_register_immediately(cash_register.id)
            return result
        except Exception as e:
            messages.error(self.request, f'Error al sincronizar cierre de caja: {e}')
            return super().form_valid(form)


class CashRegisterDetailView(LoginRequiredMixin, ValidatePermissionRequiredMixin, DetailView):
    model = CashRegister
    template_name = 'cash_register/detail.html'
    permission_required = 'erp.view_cash_register'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        cash_register = self.object

        # Para cajas abiertas, incluir ventas desde la fecha de apertura hasta ahora
        if cash_register.is_closed:
            # Si está cerrada, filtrar ventas solo del día de la caja
            sales_qs = Sale.objects.filter(
                date_joined__date=cash_register.date,
                company_id=cash_register.company_id,
                is_budget=False,
                status='confirmed',
            )
        else:
            # Si está abierta, acumular ventas desde la apertura hasta hoy (fecha local)
            sales_qs = Sale.objects.filter(
                date_joined__date__range=(cash_register.date, timezone.localdate()),
                company_id=cash_register.company_id,
                is_budget=False,
                status='confirmed',
            )

        # Ventas por métodos simples
        dynamic_cash = sales_qs.filter(payment_method='cash').aggregate(total=Sum('total'))['total'] or 0
        dynamic_card = sales_qs.filter(payment_method='card').aggregate(total=Sum('total'))['total'] or 0
        dynamic_transfer = sales_qs.filter(payment_method='transfer').aggregate(total=Sum('total'))['total'] or 0
        dynamic_mp = sales_qs.filter(payment_method='mp').aggregate(total=Sum('total'))['total'] or 0
        dynamic_check = sales_qs.filter(payment_method='check').aggregate(total=Sum('total'))['total'] or 0

        # Desglosar ventas combinadas y sumar a los métodos individuales
        combined_sales = sales_qs.filter(payment_method='combined')
        for sale in combined_sales:
            if sale.payment_details:
                payment_breakdown = sale.payment_details
                # Normalizar a lista de tramos: puede venir como lista directa,
                # dict {'method_label':.., 'payments':[...]} (cobros de CC)
                # o dict de montos {'cash': x, 'mp': y}
                if isinstance(payment_breakdown, dict):
                    payment_breakdown = payment_breakdown.get('payments') or [
                        {'method': m, 'amount': payment_breakdown.get(m, 0)}
                        for m in ('cash', 'card', 'transfer', 'mp', 'check')
                        if payment_breakdown.get(m)
                    ]
                if isinstance(payment_breakdown, list):
                    for payment in payment_breakdown:
                        if isinstance(payment, dict):
                            method = payment.get('method', '')
                            amount = Decimal(str(payment.get('amount_final') or payment.get('amount', 0)))
                            if method == 'cash':
                                dynamic_cash += amount
                            elif method == 'card':
                                dynamic_card += amount
                            elif method == 'transfer':
                                dynamic_transfer += amount
                            elif method == 'mp':
                                dynamic_mp += amount
                            elif method == 'check':
                                dynamic_check += amount

        # Para cajas abiertas, incluir gastos desde la fecha de apertura hasta ahora
        if cash_register.is_closed:
            # Si está cerrada, filtrar gastos solo del día de la caja
            expenses_qs = Expense.objects.filter(
                date=cash_register.date,
                company_id=cash_register.company_id,
                is_active=True,
            )
        else:
            # Si está abierta, acumular gastos desde la apertura hasta hoy (fecha local)
            expenses_qs = Expense.objects.filter(
                date__range=(cash_register.date, timezone.localdate()),
                company_id=cash_register.company_id,
                is_active=True,
            )
        dynamic_cash_expenses = expenses_qs.filter(payment_method='efectivo').aggregate(total=Sum('amount'))['total'] or 0
        dynamic_transfer_expenses = expenses_qs.filter(payment_method='transferencia').aggregate(total=Sum('amount'))['total'] or 0
        dynamic_mp_expenses = expenses_qs.filter(payment_method='mercadopago').aggregate(total=Sum('amount'))['total'] or 0
        dynamic_card_expenses = expenses_qs.filter(payment_method='tarjeta').aggregate(total=Sum('amount'))['total'] or 0
        dynamic_cheque_expenses = expenses_qs.filter(payment_method='cheque').aggregate(total=Sum('amount'))['total'] or 0
        dynamic_other_expenses = expenses_qs.filter(payment_method='otro').aggregate(total=Sum('amount'))['total'] or 0
        dynamic_total_expenses = dynamic_cash_expenses + dynamic_transfer_expenses + dynamic_mp_expenses + dynamic_card_expenses + dynamic_cheque_expenses + dynamic_other_expenses

        dynamic_total_sales = dynamic_cash + dynamic_card + dynamic_transfer + dynamic_mp + dynamic_check

        # Cobros de cuentas corrientes del período: desglose informativo.
        # La plata ya está incluida en las columnas de método de pago de arriba
        # (ventas de cobro creadas al pagar el fiado + ventas 'debt' actualizadas
        # al cobrarse). Sirve para cruzar con el reporte de ventas.
        cc_paid_sale_ids = EmployeeAccountSale.objects.filter(
            company_id=cash_register.company_id,
            is_paid=True,
            related_sale_id__isnull=False,
        ).values_list('related_sale_id', flat=True)
        cc_sales_qs = sales_qs.filter(status='confirmed').filter(
            Q(id__in=cc_paid_sale_ids) |
            Q(local_server_response__icontains='debt_origin_account')
        )
        context['cc_collections_total'] = cc_sales_qs.aggregate(t=Sum('total'))['t'] or 0
        context['cc_collections_count'] = cc_sales_qs.count()

        # Saldo esperado en caja solo para efectivo
        cash_movements = cash_register.movements.filter(payment_type='cash').aggregate(
            in_total=Sum('amount', filter=Q(movement_type='in')),
            out_total=Sum('amount', filter=Q(movement_type='out'))
        )
        dynamic_cash_movements_in = cash_movements['in_total'] or 0
        dynamic_cash_movements_out = cash_movements['out_total'] or 0
        dynamic_calculated_balance = (
            cash_register.opening_balance
            + dynamic_cash
            - dynamic_cash_expenses
            + dynamic_cash_movements_in
            - dynamic_cash_movements_out
        )

        context['movements'] = cash_register.movements.all()
        context['dynamic_cash_sales'] = dynamic_cash
        context['dynamic_card_sales'] = dynamic_card
        context['dynamic_transfer_sales'] = dynamic_transfer
        context['dynamic_mp_sales'] = dynamic_mp
        context['dynamic_check_sales'] = dynamic_check
        context['dynamic_cash_expenses'] = dynamic_cash_expenses
        context['dynamic_transfer_expenses'] = dynamic_transfer_expenses
        context['dynamic_mp_expenses'] = dynamic_mp_expenses
        context['dynamic_card_expenses'] = dynamic_card_expenses
        context['dynamic_cheque_expenses'] = dynamic_cheque_expenses
        context['dynamic_other_expenses'] = dynamic_other_expenses
        context['dynamic_total_expenses'] = dynamic_total_expenses
        context['dynamic_expenses'] = dynamic_cash_expenses
        context['dynamic_total_sales'] = dynamic_total_sales
        context['dynamic_calculated_balance'] = dynamic_calculated_balance
        return context


class CashMovementCreateView(LoginRequiredMixin, ValidatePermissionRequiredMixin, CreateView):
    model = CashMovement
    fields = ['movement_type', 'amount', 'description', 'payment_type']
    permission_required = 'erp.add_cashmovement'

    def _is_ajax(self):
        return self.request.headers.get('x-requested-with') == 'XMLHttpRequest'

    def form_valid(self, form):
        cash_register = get_object_or_404(
            CashRegister,
            pk=self.kwargs['cash_register_id'],
            company=self.request.user.company
        )
        if cash_register.is_closed:
            if self._is_ajax():
                return JsonResponse({'success': False, 'error': 'La caja está cerrada'}, status=400)
            messages.error(self.request, 'No se pueden agregar movimientos a una caja cerrada')
            return redirect('erp:cash_register_detail', pk=cash_register.pk)
        form.instance.cash_register = cash_register
        form.instance.created_by = self.request.user
        self.object = form.save()
        # Sincronizar el movimiento con el servidor remoto
        try:
            sync_cash_register_immediately(cash_register.id)
        except Exception as sync_e:
            logger.warning(f'Error al sincronizar movimiento de caja: {sync_e}')
        if self._is_ajax():
            return JsonResponse({'success': True})
        messages.success(self.request, 'Movimiento registrado correctamente')
        return redirect('erp:cash_register_detail', pk=cash_register.pk)

    def form_invalid(self, form):
        if self._is_ajax():
            return JsonResponse({'success': False, 'errors': form.errors.get_json_data()}, status=400)
        return super().form_invalid(form)

    def get_success_url(self):
        return reverse_lazy('erp:cash_register_detail', kwargs={'pk': self.kwargs['cash_register_id']})


class CashRegisterDeleteView(LoginRequiredMixin, ValidatePermissionRequiredMixin, DeleteView):
    model = CashRegister
    template_name = 'cash_register/delete.html'
    success_url = reverse_lazy('erp:cash_register_list')
    permission_required = 'erp.delete_cashregister'

    def dispatch(self, request, *args, **kwargs):
        self.object = self.get_object()
        # Opcional: bloquear borrado si la caja ya está cerrada
        if self.object.is_closed:
            messages.error(request, 'No se puede eliminar una caja ya cerrada.')
            return redirect('erp:cash_register_list')
        return super().dispatch(request, *args, **kwargs)

    @transaction.atomic
    def post(self, request, *args, **kwargs):
        data = {}
        try:
            # Guardar info antes de eliminar para sincronizar
            sync_id = getattr(self.object, 'sync_id', None)
            self.object.delete()
            # Sincronizar eliminación con el servidor remoto
            try:
                sync_cash_register_immediately()
            except Exception as sync_e:
                logger.warning(f'Error al sincronizar eliminación de caja: {sync_e}')
        except Exception as e:
            data['error'] = str(e)
        return JsonResponse(data)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['title'] = 'Eliminación de una Caja'
        context['entity'] = 'Cierres de Caja'
        context['list_url'] = self.success_url
        return context


class CashMovementDeleteView(LoginRequiredMixin, ValidatePermissionRequiredMixin, DeleteView):
    model = CashMovement
    template_name = 'cash_register/delete_movement.html'
    permission_required = 'erp.delete_cashmovement'
    success_url = reverse_lazy('erp:cash_register_list')
    
    def dispatch(self, request, *args, **kwargs):
        movement = self.get_object()
        # Permitir si:
        # 1. Tiene permiso general, o
        # 2. Es superusuario, o
        # 3. Es el creador del movimiento y la caja no está cerrada
        can_delete = (
            request.user.has_perm('erp.delete_cashmovement') or
            request.user.is_superuser or
            (movement.created_by == request.user and not movement.cash_register.is_closed)
        )
        
        if not can_delete:
            from django.core.exceptions import PermissionDenied
            raise PermissionDenied("No tiene permisos para eliminar este movimiento")
        
        return super().dispatch(request, *args, **kwargs)
    
    def delete(self, request, *args, **kwargs):
        movement = self.get_object()
        cash_register = movement.cash_register
        
        # No permitir eliminar movimientos de cajas cerradas
        if cash_register.is_closed:
            messages.error(request, 'No se pueden eliminar movimientos de una caja cerrada')
            return redirect('erp:cash_register_detail', pk=cash_register.pk)
        
        # Eliminar movimiento (los totales de la caja se calculan de forma dinamica,
        # no hace falta ajustar campos almacenados)
        movement.delete()
        
        messages.success(request, f'Movimiento de {movement.amount} eliminado correctamente')
        # Sincronizar cambios con el servidor remoto
        try:
            sync_cash_register_immediately(cash_register.id)
        except Exception as sync_e:
            logger.warning(f'Error al sincronizar eliminación de movimiento: {sync_e}')
        return redirect('erp:cash_register_detail', pk=cash_register.pk)
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['title'] = 'Anular Movimiento de Caja'
        context['entity'] = 'Movimientos'
        context['list_url'] = reverse_lazy('erp:cash_register_detail', kwargs={'pk': self.object.cash_register.pk})
        return context