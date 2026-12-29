from django.db import models
from django.utils import timezone
from datetime import datetime
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError

from core.models import BaseModel
from decimal import Decimal
from django.utils import timezone
from crum import get_current_user
from django.forms import model_to_dict
import uuid

from core.erp.choices import gender_choices, payment_method_choices
from core.models import BaseModel
from config.settings import MEDIA_URL, STATIC_URL
from django.conf import settings
# ... other imports ...

CONDICION_IVA_CHOICES = [
    ('RI', 'Responsable Inscripto'),
    ('M', 'Monotributista'),
    ('CF', 'Consumidor Final'),
    ('EX', 'Exento'),
    ('NC', 'No Categorizado'),
]

def local_date(dt=None):
    """Fecha en el timezone local (America/Argentina/Buenos_Aires).

    Los DateTimeField se persisten en UTC (USE_TZ=True): dt.date() y
    timezone.now().date() devuelven la fecha UTC, que difiere de la local
    a partir de las 21:00. Usar este helper (o timezone.localdate()) para
    fechas de negocio y reportes.
    """
    if dt is None:
        return timezone.localdate()
    if timezone.is_aware(dt):
        dt = timezone.localtime(dt)
    return dt.date()


def validate_cuit(value):
    """
    Validador de CUIT/CUIL argentino.
    Formato: XX-XXXXXXXX-X (11 dígitos total)
    """
    if not value:
        return

    # Quitar guiones y espacios
    cuit_clean = str(value).replace('-', '').replace(' ', '').strip()

    # Verificar longitud
    if len(cuit_clean) != 11:
        raise ValidationError('El CUIT/CUIL debe tener 11 dígitos')

    # Verificar que sean todos dígitos
    if not cuit_clean.isdigit():
        raise ValidationError('El CUIT/CUIL debe contener solo dígitos')

    # Calcular dígito verificador
    cuit_sin_verif = cuit_clean[:10]
    verificador = int(cuit_clean[10])

    # Algoritmo de módulo 11
    multiplicadores = [5, 4, 3, 2, 7, 6, 5, 4, 3, 2]
    suma = 0
    for i in range(10):
        suma += int(cuit_sin_verif[i]) * multiplicadores[i]

    resto = suma % 11
    if resto == 0:
        calculado = 0
    elif resto == 1:
        calculado = 9
    else:
        calculado = 11 - resto

    if calculado != verificador:
        raise ValidationError('El CUIT/CUIL no es válido (dígito verificador incorrecto)')



class Company(models.Model):
    SYNC_DESTINATION_CHOICES = (
        ('cloud', 'Nube (Servidor Central)'),
        ('local', 'Servidor Local'),
        ('both', 'Ambos'),
    )
    
    name = models.CharField(max_length=150, verbose_name='Nombre')
    address = models.CharField(max_length=200, verbose_name='Dirección', blank=True, null=True)
    cuit = models.CharField(max_length=20, verbose_name='CUIT', blank=True, null=True, validators=[validate_cuit])
    iibb = models.CharField(max_length=30, verbose_name='IIBB', blank=True, null=True)
    condicion_iva = models.CharField(max_length=2, choices=CONDICION_IVA_CHOICES, default='RI', verbose_name='Condición IVA')
    start = models.DateField(verbose_name='Inicio de actividades', blank=True, null=True)
    pos = models.CharField(max_length=5, verbose_name='Punto de venta', default='0001')
    phone = models.CharField(max_length=30, verbose_name='Teléfono', blank=True, null=True)
    email = models.EmailField(verbose_name='Email', blank=True, null=True)
    logo = models.ImageField(upload_to='company/', null=True, blank=True, verbose_name='Logo')
    synced_to_server = models.BooleanField(default=False, verbose_name='Sincronizado con servidor')
    is_active = models.BooleanField(default=True, verbose_name='Activo')
    sync_destination = models.CharField(
        max_length=10, 
        choices=SYNC_DESTINATION_CHOICES, 
        default='cloud',
        verbose_name='Destino de Sincronización'
    )
    local_server_url = models.CharField(
        max_length=255, 
        blank=True, 
        null=True,
        verbose_name='URL del Servidor Local',
        help_text='URL del servidor local para sincronización (ej: http://192.168.1.100:8000)'
    )
    logo_round = models.BooleanField(default=False, verbose_name='Logo Redondo', help_text='Mostrar logo con forma redonda en el login')
    custom_title = models.CharField(max_length=150, blank=True, null=True, verbose_name='Título Personalizado', help_text='Título personalizado para mostrar en el login')
    logo_remote_url = models.CharField(max_length=500, blank=True, null=True, verbose_name='URL Remota del Logo', help_text='URL remota del logo para usar en servidores locales (ej: https://servidor.com/media/company/logo.png)')
    ticket_width_mm = models.PositiveSmallIntegerField(default=48, verbose_name='Ancho de ticket (mm)', help_text='Ancho del papel de la impresora térmica en mm (48, 58 u 80).')

    def __str__(self):
        return self.name

    def get_logo_url(self):
        from django.conf import settings
        # Prioridad 1: logo local si el archivo realmente existe
        if self.logo:
            try:
                if self.logo.storage.exists(self.logo.name):
                    return self.logo.url
            except Exception:
                pass
            # Si hay URL remota registrada, usarla como fallback
            if self.logo_remote_url:
                return self.logo_remote_url
            # Construir URL remota a partir del path
            return f"{settings.REMOTE_SERVER_URL.rstrip('/')}/media/{self.logo.name}"
        # Prioridad 2: URL remota ya registrada
        if self.logo_remote_url:
            return self.logo_remote_url
        # Logo por defecto
        return f"{settings.STATIC_URL}img/logo1.jpeg"

    class Meta:
        verbose_name = 'Empresa'
        verbose_name_plural = 'Empresa'
        ordering = ['id']


class PosTerminal(models.Model):
    """Terminal / Punto de venta por empresa.

    number es un correlativo por empresa (1, 2, 3, ...).
    El identificador "humano" se construye a partir del nombre de la empresa
    y el número formateado, por ejemplo: MIEMP-001.
    """

    company = models.ForeignKey(Company, on_delete=models.CASCADE, verbose_name='Empresa', related_name='pos_terminals')
    number = models.PositiveIntegerField(verbose_name='Número de POS')
    name = models.CharField(max_length=150, verbose_name='Nombre descriptivo', blank=True, null=True)
    is_active = models.BooleanField(default=True, verbose_name='Activo')

    class Meta:
        verbose_name = 'Terminal POS'
        verbose_name_plural = 'Terminales POS'
        ordering = ['company_id', 'number']
        unique_together = ('company', 'number')

    def __str__(self):
        return self.code

    @property
    def code(self) -> str:
        """ID legible del POS, basado en empresa + correlativo.

        Se usa un prefijo corto derivado del nombre de la empresa, sin espacios,
        en mayúsculas, y el número con 3 dígitos: PREFIX-001.
        """

        base_name = (self.company.name or '').upper().replace(' ', '') if self.company_id else 'POS'
        prefix = base_name[:6] or 'POS'
        return f"{prefix}-{self.number:03d}"


class Category(BaseModel):
    CATEGORY_TYPE_CHOICES = [
        ('category', 'Categoría'),
        ('brand', 'Marca'),
    ]
    company = models.ForeignKey(Company, on_delete=models.CASCADE, verbose_name='Empresa', null=True, blank=True)
    name = models.CharField(max_length=150, verbose_name='Nombre')
    desc = models.CharField(max_length=500, null=True, blank=True, verbose_name='Descripción')
    category_type = models.CharField(max_length=20, choices=CATEGORY_TYPE_CHOICES, default='category', verbose_name='Tipo')
    external_code = models.CharField(max_length=50, null=True, blank=True, verbose_name='Código externo', help_text='Código del rubro/marca en el sistema de gestión externo (Bejerman, Tango, etc.).')
    synced_to_server = models.BooleanField(default=False, verbose_name='Sincronizado con servidor')

    def __str__(self):
        company_name = f"({self.company.name})" if self.company else ""
        return f"{self.name} {company_name}"

    # def save(self, force_insert=False, force_update=False, using=None,
    #          update_fields=None):
    #     user = get_current_user()
    #     if user is not None:
    #         if not self.pk:
    #             self.user_creation = user
    #         else:
    #             self.user_updated = user
    #     super(Category, self).save()

    def save(self, *args, **kwargs):
        # Convertir el nombre a mayúsculas antes de guardar
        if self.name:
            self.name = self.name.upper()
        
        # Asignar empresa automáticamente si no tiene
        if not self.company_id:
            user = get_current_user()
            if user and hasattr(user, 'company') and user.company:
                self.company = user.company
        
        super(Category, self).save(*args, **kwargs)

    def toJSON(self):
        item = model_to_dict(self, exclude=['date_creation', 'date_updated', 'user_creation', 'user_updated'])
        # Asegurar que el nombre esté en mayúsculas
        if 'name' in item and item['name']:
            item['name'] = item['name'].upper()
        return item

    class Meta:
        verbose_name = 'Categoria'
        verbose_name_plural = 'Categorias'
        ordering = ['company', 'name']
        unique_together = [['company', 'name']]  # Mismo nombre permitido en diferentes empresas


class Product(models.Model):
    UNIT_CHOICES = (
        ('unit', 'Unidad'),
        ('kg', 'Kilogramo'),
        ('mt', 'Metro'),
        ('lt', 'Litro'),
        ('bx', 'Caja'),
    )
    VAT_CODE_CHOICES = (
        ('5', '21%'),
        ('4', '10.5%'),
        ('6', '27%'),
        ('3', '0% (Exento)'),
        ('2', '2.5%'),
        ('8', '5%'),
        ('9', 'No gravado'),
    )
    company = models.ForeignKey(Company, on_delete=models.CASCADE, verbose_name='Empresa', null=True, blank=True)
    name = models.CharField(max_length=150, verbose_name='Nombre', unique=True)
    code = models.CharField(max_length=64, verbose_name='Código Barras', null=True, blank=True)
    codigo_proveedor = models.CharField(max_length=64, verbose_name='Código Proveedor', null=True, blank=True)
    external_code = models.CharField(max_length=50, null=True, blank=True, verbose_name='Código externo/SKU', help_text='Código interno del producto en el sistema de gestión externo.')
    descripcion = models.TextField(null=True, blank=True, verbose_name='Descripción')
    qr_token = models.CharField(max_length=32, verbose_name='Token público QR', unique=True, null=True, blank=True)
    cat = models.ForeignKey(Category, on_delete=models.CASCADE, verbose_name='Categoría')
    brand = models.ForeignKey(Category, on_delete=models.SET_NULL, null=True, blank=True, verbose_name='Marca', related_name='products_brand', help_text='Marca del producto (categoría de tipo marca).')
    supplier = models.ForeignKey('Supplier', on_delete=models.SET_NULL, null=True, blank=True, verbose_name='Proveedor')
    image = models.ImageField(upload_to='product/%Y/%m/%d', null=True, blank=True, verbose_name='Imagen')
    cost_price = models.DecimalField(default=0.00, max_digits=12, decimal_places=2, null=True, blank=True, verbose_name='Precio de costo (sin IVA)')
    freight_percentage = models.DecimalField(default=0.00, max_digits=5, decimal_places=2, verbose_name='Flete (%)')
    pvp = models.DecimalField(default=0.00, max_digits=9, decimal_places=2, verbose_name='Precio neto (sin IVA)')
    iva_rate = models.DecimalField(default=0.21, max_digits=6, decimal_places=4, verbose_name='IVA (%)')
    vat_code = models.CharField(max_length=1, choices=VAT_CODE_CHOICES, default='5', verbose_name='Código AFIP')
    margin_percentage = models.DecimalField(default=0.00, max_digits=5, decimal_places=2, verbose_name='Margen de ganancia (%)')
    pvp_final = models.DecimalField(default=0.00, max_digits=9, decimal_places=2, verbose_name='Precio final (con IVA)')
    unit = models.CharField(max_length=10, choices=UNIT_CHOICES, default='unit', verbose_name='Unidad de medida')
    stock = models.DecimalField(default=0.00, max_digits=12, decimal_places=2, verbose_name='Stock')
    min_stock = models.DecimalField(default=5.00, max_digits=12, decimal_places=2, verbose_name='Stock mínimo alerta')
    synced_to_server = models.BooleanField(default=False, verbose_name='Sincronizado con servidor')
    synced_from_server = models.BooleanField(default=False, verbose_name='Sincronizado desde servidor')
    server_product_id = models.PositiveIntegerField(blank=True, null=True, verbose_name='ID de producto en servidor', help_text='ID del producto en la base de datos del servidor')
    last_server_sync = models.DateTimeField(blank=True, null=True, verbose_name='Última sincronización desde servidor')
    last_stock_sync = models.DateTimeField(blank=True, null=True, verbose_name='Última sincronización de stock')
    last_synced_stock = models.DecimalField(default=0.00, max_digits=12, decimal_places=2, null=True, blank=True, verbose_name='Stock al último sync')
    stock_modified_locally = models.DateTimeField(blank=True, null=True, verbose_name='Última modificación local de stock')
    track_stock = models.BooleanField(default=True, verbose_name='Controlar stock')
    supplier_discount = models.DecimalField(default=0.00, max_digits=5, decimal_places=2, verbose_name='Descuento de proveedor (%)', help_text='Descuento sobre el precio de costo. Si es 0, usa el descuento general del proveedor.')

    def clean(self):
        from django.core.exceptions import ValidationError

        # Validar que precios no sean negativos
        if self.cost_price and self.cost_price < 0:
            raise ValidationError({'cost_price': 'El precio de costo no puede ser negativo'})
        if self.pvp < 0:
            raise ValidationError({'pvp': 'El precio neto no puede ser negativo'})
        if self.pvp_final < 0:
            raise ValidationError({'pvp_final': 'El precio final no puede ser negativo'})

        # El stock puede ser negativo: un stock que no puede ser negativo miente
        # (las ventas con stock sub-registrado se "evaporarían" en el piso 0).

        # Validar que stock mínimo no sea negativo
        if self.min_stock < 0:
            raise ValidationError({'min_stock': 'El stock mínimo no puede ser negativo'})

        # Validar consistencia de precio final
        expected_final = self.pvp * (1 + (self.iva_rate / 100))
        if abs(self.pvp_final - expected_final) > Decimal('0.01'):
            # Solo advertir, no bloquear (puede haber precios especiales)
            pass

        # Validar que código de barras sea único si está presente
        if self.code:
            existing = Product.objects.filter(code=self.code).exclude(pk=self.pk)
            if existing.exists():
                raise ValidationError({'code': 'El código de barras ya existe en otro producto'})

    def __str__(self):
        return self.name

    def get_supplier_discount(self):
        """Devuelve el descuento efectivo: el del producto si > 0, sino el del proveedor."""
        if self.supplier_discount and self.supplier_discount > 0:
            return self.supplier_discount
        if self.supplier_id and self.supplier.default_discount_percentage and self.supplier.default_discount_percentage > 0:
            return self.supplier.default_discount_percentage
        return Decimal('0.00')

    def save(self, *args, **kwargs):
        # Setear empresa por defecto SOLO si no tiene y es creación
        # NO modificar empresa en ediciones para evitar cruzado
        if not self.pk and not self.company_id:  # Solo en creación
            user = get_current_user()
            if user and not user.is_anonymous:
                self.company_id = getattr(user, 'company_id', None)
        # Asegurar que track_stock siempre tenga un valor booleano válido
        if self.track_stock is None:
            self.track_stock = True
        # Generar token QR si no existe
        if not self.qr_token:
            self.qr_token = uuid.uuid4().hex
        # Calcular precio final con IVA solo si pvp_final está vacío o es 0
        try:
            pvp = Decimal(self.pvp or 0)
            rate = Decimal(self.iva_rate or 0)
            # Normalizar rate: si es mayor que 1, tratarlo como porcentaje (21 -> 0.21)
            if rate > Decimal('1.0'):
                rate = rate / Decimal('100.0')
            self.iva_rate = rate  # Guardar el valor normalizado
            
            # Solo calcular pvp_final si está vacío, es 0, o no se ha modificado manualmente
            if not self.pvp_final or self.pvp_final == Decimal('0.00'):
                self.pvp_final = (pvp * (Decimal('1.0') + rate)).quantize(Decimal('0.01'))

            # Actualizar código AFIP según tasa de IVA
            if rate == Decimal('0.21'):
                self.vat_code = '5'
            elif rate == Decimal('0.105'):
                self.vat_code = '4'
            elif rate == Decimal('0.27'):
                self.vat_code = '6'
            elif rate == Decimal('0.00'):
                self.vat_code = '3'
            elif rate == Decimal('0.025'):
                self.vat_code = '2'
            elif rate == Decimal('0.05'):
                self.vat_code = '8'
        except Exception:
            # Solo asignar 0 si pvp_final está vacío
            if not self.pvp_final or self.pvp_final == Decimal('0.00'):
                self.pvp_final = Decimal('0.00')
        
        # Marcar para sincronizar si el producto ya existe y hay cambios
        if self.pk:
            # Verificar si hay cambios relevantes para sincronizar
            old_product = Product.objects.filter(pk=self.pk).first()
            if old_product:
                changes = (
                    old_product.stock != self.stock or
                    old_product.pvp != self.pvp or
                    old_product.cost_price != self.cost_price or
                    old_product.pvp_final != self.pvp_final or
                    old_product.iva_rate != self.iva_rate
                )
                if changes:
                    self.synced_to_server = False
        
        super().save(*args, **kwargs)

    def get_stock_status(self):
        """Determinar el estado del stock"""
        if not self.track_stock:
            return 'no_track'
        if self.stock <= 0:
            return 'out_of_stock'
        elif self.stock <= self.min_stock:
            return 'low_stock'
        else:
            return 'in_stock'

    def get_stock_status_display(self):
        """Obtener descripción del estado del stock"""
        status = self.get_stock_status()
        displays = {
            'no_track': 'No controla stock',
            'out_of_stock': 'Sin stock',
            'low_stock': 'Stock bajo',
            'in_stock': 'En stock'
        }
        return displays.get(status, 'Desconocido')

    def has_low_stock(self):
        """Verificar si tiene stock bajo"""
        return self.track_stock and self.stock > 0 and self.stock <= self.min_stock

    def is_out_of_stock(self):
        """Verificar si está sin stock"""
        return self.track_stock and self.stock <= 0

    def toJSON(self):
        item = model_to_dict(self, exclude=['date_creation', 'date_updated', 'user_creation', 'user_updated', 'stock_modified_locally', 'last_server_sync', 'last_stock_sync'])
        item['cat'] = self.cat.toJSON()
        item['supplier'] = (self.supplier.name if self.supplier_id else None)
        item['supplier_id'] = self.supplier_id
        item['image'] = self.get_image()
        item['pvp'] = format(self.pvp, '.2f') if self.pvp is not None else '0.00'
        item['cost_price'] = format(self.cost_price, '.2f') if self.cost_price is not None else '0.00'
        item['freight_percentage'] = float(self.freight_percentage) if self.freight_percentage is not None else 0.0
        item['iva_rate'] = float(self.iva_rate) if self.iva_rate is not None else 0.0
        item['margin_percentage'] = float(self.margin_percentage) if self.margin_percentage is not None else 0.0
        item['pvp_final'] = format(self.pvp_final, '.2f') if self.pvp_final is not None else '0.00'
        item['supplier_default_discount'] = float(self.supplier.default_discount_percentage) \
            if (self.supplier_id and self.supplier.default_discount_percentage) else 0.0
        item['unit'] = self.unit
        item['unit_display'] = self.get_unit_display()
        item['stock'] = format(self.stock, '.2f') if self.stock is not None else '0.00'
        item['min_stock'] = format(self.min_stock, '.2f') if self.min_stock is not None else '5.00'
        item['code'] = self.code
        item['track_stock'] = bool(self.track_stock)
        item['stock_status'] = self.get_stock_status()
        item['stock_status_display'] = self.get_stock_status_display()
        item['has_low_stock'] = bool(self.has_low_stock())
        item['is_out_of_stock'] = bool(self.is_out_of_stock())
        item['unit_display'] = self.get_unit_display()
        return item

    def get_image(self):
        if self.image:
            return '{}{}'.format(MEDIA_URL, self.image)
        return '{}{}'.format(STATIC_URL, 'img/empty.png')

    class Meta:
        verbose_name = 'Producto'
        verbose_name_plural = 'Productos'
        ordering = ['id']


class Client(models.Model):
    CONDICION_IVA_CHOICES = [
        ('RI', 'Responsable Inscripto'),
        ('M', 'Monotributista'),
        ('CF', 'Consumidor Final'),
        ('EX', 'Exento'),
        ('NC', 'No Categorizado'),
    ]
    
    TIPO_CLIENTE_CHOICES = [
        ('minorista', 'Minorista'),
        ('mayorista', 'Mayorista'),
    ]

    company = models.ForeignKey(Company, on_delete=models.CASCADE, verbose_name='Empresa', null=True, blank=True)
    names = models.CharField(max_length=150, verbose_name='Nombres')
    surnames = models.CharField(max_length=150, null=True, blank=True, verbose_name='Apellidos')
    dni = models.CharField(max_length=15, null=True, blank=True, verbose_name='Dni')
    cuit_cuil = models.CharField(max_length=13, null=True, blank=True, verbose_name='CUIT/CUIL', validators=[validate_cuit])
    condicion_iva = models.CharField(max_length=2, choices=CONDICION_IVA_CHOICES, default='CF', verbose_name='Condición IVA')
    date_birthday = models.DateField(default=timezone.now, verbose_name='Fecha de nacimiento')
    address = models.CharField(max_length=150, null=True, blank=True, verbose_name='Dirección')
    ciudad = models.CharField(max_length=100, null=True, blank=True, verbose_name='Ciudad')
    provincia = models.CharField(max_length=100, null=True, blank=True, verbose_name='Provincia')
    codigo_postal = models.CharField(max_length=10, null=True, blank=True, verbose_name='Código Postal')
    email = models.EmailField(null=True, blank=True, verbose_name='Email')
    telefono = models.CharField(max_length=20, null=True, blank=True, verbose_name='Teléfono')
    telefono_alternativo = models.CharField(max_length=20, null=True, blank=True, verbose_name='Teléfono Alternativo')
    gender = models.CharField(max_length=10, choices=gender_choices, default='male', verbose_name='Sexo')
    tipo_cliente = models.CharField(max_length=20, choices=TIPO_CLIENTE_CHOICES, default='minorista', verbose_name='Tipo de Cliente')
    limite_credito = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True, verbose_name='Límite de Crédito')
    descuento_habitual = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True, verbose_name='Descuento Habitual (%)')
    observaciones = models.TextField(null=True, blank=True, verbose_name='Observaciones')
    external_code = models.CharField(max_length=50, null=True, blank=True, verbose_name='Código externo', help_text='Código del cliente en el sistema de gestión externo.')
    precio_lista = models.ForeignKey('PriceList', on_delete=models.SET_NULL, null=True, blank=True, verbose_name='Lista de precios')
    synced_to_server = models.BooleanField(default=False, verbose_name='Sincronizado con servidor')
    is_active = models.BooleanField(default=True, verbose_name='Activo')

    def __str__(self):
        return self.names

    def clean(self):
        from django.core.exceptions import ValidationError

        # Validar CUIT/CUIL si está presente
        if self.cuit_cuil:
            try:
                validate_cuit(self.cuit_cuil)
            except ValidationError as e:
                raise ValidationError({'cuit_cuil': str(e)})

        # Validar que fecha de nacimiento no sea futura
        if self.date_birthday and self.date_birthday > local_date():
            raise ValidationError({'date_birthday': 'La fecha de nacimiento no puede ser futura'})

        # Validar email si está presente
        if self.email and '@' not in self.email:
            raise ValidationError({'email': 'El email debe ser válido'})

    def save(self, *args, **kwargs):
        if not self.company_id:
            user = get_current_user()
            if user and not user.is_anonymous:
                self.company_id = getattr(user, 'company_id', None)
        super().save(*args, **kwargs)

    def toJSON(self):
        item = model_to_dict(self, exclude=['date_creation', 'date_updated', 'user_creation', 'user_updated'])
        item['gender'] = {'id': self.gender, 'name': self.get_gender_display()}
        item['condicion_iva'] = {'id': self.condicion_iva, 'name': self.get_condicion_iva_display()}
        item['tipo_cliente'] = {'id': self.tipo_cliente, 'name': self.get_tipo_cliente_display()}
        item['date_birthday'] = self.date_birthday.strftime('%Y-%m-%d') if self.date_birthday else ''
        # Agregar info de lista de precios
        if self.precio_lista:
            item['precio_lista'] = {
                'id': self.precio_lista.id,
                'name': self.precio_lista.name,
                'discount_percentage': float(self.precio_lista.discount_percentage)
            }
        else:
            item['precio_lista'] = None
        return item

    class Meta:
        verbose_name = 'Cliente'
        verbose_name_plural = 'Clientes'
        ordering = ['id']


class PriceList(models.Model):
    LIST_TYPE_CHOICES = (
        ('sale', 'Lista de venta'),
        ('cost_update', 'Actualización de costos'),
    )
    company = models.ForeignKey(Company, on_delete=models.CASCADE, verbose_name='Empresa', null=True, blank=True)
    name = models.CharField(max_length=100, verbose_name='Nombre')
    list_type = models.CharField(max_length=20, choices=LIST_TYPE_CHOICES, default='sale', verbose_name='Tipo de lista')
    discount_percentage = models.DecimalField(default=0, max_digits=5, decimal_places=2, verbose_name='Descuento (%)')
    interest_percentage = models.DecimalField(default=0, max_digits=5, decimal_places=2, verbose_name='Interés (%)')
    # Campos para listas de tipo 'cost_update' (aumento de costos por proveedor/selección)
    supplier = models.ForeignKey('Supplier', on_delete=models.SET_NULL, null=True, blank=True, verbose_name='Proveedor',
                                 help_text='Si se indica, la actualización aplica a todos los productos del proveedor. Si no, aplica a los productos agregados a la lista.')
    cost_increase = models.DecimalField(default=0, max_digits=5, decimal_places=2, verbose_name='Aumento de costo (%)')
    applied_at = models.DateTimeField(null=True, blank=True, verbose_name='Aplicada el')
    applied_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, verbose_name='Aplicada por')
    snapshot = models.JSONField(null=True, blank=True, verbose_name='Snapshot de precios anteriores')
    undone = models.BooleanField(default=False, verbose_name='Deshecha')
    is_active = models.BooleanField(default=True, verbose_name='Activa')
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='Fecha de creación')
    updated_at = models.DateTimeField(auto_now=True, verbose_name='Fecha de actualización')

    def __str__(self):
        return f"{self.name} (Desc {self.discount_percentage}% / Int {self.interest_percentage}%)"

    def save(self, *args, **kwargs):
        if not self.company_id:
            user = get_current_user()
            if user and not user.is_anonymous:
                self.company_id = getattr(user, 'company_id', None)
        super().save(*args, **kwargs)

    def _adjust_base_price(self, base_price, discount, interest):
        from decimal import Decimal
        factor = Decimal('1') - (discount or 0) / Decimal('100') + (interest or 0) / Decimal('100')
        return (Decimal(base_price) * factor).quantize(Decimal('0.01'))

    def get_price_for_product(self, product):
        """Devuelve el precio para un producto dado.
        Si hay un PriceListProduct con precio fijo, usa ese.
        Si no, aplica descuento/interés porcentual al pvp del producto.
        Si el producto está marcado como excepción, devuelve el pvp original.
        """
        from decimal import Decimal
        try:
            plp = self.products.select_related('product').get(product=product)
            if plp.is_exception:
                return product.pvp
            if plp.fixed_price is not None:
                return plp.fixed_price
            discount = plp.discount_override if plp.discount_override is not None else self.discount_percentage
            interest = plp.interest_override if plp.interest_override is not None else self.interest_percentage
            return self._adjust_base_price(product.pvp, discount, interest)
        except PriceListProduct.DoesNotExist:
            # No hay override: aplicar descuento/interés general
            return self._adjust_base_price(product.pvp, self.discount_percentage, self.interest_percentage)

    def cost_update_products(self):
        """Productos a los que aplica la actualización de costos:
        todos los del proveedor, o los agregados manualmente a la lista."""
        if self.supplier_id:
            qs = Product.objects.filter(supplier_id=self.supplier_id)
            if self.company_id:
                qs = qs.filter(company_id=self.company_id)
            return qs
        return Product.objects.filter(
            pk__in=self.products.values_list('product_id', flat=True)
        )

    def apply_cost_update(self, user=None):
        """Aplica el % de aumento a cost_price y recalcula pvp/pvp_final
        manteniendo el margen actual. Guarda snapshot para poder deshacer."""
        import math
        from django.db import transaction

        if self.list_type != 'cost_update':
            raise ValueError('La lista no es de tipo actualización de costos')
        if self.applied_at and not self.undone:
            raise ValueError('La actualización ya fue aplicada')

        pct = Decimal(self.cost_increase or 0)
        factor = Decimal('1') + pct / Decimal('100')
        snapshot = []

        with transaction.atomic():
            for prod in self.cost_update_products().select_for_update():
                snapshot.append({
                    'id': prod.id,
                    'cost_price': str(prod.cost_price or 0),
                    'margin_percentage': str(prod.margin_percentage or 0),
                    'pvp': str(prod.pvp or 0),
                    'pvp_final': str(prod.pvp_final or 0),
                })
                prod.cost_price = (Decimal(prod.cost_price or 0) * factor).quantize(Decimal('0.01'))
                # Recalcular PVP: costo * (1 - descuento%) * (1 + flete%) * (1 + margen%)
                discount = prod.get_supplier_discount()
                cost_after_discount = prod.cost_price * (1 - discount / 100)
                cost_with_freight = cost_after_discount * (1 + (prod.freight_percentage or Decimal('0')) / 100)
                margin_rate = (prod.margin_percentage or Decimal('0')) / 100
                prod.pvp = Decimal(math.ceil(float(cost_with_freight * (1 + margin_rate))))
                rate = prod.iva_rate if prod.iva_rate is not None else Decimal('0.21')
                if rate > Decimal('1'):
                    rate = rate / 100
                prod.pvp_final = (prod.pvp * (1 + rate)).quantize(Decimal('0.01'))
                prod.synced_to_server = False
                prod.save()

            self.snapshot = snapshot
            self.applied_at = timezone.now()
            self.applied_by = user
            self.undone = False
            self.save()

        return len(snapshot)

    def undo_cost_update(self):
        """Restaura costos y precios desde el snapshot."""
        from django.db import transaction

        if not self.applied_at or self.undone:
            raise ValueError('No hay una actualización aplicada para deshacer')

        restored = 0
        with transaction.atomic():
            for item in self.snapshot or []:
                prod = Product.objects.filter(pk=item['id']).first()
                if not prod:
                    continue
                prod.cost_price = Decimal(item['cost_price'])
                prod.margin_percentage = Decimal(item['margin_percentage'])
                prod.pvp = Decimal(item['pvp'])
                prod.pvp_final = Decimal(item['pvp_final'])
                prod.synced_to_server = False
                prod.save()
                restored += 1

            self.undone = True
            self.save()

        return restored

    class Meta:
        verbose_name = 'Lista de Precios'
        verbose_name_plural = 'Listas de Precios'
        ordering = ['name']


class PriceListProduct(models.Model):
    price_list = models.ForeignKey(PriceList, on_delete=models.CASCADE, related_name='products', verbose_name='Lista de precios')
    product = models.ForeignKey(Product, on_delete=models.CASCADE, verbose_name='Producto')
    fixed_price = models.DecimalField(max_digits=9, decimal_places=2, null=True, blank=True, verbose_name='Precio fijo (override)')
    discount_override = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True, verbose_name='Descuento override (%)')
    interest_override = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True, verbose_name='Interés override (%)')
    is_exception = models.BooleanField(default=False, verbose_name='Excepción (no aplicar descuento)')

    def __str__(self):
        return f"{self.product.name} - {self.price_list.name}"

    class Meta:
        verbose_name = 'Producto en Lista'
        verbose_name_plural = 'Productos en Lista'
        unique_together = [['price_list', 'product']]
        ordering = ['product__name']


class Supplier(models.Model):
    company = models.ForeignKey(Company, on_delete=models.CASCADE, verbose_name='Empresa', null=True, blank=True)
    code = models.CharField(max_length=50, verbose_name='Código', blank=True, null=True, unique=True)
    name = models.CharField(max_length=150, verbose_name='Nombre')
    cuit = models.CharField(max_length=20, verbose_name='CUIT', blank=True, null=True)
    address = models.CharField(max_length=200, verbose_name='Dirección', blank=True, null=True)
    phone = models.CharField(max_length=30, verbose_name='Teléfono', blank=True, null=True)
    email = models.EmailField(verbose_name='Email', blank=True, null=True)
    external_code = models.CharField(max_length=50, null=True, blank=True, verbose_name='Código externo', help_text='Código del proveedor en el sistema de gestión externo.')
    default_discount_percentage = models.DecimalField(default=0.00, max_digits=5, decimal_places=2, verbose_name='Descuento de compra (%)', help_text='Descuento general que aplica el proveedor sobre el precio de costo.')
    synced_to_server = models.BooleanField(default=False, verbose_name='Sincronizado con servidor')
    is_active = models.BooleanField(default=True, verbose_name='Activo')

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        if not self.company_id:
            user = get_current_user()
            if user and not user.is_anonymous:
                self.company_id = getattr(user, 'company_id', None)
        super().save(*args, **kwargs)

    def toJSON(self):
        item = model_to_dict(self, exclude=['date_creation', 'date_updated', 'user_creation', 'user_updated'])
        return item

    class Meta:
        verbose_name = 'Proveedor'
        verbose_name_plural = 'Proveedores'
        ordering = ['id']


class CardInstallmentPlan(models.Model):
    """Planes de cuotas para pagos con tarjeta de crédito"""
    CARD_BRAND_CHOICES = (
        ('visa', 'Visa'),
        ('mastercard', 'Mastercard'),
        ('amex', 'American Express'),
        ('maestro', 'Maestro'),
        ('cabal', 'Cabal'),
        ('otras', 'Otras'),
    )
    company = models.ForeignKey(Company, on_delete=models.CASCADE, verbose_name='Empresa', null=True, blank=True)
    card_brand = models.CharField(max_length=20, choices=CARD_BRAND_CHOICES, default='visa', verbose_name='Marca de tarjeta')
    name = models.CharField(max_length=50, verbose_name='Nombre del plan')
    installments = models.IntegerField(verbose_name='Cantidad de cuotas')
    multiplier = models.DecimalField(max_digits=5, decimal_places=4, verbose_name='Multiplicador (ej: 1.14 para 14% recargo)')
    afip_code = models.IntegerField(blank=True, null=True, verbose_name='Código AFIP (opcional)')
    is_active = models.BooleanField(default=True, verbose_name='Activo')
    
    def __str__(self):
        return f"{self.name} - {self.installments} cuotas ({self.multiplier}x)"
    
    class Meta:
        verbose_name = 'Plan de cuotas'
        verbose_name_plural = 'Planes de cuotas'
        ordering = ['name', 'installments']


class Sale(models.Model):
    STATUS_CHOICES = (
        ('budget', 'Presupuesto'),
        ('confirmed', 'Venta Confirmada'),
        ('cancelled', 'Cancelado'),
    )
    
    company = models.ForeignKey(Company, on_delete=models.CASCADE, verbose_name='Empresa', null=True, blank=True)
    cli = models.ForeignKey(Client, on_delete=models.CASCADE, null=True, blank=True, verbose_name='Cliente')
    date_joined = models.DateTimeField(default=timezone.now)
    local_timezone = models.CharField(max_length=50, blank=True, null=True, verbose_name='Zona horaria local')
    subtotal = models.DecimalField(default=0.00, max_digits=9, decimal_places=2)
    iva = models.DecimalField(default=0.00, max_digits=9, decimal_places=2)
    total = models.DecimalField(default=0.00, max_digits=9, decimal_places=2)
    payment_method = models.CharField(max_length=12, choices=payment_method_choices, default='cash', verbose_name='Forma de pago')
    payment_details = models.JSONField(default=dict, blank=True, verbose_name='Detalles de pago combinado')
    # Campos para pagos con tarjeta
    card_type = models.CharField(max_length=10, choices=[('debit', 'Débito'), ('credit', 'Crédito')], blank=True, null=True, verbose_name='Tipo de tarjeta')
    card_brand = models.CharField(max_length=20, choices=[('visa', 'Visa'), ('mastercard', 'Mastercard'), ('amex', 'American Express'), ('maestro', 'Maestro'), ('other', 'Otra')], blank=True, null=True, verbose_name='Marca de tarjeta')
    card_installments = models.IntegerField(blank=True, null=True, verbose_name='Cantidad de cuotas')
    card_plan = models.ForeignKey('erp.CardInstallmentPlan', on_delete=models.SET_NULL, null=True, blank=True, verbose_name='Plan de cuotas', related_name='sales')
    card_auth_code = models.CharField(max_length=20, blank=True, null=True, verbose_name='Código de autorización (módulo fiscal)')
    # Facturación
    invoice_number = models.CharField(max_length=20, null=True, blank=True)
    invoice_pos = models.CharField(max_length=5, default='0001')
    invoice_type = models.CharField(max_length=1, default='B')  # A/B/C/X
    is_credit_note = models.BooleanField(default=False, verbose_name='Es Nota de Crédito')
    is_invoiced = models.BooleanField(default=False)
    is_ticket_x = models.BooleanField(default=False, verbose_name='Es Ticket X (sin valor fiscal)')
    # Campos AFIP
    afip_cae = models.CharField(max_length=14, null=True, blank=True, verbose_name='CAE AFIP')
    afip_cae_vto = models.DateField(null=True, blank=True, verbose_name='Vencimiento CAE')
    afip_voucher_number = models.IntegerField(null=True, blank=True, verbose_name='Número de Comprobante AFIP')
    afip_result = models.JSONField(default=dict, blank=True, verbose_name='Resultado AFIP')
    afip_error = models.TextField(blank=True, null=True, verbose_name='Error AFIP')
    afip_qr = models.TextField(blank=True, null=True, verbose_name='Código QR AFIP (base64 PNG)')
    afip_pdf_url = models.URLField(blank=True, null=True, verbose_name='URL del PDF AFIP')
    afip_contingencia = models.BooleanField(default=False, verbose_name='Factura en Contingencia')
    afip_contingencia_fecha = models.DateTimeField(blank=True, null=True, verbose_name='Fecha de Contingencia')
    afip_pendiente_autorizacion = models.BooleanField(default=False, verbose_name='Pendiente de Autorización AFIP')
    synced_to_server = models.BooleanField(default=False, verbose_name='Sincronizado con servidor')
    local_sale_id = models.PositiveIntegerField(blank=True, null=True, verbose_name='ID de venta local', help_text='ID de la venta en la base de datos local para evitar duplicados')
    local_uuid = models.CharField(max_length=64, blank=True, null=True, unique=True, verbose_name='UUID local', help_text='UUID para sincronización (unique para prevenir duplicados)')
    source = models.CharField(max_length=20, blank=True, null=True, verbose_name='Origen', help_text='Origen de la venta (local_pos, web, etc.)')
    synced_at = models.DateTimeField(blank=True, null=True, verbose_name='Fecha de sincronización')
    pos_id = models.CharField(max_length=50, blank=True, null=True, verbose_name='ID del POS', help_text='Identificador del POS que creó la venta/presupuesto')
    catalogo_pedido_id = models.CharField(max_length=100, blank=True, null=True, verbose_name='ID de pedido del catálogo', help_text='ID del pedido en el sistema de catálogo integrado')
    # Campos para presupuestos
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='confirmed', verbose_name='Estado')
    is_budget = models.BooleanField(default=False, verbose_name='Es Presupuesto')
    sent_to_local = models.BooleanField(default=False, verbose_name='Enviado a Servidor Local')
    local_server_response = models.JSONField(default=dict, blank=True, verbose_name='Respuesta del Servidor Local')
    budget_notes = models.TextField(blank=True, null=True, verbose_name='Notas del Presupuesto')
    # Campos para lista de precios y descuento
    subtotal_original = models.DecimalField(default=0.00, max_digits=9, decimal_places=2, verbose_name='Subtotal Original (sin descuento)')
    discount_amount = models.DecimalField(default=0.00, max_digits=9, decimal_places=2, verbose_name='Monto de Descuento')
    rounding_amount = models.DecimalField(default=0.00, max_digits=9, decimal_places=2, verbose_name='Ajuste por redondeo', help_text='Positivo = recargo al cliente, negativo = descuento. El total ya lo incluye.')
    price_list = models.ForeignKey('erp.PriceList', on_delete=models.SET_NULL, null=True, blank=True, verbose_name='Lista de Precios')

    def __str__(self):
        if self.cli:
            return self.cli.names
        return f"Venta #{self.id} (Sin cliente)"

    def clean(self):
        from django.core.exceptions import ValidationError

        # Validar montos no negativos
        if self.subtotal < 0:
            raise ValidationError({'subtotal': 'El subtotal no puede ser negativo'})
        if self.iva < 0:
            raise ValidationError({'iva': 'El IVA no puede ser negativo'})
        if self.total < 0:
            raise ValidationError({'total': 'El total no puede ser negativo'})

        # Validar consistencia de montos
        if self.subtotal_original < 0:
            raise ValidationError({'subtotal_original': 'El subtotal original no puede ser negativo'})
        if self.discount_amount < 0:
            raise ValidationError({'discount_amount': 'El descuento no puede ser negativo'})

        # Validar que subtotal + iva = total (con tolerancia por decimales)
        expected_total = self.subtotal + self.iva
        if abs(self.total - expected_total) > Decimal('0.01'):
            raise ValidationError({
                'total': f'El total ({self.total}) no coincide con subtotal + IVA ({expected_total})'
            })

        # Validar campos de tarjeta si payment_method es 'card'
        if self.payment_method == 'card':
            if not self.card_type:
                raise ValidationError({'card_type': 'Debe especificar el tipo de tarjeta'})
            if not self.card_brand:
                raise ValidationError({'card_brand': 'Debe especificar la marca de tarjeta'})
            if self.card_installments and self.card_installments < 1:
                raise ValidationError({'card_installments': 'Las cuotas deben ser al menos 1'})

        # Validar que presupuesto no tenga CAE AFIP
        if self.is_budget and self.afip_cae:
            raise ValidationError({
                'afip_cae': 'Un presupuesto no puede tener CAE AFIP. Conviértalo a venta primero.'
            })

        # Validar que venta confirmada tenga cliente
        if self.status == 'confirmed' and not self.cli_id:
            raise ValidationError({'cli': 'Una venta confirmada debe tener un cliente asignado'})

    def save(self, *args, **kwargs):
        if not self.company_id:
            user = get_current_user()
            if user and not user.is_anonymous:
                self.company_id = getattr(user, 'company_id', None)
        
        # Generar local_uuid para nuevas ventas locales
        if not self.pk and not self.local_uuid:
            import uuid
            self.local_uuid = f"sale_{uuid.uuid4().hex}"
            self.source = 'local_pos'
        
        # Capturar la zona horaria local solo para nuevas ventas
        if not self.pk and not self.local_timezone:
            try:
                import pytz
                from django.conf import settings
                # Obtener la zona horaria local del sistema
                local_tz = pytz.timezone(getattr(settings, 'TIME_ZONE', 'America/Argentina/Buenos_Aires'))
                # Guardar la zona horaria actual
                self.local_timezone = str(timezone.now().astimezone(local_tz).tzinfo)
            except Exception:
                # Si hay error, usar zona horaria por defecto
                self.local_timezone = 'America/Argentina/Buenos_Aires'

        # Extraer parámetro personalizado antes de llamar a super().save()
        skip_afip = kwargs.pop('skip_afip_call_on_save', False)

        super().save(*args, **kwargs)

        # Crear registro en Libro IVA para ventas confirmadas (incluso sin factura AFIP)
        if self.status == 'confirmed' and not self.is_budget:
            try:
                from django.db import transaction as db_transaction
                db = self._state.db
                with db_transaction.atomic(using=db, savepoint=True):
                    self._crear_registro_libro_iva_simple()
            except Exception:
                import logging
                logging.getLogger(__name__).warning(
                    f"libro_iva_simple_failed_for_sale_{self.id}", exc_info=True
                )

            # Emitir factura AFIP automáticamente si está configurado y la venta está confirmada
            # Solo si skip_afip_call_on_save es False (evita recursión)
            # Solo si ya hay detalles cargados para evitar emitir comprobantes vacíos
            if not skip_afip and self.status == 'confirmed' and not self.is_budget and not self.afip_cae and self.detsale_set.exists():
                import logging
                logger = logging.getLogger(__name__)
                logger.info("afip_auto_emit_triggered", extra={
                    'sale_id': self.id,
                    'company_id': self.company_id,
                    'status': self.status,
                    'is_budget': self.is_budget,
                    'afip_cae': self.afip_cae
                })
                try:
                    from django.db import transaction as db_transaction
                    db = self._state.db
                    with db_transaction.atomic(using=db, savepoint=True):
                        self.emitir_factura_afip(skip_afip_call_on_save=True)
                except Exception as afip_err:
                    logger.warning(f"afip_auto_emit_failed_for_sale_{self.id}: {afip_err}", exc_info=True)

    def emitir_factura_afip(self, user=None, skip_afip_call_on_save=False):
        """
        Emite la factura electrónica AFIP para esta venta usando el servicio AfipService.

        Args:
            user: Usuario que está emitiendo la factura (opcional, para validación de empresa)
            skip_afip_call_on_save: Si es True, evita recursión al guardar errores
        """
        import logging
        logger = logging.getLogger(__name__)

        try:
            from core.erp.services.afip_service import AfipService

            logger.info("afip_invoice_using_service", extra={
                'sale_id': self.id,
                'sale_company_id': self.company_id
            })

            # Inicializar servicio AFIP
            afip_service = AfipService(company_id=self.company_id)

            # Emitir factura usando el servicio
            success, result = afip_service.emitir_factura(self, user=user)

            if not success:
                logger.error("afip_invoice_service_failed", extra={
                    'sale_id': self.id,
                    'error': result.get('error')
                })
                # Cualquier fallo de AFIP (congestion, sin conexion, error de datos)
                # se marca como contingencia para reintentar mas tarde
                self.afip_error = result.get('error', 'Error desconocido')
                self.afip_contingencia = True
                self.afip_contingencia_fecha = timezone.now()
                self.afip_pendiente_autorizacion = True
                self.save(update_fields=['afip_error', 'afip_contingencia', 'afip_contingencia_fecha', 'afip_pendiente_autorizacion'], skip_afip_call_on_save=True)
                return False

            # Guardar resultado AFIP
            self.afip_cae = result.get('cae', '')

            # Convertir vencimiento a date si viene como string 'YYYY-MM-DD'
            cae_vto_raw = result.get('cae_vto')
            if isinstance(cae_vto_raw, str):
                try:
                    from datetime import datetime
                    self.afip_cae_vto = datetime.strptime(cae_vto_raw, '%Y-%m-%d').date()
                except Exception:
                    self.afip_cae_vto = None
            else:
                self.afip_cae_vto = cae_vto_raw

            self.afip_error = ''
            self.afip_contingencia = False
            self.afip_pendiente_autorizacion = False

            # Actualizar número de comprobante si está disponible
            if result.get('voucher_number'):
                self.afip_voucher_number = result.get('voucher_number')

            # Generar QR con datos del comprobante
            try:
                config_obj = afip_service.get_afip_config_obj()
                punto_venta = afip_service.get_punto_venta()
                if config_obj and self.afip_cae and self.afip_voucher_number:
                    qr = self._generate_afip_qr(config_obj, self.afip_voucher_number, punto_venta)
                    self.afip_qr = qr or ''
                else:
                    self.afip_qr = ''
            except Exception as e:
                logger.warning("afip_qr_generation_failed", extra={'sale_id': self.id, 'error': str(e)})
                self.afip_qr = ''

            self.save(update_fields=['afip_cae', 'afip_cae_vto', 'afip_qr', 'afip_error', 'afip_voucher_number', 'afip_contingencia', 'afip_pendiente_autorizacion'], skip_afip_call_on_save=True)

            # Actualizar Libro IVA con datos reales de AFIP
            self._crear_registro_libro_iva(config_obj, punto_venta, self.afip_voucher_number)

            logger.info("afip_invoice_service_success", extra={
                'sale_id': self.id,
                'cae': self.afip_cae,
                'cae_vto': str(self.afip_cae_vto) if self.afip_cae_vto else None
            })

            return True

        except ImportError:
            logger.error("afip_service_not_available", extra={'sale_id': self.id})
            self.afip_error = "Servicio AFIP no disponible"
            self.save(update_fields=['afip_error'], skip_afip_call_on_save=True)
            return False
        except Exception as e:
            logger.error("afip_invoice_service_exception", extra={
                'sale_id': self.id,
                'error': str(e)
            })
            # Error imprevisto (sin conexion, certificado, etc): contingencia
            self.afip_error = str(e)
            self.afip_contingencia = True
            self.afip_contingencia_fecha = timezone.now()
            self.afip_pendiente_autorizacion = True
            self.save(update_fields=['afip_error', 'afip_contingencia', 'afip_contingencia_fecha', 'afip_pendiente_autorizacion'], skip_afip_call_on_save=True)
            return False

    def _calcular_valores_libro_iva(self):
        """Calcula el desglose de IVA, neto gravado, exento y no gravado."""
        iva_21 = 0.0
        iva_10_5 = 0.0
        iva_27 = 0.0
        iva_2_5 = 0.0
        iva_0 = 0.0
        neto_gravado = 0.0
        neto_no_gravado = 0.0
        neto_exento = 0.0

        # Preferir SaleVatBreakdown; sino calcular desde DetSale
        breakdowns = list(self.vat_breakdowns.all())
        if breakdowns:
            for vat_breakdown in breakdowns:
                vat_rate = float(vat_breakdown.vat_rate)
                vat_amount = float(vat_breakdown.vat_amount)
                taxable_base = float(vat_breakdown.taxable_base)
                code = vat_breakdown.vat_code

                if code == '9' or (code != '3' and abs(vat_rate) < 0.1):
                    neto_no_gravado += taxable_base
                elif code == '3' or abs(vat_rate) < 0.1:
                    neto_exento += taxable_base
                    iva_0 += 0.0
                else:
                    neto_gravado += taxable_base
                    if abs(vat_rate - 21) < 0.1:
                        iva_21 += vat_amount
                    elif abs(vat_rate - 10.5) < 0.1:
                        iva_10_5 += vat_amount
                    elif abs(vat_rate - 27) < 0.1:
                        iva_27 += vat_amount
                    elif abs(vat_rate - 2.5) < 0.1:
                        iva_2_5 += vat_amount
        else:
            for det in self.detsale_set.all():
                if det.subtotal and det.subtotal > 0:
                    iva_rate = (float(det.iva_amount) / float(det.subtotal)) * 100
                else:
                    iva_rate = 0
                vat_amount = float(det.iva_amount)
                taxable_base = float(det.subtotal)
                code = det.prod.vat_code if det.prod else '5'

                if code == '9' or (code != '3' and abs(iva_rate) < 0.1):
                    neto_no_gravado += taxable_base
                elif code == '3' or abs(iva_rate) < 0.1:
                    neto_exento += taxable_base
                    iva_0 += 0.0
                else:
                    neto_gravado += taxable_base
                    if abs(iva_rate - 21) < 0.1:
                        iva_21 += vat_amount
                    elif abs(iva_rate - 10.5) < 0.1:
                        iva_10_5 += vat_amount
                    elif abs(iva_rate - 27) < 0.1:
                        iva_27 += vat_amount
                    elif abs(iva_rate - 2.5) < 0.1:
                        iva_2_5 += vat_amount

        return {
            'iva_21': iva_21,
            'iva_10_5': iva_10_5,
            'iva_27': iva_27,
            'iva_2_5': iva_2_5,
            'iva_0': iva_0,
            'neto_gravado': neto_gravado,
            'neto_no_gravado': neto_no_gravado,
            'neto_exento': neto_exento,
        }

    def _get_aplicacion_iva_cliente(self):
        condicion_iva = self.cli.condicion_iva if self.cli else 'CF'
        if condicion_iva == 'RI':
            return 3  # Gravado
        if condicion_iva == 'M':
            return 2  # Exento
        return 3  # Gravado por defecto

    def _crear_registro_libro_iva_simple(self):
        """
        Crea o actualiza un registro en el Libro IVA para ventas sin factura AFIP.
        """
        self._crear_registro_libro_iva(None, None, None)

    def _crear_registro_libro_iva(self, config_obj, punto_venta, nro_cbte):
        """
        Crea o actualiza un registro en el Libro IVA para ventas.
        Usa SaleVatBreakdown para obtener el desglose de IVA por alícuota.
        """
        from .models import LibroIvaRegistro

        try:
            valores = self._calcular_valores_libro_iva()
            condicion_iva = self.cli.condicion_iva if self.cli else 'CF'
            aplicacion_iva = self._get_aplicacion_iva_cliente()

            total_libro_iva = (
                valores['neto_gravado'] + valores['neto_no_gravado'] + valores['neto_exento'] +
                valores['iva_21'] + valores['iva_10_5'] + valores['iva_27'] + valores['iva_2_5'] + valores['iva_0']
            )

            if config_obj:
                tipo_map = {1: 1, 6: 6, 11: 11}
                tipo_comprobante_libro = tipo_map.get(config_obj.tipo_comprobante, 6)
            else:
                tipo_map = {'A': 1, 'B': 6, 'C': 11, 'X': 99}
                tipo_comprobante_libro = tipo_map.get(self.invoice_type, 6)

            if punto_venta is None:
                if self.invoice_number:
                    punto_venta = int(self.invoice_pos) if self.invoice_pos else 1
                else:
                    punto_venta = 1

            if nro_cbte is None:
                if self.invoice_number:
                    nro_cbte = int(self.invoice_number)
                else:
                    nro_cbte = self.id

            defaults = {
                'company': self.company,
                'tipo_registro': 'venta',
                'fecha': local_date(self.date_joined),
                'tipo_comprobante': tipo_comprobante_libro,
                'punto_venta': punto_venta,
                'numero_comprobante': nro_cbte,
                'cuit_emisor': (self.company.cuit or config_obj.cuit if config_obj and config_obj.cuit else self.company.cuit) if self.company else '',
                'cuit_receptor': self.cli.cuit_cuil if self.cli else None,
                'razon_social': f"{self.cli.names} {self.cli.surnames or ''}".strip() if self.cli else 'Consumidor Final',
                'condicion_iva': condicion_iva,
                'aplicacion_iva': aplicacion_iva,
                'neto_gravado': valores['neto_gravado'],
                'neto_no_gravado': valores['neto_no_gravado'],
                'neto_exento': valores['neto_exento'],
                'iva_21': valores['iva_21'],
                'iva_10_5': valores['iva_10_5'],
                'iva_27': valores['iva_27'],
                'iva_2_5': valores['iva_2_5'],
                'iva_0': valores['iva_0'],
                'impuesto_interno': 0,
                'total': total_libro_iva,
                'cae': self.afip_cae or '',
                'cae_vto': self.afip_cae_vto,
                'sale': self,
            }

            db = self._state.db
            LibroIvaRegistro.objects.using(db).update_or_create(
                sale=self,
                defaults=defaults
            )
        except Exception as e:
            # No fallar la venta si falla el registro del libro IVA
            import logging
            logger = logging.getLogger(__name__)
            logger.error("libro_iva_error", extra={
                'sale_id': self.id,
                'error': str(e)
            })

    def _crear_movimiento_cuenta_corriente(self, config_obj, punto_venta, nro_cbte):
        """
        Crea automáticamente un movimiento en la cuenta corriente del cliente.
        """
        from .models import CuentaCorrienteCliente

        try:
            # Obtener el último saldo del cliente
            ultimo_movimiento = CuentaCorrienteCliente.objects.filter(
                client=self.cli,
                company=self.company
            ).order_by('-fecha', '-created_at').first()

            saldo_anterior = ultimo_movimiento.saldo if ultimo_movimiento else 0

            # Crear movimiento de venta (débito)
            tipo_map = {1: 'A', 6: 'B', 11: 'C'}
            tipo_letra = tipo_map.get(config_obj.tipo_comprobante, 'B') if config_obj else 'B'

            descripcion = f"Factura {tipo_letra} {punto_venta:04d}-{nro_cbte:08d}"

            from decimal import Decimal
            CuentaCorrienteCliente.objects.create(
                company=self.company,
                client=self.cli,
                tipo_movimiento='venta',
                fecha=local_date(self.date_joined),
                descripcion=descripcion,
                debe=float(self.total),
                haber=0,
                saldo=saldo_anterior + Decimal(str(self.total)),
                sale=self
            )
        except Exception as e:
            # No fallar la factura si falla el movimiento de cuenta corriente
            print(f"Error creando movimiento cuenta corriente: {e}")

    def _crear_asiento_contable(self, config_obj, punto_venta, nro_cbte):
        """
        Crea automáticamente un asiento contable básico para la venta.
        """
        from .models import AsientoContable

        try:
            tipo_map = {1: 'A', 6: 'B', 11: 'C'}
            tipo_letra = tipo_map.get(config_obj.tipo_comprobante, 'B') if config_obj else 'B'

            descripcion = f"Venta - Factura {tipo_letra} {punto_venta:04d}-{nro_cbte:08d}"

            # Asiento contable básico: Debe = Total venta, Haber = Total venta (equilibrado)
            AsientoContable.objects.create(
                company=self.company,
                tipo_asiento='venta',
                fecha=local_date(self.date_joined),
                descripcion=descripcion,
                debe_total=float(self.total),
                haber_total=float(self.total),
                sale=self
            )
        except Exception as e:
            # No fallar la factura si falla el asiento contable
            print(f"Error creando asiento contable: {e}")

    def _generate_afip_qr(self, config_obj, nro_cbte, punto_venta):
        """
        Genera el código QR de AFIP como base64 PNG.
        El QR contiene una URL con los datos del comprobante codificados en base64.
        """
        import base64
        import json as json_mod
        import io
        try:
            # Construir el payload según especificación AFIP
            cuit_clean = str(config_obj.cuit or self.company.cuit or '').replace('-', '')
            fecha_cbte = local_date(self.date_joined).strftime('%Y-%m-%d')

            # Tipo y número de documento del receptor
            if self.cli and self.cli.cuit_cuil:
                doc_tipo = 80  # CUIT
                doc_nro = int(str(self.cli.cuit_cuil).replace('-', ''))
            elif self.cli and self.cli.dni:
                doc_tipo = 96  # DNI
                doc_nro = int(str(self.cli.dni).replace('-', ''))
            else:
                doc_tipo = 99  # Sin documento
                doc_nro = 0

            payload = {
                "ver": 1,
                "fecha": fecha_cbte,
                "cuit": int(cuit_clean) if cuit_clean else 0,
                "ptoVta": punto_venta,  # Usar punto de venta de AfipPuntoVenta
                "tipoCmp": config_obj.tipo_comprobante,
                "nroCmp": nro_cbte,
                "importe": float(self.total),
                "moneda": "PES",
                "ctz": 1,
                "tipoDocRec": doc_tipo,
                "nroDocRec": doc_nro,
                "tipoCodAut": "E",
                "codAut": int(self.afip_cae) if self.afip_cae else 0,
            }

            # Codificar payload en base64
            payload_json = json_mod.dumps(payload, separators=(',', ':'))
            payload_b64 = base64.b64encode(payload_json.encode('utf-8')).decode('utf-8')

            # URL del QR de AFIP
            qr_url = f"https://www.afip.gob.ar/fe/qr/?p={payload_b64}"

            # Generar imagen QR
            import qrcode
            qr = qrcode.QRCode(
                version=1,
                error_correction=qrcode.constants.ERROR_CORRECT_M,
                box_size=6,
                border=2,
            )
            qr.add_data(qr_url)
            qr.make(fit=True)

            img = qr.make_image(fill_color='black', back_color='white')
            buffer = io.BytesIO()
            img.save(buffer, format='PNG')
            qr_b64 = base64.b64encode(buffer.getvalue()).decode('utf-8')

            return f"data:image/png;base64,{qr_b64}"

        except Exception as e:
            import logging
            logging.getLogger('erp').error(f"Error generando QR AFIP: {e}")
            return None

    def next_sequential_for_pos_type(self):
        """
        Genera número de factura secuencial consultando primero el servidor
        para mantener numeración unificada entre todos los POS.
        Usa MAX() para obtener el número más alto real, no el último registro.
        """
        try:
            # Intentar obtener el número MÁXIMO del servidor primero
            from django.db import connections
            with connections['remote'].cursor() as cursor:
                cursor.execute('''
                    SELECT MAX(invoice_number) 
                    FROM erp_sale 
                    WHERE company_id = %s AND invoice_pos = %s AND invoice_type = %s AND invoice_number IS NOT NULL
                ''', [self.company_id, self.invoice_pos, self.invoice_type])
                
                result = cursor.fetchone()
                max_server_number = result[0] if result and result[0] else None
                
                if max_server_number:
                    try:
                        seq = int(max_server_number.split('-')[-1]) + 1
                    except Exception:
                        seq = 1
                else:
                    seq = 1
                    
                return f"{self.invoice_pos}-{self.invoice_type}-{seq:08d}"
                
        except Exception:
            # Fallback a lógica actual local si hay error de conexión
            last = Sale.objects.filter(
                company_id=self.company_id,
                invoice_pos=self.invoice_pos, 
                invoice_type=self.invoice_type, 
                invoice_number__isnull=False
            ).order_by('-id').first()
            
            if last and last.invoice_number:
                try:
                    seq = int(last.invoice_number.split('-')[-1]) + 1
                except Exception:
                    seq = 1
            else:
                seq = 1
                
            return f"{self.invoice_pos}-{self.invoice_type}-{seq:08d}"

    def toJSON(self):
        item = model_to_dict(self, exclude=['date_creation', 'date_updated', 'user_creation', 'user_updated'])
        item['cli'] = (self.cli.names if self.cli else 'Anónimo')
        # Formatear la fecha sin conversión de zona horaria (Django ya maneja esto)
        try:
            # Usar timezone.localtime para convertir a la zona horaria local configurada
            local_dt = timezone.localtime(self.date_joined)
            item['date_joined'] = local_dt.strftime('%Y-%m-%d %H:%M:%S')
            item['date_joined_display'] = local_dt.strftime('%d-%m-%Y %H:%M')
        except Exception as e:
            # Fallback si hay error
            item['date_joined'] = self.date_joined.strftime('%Y-%m-%d %H:%M:%S') if self.date_joined else ''
            item['date_joined_display'] = self.date_joined.strftime('%d-%m-%Y %H:%M') if self.date_joined else ''
        
        # Formatear valores monetarios como strings para consistencia
        item['subtotal'] = format(self.subtotal, '.2f')
        item['iva'] = format(self.iva, '.2f')
        item['total'] = format(self.total, '.2f')
        item['payment_method'] = {'id': self.payment_method, 'name': self.get_payment_method_display()}
        # Incluir detalles de pago combinado si existen
        if hasattr(self, 'payment_details') and self.payment_details:
            item['payment_details'] = self.payment_details
        else:
            item['payment_details'] = []
        item['invoice_number'] = self.invoice_number or ''
        item['invoice_pos'] = self.invoice_pos or ''
        item['invoice_type'] = self.invoice_type or ''
        item['is_invoiced'] = self.is_invoiced
        item['local_uuid'] = self.local_uuid or ''
        item['source'] = self.source or ''
        item['synced_to_server'] = self.synced_to_server
        item['synced_at'] = self.synced_at.strftime('%Y-%m-%d %H:%M:%S') if self.synced_at else ''
        item['det'] = [i.toJSON() for i in self.detsale_set.all()]
        return item

    class Meta:
        verbose_name = 'Venta'
        verbose_name_plural = 'Ventas'
        ordering = ['id']


class SaleVatBreakdown(models.Model):
    """Apertura de alícuotas de IVA por venta para Libro IVA Digital"""
    VAT_CODE_CHOICES = (
        ('5', '21%'),
        ('4', '10.5%'),
        ('6', '27%'),
        ('3', '0% (Exento)'),
        ('2', '2.5%'),
        ('8', '5%'),
        ('9', 'No gravado'),
    )
    
    sale = models.ForeignKey(Sale, on_delete=models.CASCADE, related_name='vat_breakdowns')
    vat_code = models.CharField(max_length=1, choices=VAT_CODE_CHOICES, verbose_name='Código AFIP')
    vat_rate = models.DecimalField(max_digits=5, decimal_places=2, verbose_name='Tasa IVA (%)')
    taxable_base = models.DecimalField(max_digits=12, decimal_places=2, verbose_name='Base imponible')
    vat_amount = models.DecimalField(max_digits=12, decimal_places=2, verbose_name='Monto IVA')
    synced_to_server = models.BooleanField(default=False, verbose_name='Sincronizado con servidor')
    local_uuid = models.CharField(max_length=64, blank=True, null=True, db_index=True, verbose_name='UUID local')
    synced_at = models.DateTimeField(blank=True, null=True, verbose_name='Fecha de sincronización')

    def __str__(self):
        return f"{self.sale.id} - {self.get_vat_code_display()}: ${self.taxable_base} + ${self.vat_amount}"

    class Meta:
        verbose_name = 'Apertura de IVA'
        verbose_name_plural = 'Aperturas de IVA'
        unique_together = ['sale', 'vat_code']

    def toJSON(self):
        item = model_to_dict(self, exclude=['sale'])
        item['vat_code_display'] = self.get_vat_code_display()
        item['taxable_base'] = format(self.taxable_base, '.2f') if self.taxable_base is not None else '0.00'
        item['vat_amount'] = format(self.vat_amount, '.2f') if self.vat_amount is not None else '0.00'
        item['vat_rate'] = format(self.vat_rate, '.2f') if self.vat_rate is not None else '0.00'
        return item


class DetSale(models.Model):
    sale = models.ForeignKey(Sale, on_delete=models.CASCADE)
    prod = models.ForeignKey(Product, on_delete=models.CASCADE)
    price = models.DecimalField(default=0.00, max_digits=9, decimal_places=2)
    cant = models.DecimalField(default=0, max_digits=9, decimal_places=3)
    subtotal = models.DecimalField(default=0.00, max_digits=9, decimal_places=2)
    iva_amount = models.DecimalField(default=0.00, max_digits=9, decimal_places=2, verbose_name='Monto IVA')

    def __str__(self):
        return self.prod.name
    
    def toJSON(self):
        item = model_to_dict(self, exclude=['date_creation', 'date_updated', 'user_creation', 'user_updated'])
        item['prod'] = self.prod.toJSON() if self.prod else {}
        item['cant'] = float(self.cant)
        item['subtotal'] = float(self.subtotal)
        item['iva_amount'] = float(self.iva_amount)
        return item
    
    def calculate_iva_amount(self):
        """Calcular el monto de IVA para este detalle"""
        if self.prod and self.prod.iva_rate:
            # Calcular IVA basado en el subtotal
            iva_rate = Decimal(str(self.prod.iva_rate))
            # Normalizar rate: si es mayor que 1, tratarlo como porcentaje (21 -> 0.21)
            if iva_rate > Decimal('1.0'):
                iva_rate = iva_rate / Decimal('100.0')
            subtotal_decimal = Decimal(str(self.subtotal))
            return (subtotal_decimal * iva_rate).quantize(Decimal('0.01'))
        return Decimal('0.00')
    
    def save(self, *args, **kwargs):        # Calcular el monto de IVA automáticamente
        self.iva_amount = self.calculate_iva_amount()
        super().save(*args, **kwargs)

    class Meta:
        verbose_name = 'Detalle de Venta'
        verbose_name_plural = 'Detalle de Ventas'
        ordering = ['id']


class MercadoPagoConfig(models.Model):
    MODE_CHOICES = (
        ('sandbox', 'Sandbox'),
        ('prod', 'Producción'),
    )

    company = models.OneToOneField(Company, on_delete=models.CASCADE, related_name='mp_config', verbose_name='Empresa')
    name = models.CharField(max_length=150, verbose_name='Nombre de configuración', blank=True, null=True)
    access_token = models.CharField(max_length=255, verbose_name='Access Token')
    public_key = models.CharField(max_length=255, verbose_name='Public Key', blank=True, null=True)
    enabled = models.BooleanField(default=False, verbose_name='Habilitado')
    mode = models.CharField(max_length=10, choices=MODE_CHOICES, default='sandbox', verbose_name='Modo')
    collector_id = models.CharField(max_length=30, blank=True, null=True, verbose_name='Collector/User ID MP')
    store_id = models.CharField(max_length=30, blank=True, null=True, verbose_name='Sucursal MP (store_id)')
    pos_external_id = models.CharField(max_length=60, blank=True, null=True, verbose_name='Caja MP (pos external_id)')

    def __str__(self):
        base = self.name or f"Credenciales MP {self.company.name}" if self.company_id else 'Credenciales MP'
        return base

    class Meta:
        verbose_name = 'Configuración Mercado Pago'
        verbose_name_plural = 'Configuraciones Mercado Pago'
        ordering = ['company_id']


class MpQrOrder(models.Model):
    STATUS_CHOICES = (
        ('pending', 'Esperando pago'),
        ('paid', 'Pagada'),
        ('cancelled', 'Cancelada'),
        ('expired', 'Expirada'),
        ('error', 'Error'),
    )

    company = models.ForeignKey(Company, on_delete=models.CASCADE, verbose_name='Empresa')
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, verbose_name='Creada por')
    sale = models.ForeignKey('Sale', on_delete=models.SET_NULL, null=True, blank=True, related_name='mp_qr_orders', verbose_name='Venta asociada')
    MODE_CHOICES = (
        ('instore', 'QR de caja (Instore)'),
        ('preference', 'QR a checkout web'),
    )

    external_reference = models.CharField(max_length=64, unique=True, verbose_name='Referencia externa')
    mode = models.CharField(max_length=12, choices=MODE_CHOICES, default='instore', verbose_name='Modo de cobro')
    in_store_order_id = models.CharField(max_length=64, blank=True, null=True, verbose_name='Order ID MP')
    preference_id = models.CharField(max_length=64, blank=True, null=True, verbose_name='Preference ID MP')
    init_point = models.URLField(blank=True, null=True, verbose_name='Link de pago (modo preferencia)')
    qr_data = models.TextField(blank=True, null=True, verbose_name='Datos del QR (EMV)')
    total = models.DecimalField(max_digits=12, decimal_places=2, default=0, verbose_name='Total')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    created_at = models.DateTimeField(auto_now_add=True)
    paid_at = models.DateTimeField(blank=True, null=True)

    def __str__(self):
        return f"MpQrOrder {self.external_reference} - {self.company} - {self.get_status_display()}"


class PaymentLink(models.Model):
    """Link de pago de Mercado Pago (Checkout Pro) generado desde un presupuesto.
    El cliente paga el total exacto; al confirmarse el pago el presupuesto
    queda marcado 'pagado' y el vendedor lo convierte en venta."""
    STATUS_CHOICES = (
        ('pending', 'Pendiente'),
        ('paid', 'Pagado'),
        ('cancelled', 'Cancelado'),
        ('expired', 'Expirado'),
    )

    company = models.ForeignKey(Company, on_delete=models.CASCADE, verbose_name='Empresa')
    sale = models.ForeignKey('Sale', on_delete=models.CASCADE, related_name='payment_links', verbose_name='Presupuesto')
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, verbose_name='Creado por')
    external_reference = models.CharField(max_length=64, unique=True, verbose_name='Referencia externa')
    preference_id = models.CharField(max_length=64, blank=True, null=True, verbose_name='Preference ID MP')
    payment_id = models.CharField(max_length=50, blank=True, null=True, verbose_name='ID de pago MP')
    init_point = models.URLField(blank=True, null=True, verbose_name='Link de pago')
    total = models.DecimalField(max_digits=12, decimal_places=2, default=0, verbose_name='Total')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    created_at = models.DateTimeField(auto_now_add=True)
    paid_at = models.DateTimeField(blank=True, null=True)

    def __str__(self):
        return f"PaymentLink {self.external_reference} - {self.get_status_display()}"

    class Meta:
        verbose_name = 'Orden QR Mercado Pago'
        verbose_name_plural = 'Órdenes QR Mercado Pago'
        ordering = ['-created_at']


class QuickOrder(models.Model):
    STATUS_CHOICES = (
        ('pending', 'Pendiente'),
        ('paid', 'Pagada'),
        ('cancelled', 'Cancelada'),
    )

    company = models.ForeignKey(Company, on_delete=models.CASCADE, verbose_name='Empresa', null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    preference_id = models.CharField(max_length=64, blank=True, null=True, verbose_name='Preference ID MP')
    init_point = models.URLField(blank=True, null=True)
    total = models.DecimalField(default=0.00, max_digits=9, decimal_places=2)
    currency = models.CharField(max_length=5, default='ARS')
    items = models.JSONField(default=list, verbose_name='Items del carrito')

    def __str__(self):
        return f"QuickOrder #{self.id} - {self.company} - {self.status}"

    class Meta:
        verbose_name = 'Orden rápida'
        verbose_name_plural = 'Órdenes rápidas'
        ordering = ['-created_at']


# Choices para motivos recurrentes de gastos
EXPENSE_RECURRING_REASONS = [
    ('alquiler', 'Alquiler'),
    ('habilitacion_comercial', 'Habilitación comercial'),
    ('boletas_luz', 'Boletas de luz'),
    ('servicio_internet', 'Servicio de internet'),
    ('bidon_agua', 'Bidón de agua'),
    ('combustible', 'Combustible'),
    ('comision_ventas', 'Comisión de ventas'),
    ('bolserios', 'Bolseríos'),
    ('libreria', 'Librería'),
    ('otro', 'Otro'),
]

EXPENSE_PAYMENT_METHOD_CHOICES = (
    ('efectivo', 'Efectivo'),
    ('transferencia', 'Transferencia'),
    ('mercadopago', 'MercadoPago'),
    ('tarjeta', 'Tarjeta'),
    ('cheque', 'Cheque'),
    ('otro', 'Otro'),
)

class Expense(models.Model):
    company = models.ForeignKey(Company, on_delete=models.CASCADE, verbose_name='Empresa', null=True, blank=True)
    supplier = models.ForeignKey('Supplier', on_delete=models.SET_NULL, null=True, blank=True, verbose_name='Proveedor')
    date = models.DateField(default=datetime.now, verbose_name='Fecha')
    time = models.TimeField(default=datetime.now, verbose_name='Hora', blank=True, null=True)
    description = models.CharField(max_length=255, verbose_name='Descripción', blank=True, null=True)
    recurring_reason = models.CharField(max_length=30, choices=EXPENSE_RECURRING_REASONS, blank=True, null=True, verbose_name='Motivo recurrente')
    amount = models.DecimalField(default=0.00, max_digits=12, decimal_places=2, verbose_name='Importe')
    payment_method = models.CharField(max_length=20, choices=EXPENSE_PAYMENT_METHOD_CHOICES, default='efectivo', verbose_name='Método de pago')
    payer = models.CharField(max_length=150, verbose_name='Pagado por', blank=True, null=True)
    receipt = models.FileField(upload_to='expenses/%Y/%m/%d', null=True, blank=True, verbose_name='Comprobante (PDF/Imagen)')
    synced_to_server = models.BooleanField(default=False, verbose_name='Sincronizado con servidor')
    local_uuid = models.CharField(max_length=64, blank=True, null=True, db_index=True, verbose_name='UUID local', help_text='UUID para sincronización (índice para búsquedas rápidas)')
    local_expense_id = models.PositiveIntegerField(blank=True, null=True, verbose_name='ID de gasto local', help_text='ID del gasto en la base de datos local para evitar duplicados')
    source = models.CharField(max_length=20, blank=True, null=True, verbose_name='Origen', help_text='Origen del gasto (local_pos, web, etc.)')
    synced_at = models.DateTimeField(blank=True, null=True, verbose_name='Fecha de sincronización')
    is_active = models.BooleanField(default=True, verbose_name='Activo')

    def __str__(self):
        base = self.description or 'Gasto'
        return f"{base} - {self.amount}"

    def save(self, *args, **kwargs):
        if not self.company_id:
            user = get_current_user()
            if user and not user.is_anonymous:
                self.company_id = getattr(user, 'company_id', None)
        
        # Si la descripción está vacía y hay un motivo recurrente, usar el motivo como descripción
        if not self.description and self.recurring_reason:
            reason_dict = dict(EXPENSE_RECURRING_REASONS)
            self.description = reason_dict.get(self.recurring_reason, self.recurring_reason)
        
        # Generar local_uuid para nuevos gastos locales
        if not self.pk and not self.local_uuid:
            import uuid
            self.local_uuid = f"expense_{uuid.uuid4().hex}"
            self.source = 'local_pos'
        
        super().save(*args, **kwargs)

    def get_receipt_url(self):
        if self.receipt:
            return f"{MEDIA_URL}{self.receipt}"
        return None

    def toJSON(self):
        item = model_to_dict(self, exclude=['date_creation', 'date_updated', 'user_creation', 'user_updated'])
        item['supplier'] = (self.supplier.name if self.supplier_id else None)
        item['supplier_id'] = self.supplier_id
        item['date'] = self.date.strftime('%Y-%m-%d') if self.date else None
        item['time'] = self.time.strftime('%H:%M') if self.time else None
        item['amount'] = format(self.amount, '.2f') if self.amount is not None else '0.00'
        item['receipt_url'] = self.get_receipt_url()
        return item

    class Meta:
        verbose_name = 'Gasto/Compra'
        verbose_name_plural = 'Gastos/Compras'
        ordering = ['-date', '-id']


class AutoSyncConfig(models.Model):
    """Configuración local del intervalo de sincronización automática del POS.

    Se guarda en segundos, pero se mostrará en minutos en el formulario.
    """

    interval_seconds = models.PositiveIntegerField(default=300, verbose_name='Intervalo de sync (segundos)')

    def __str__(self):
        return f"Intervalo sync: {self.interval_seconds}s"

    class Meta:
        verbose_name = 'Configuración de sync automática'
        verbose_name_plural = 'Configuración de sync automática'


class SyncLog(models.Model):
    """Historial de sincronizaciones POS -> servidor.

    Se guarda en la BD del servidor (default en producción, 'remote' cuando se escribe desde el POS).
    """

    created_at = models.DateTimeField(auto_now_add=True, verbose_name='Fecha y hora')
    node_name = models.CharField(max_length=100, verbose_name='Nodo / POS', blank=True, null=True)
    success = models.BooleanField(default=True, verbose_name='Éxito')
    message = models.TextField(blank=True, null=True, verbose_name='Resumen')

    class Meta:
        verbose_name = 'Historial de sincronización'
        verbose_name_plural = 'Historial de sincronización'
        ordering = ['-created_at']

    def __str__(self):
        status = 'OK' if self.success else 'ERROR'
        return f"[{status}] {self.created_at:%Y-%m-%d %H:%M} - {self.node_name or 'POS'}"


class CashRegister(models.Model):
    PAYMENT_TYPES = (
        ('cash', 'Efectivo'),
        ('card', 'Tarjeta'),
        ('transfer', 'Transferencia'),
        ('mp', 'Mercado Pago'),
        ('other', 'Otro'),
    )

    company = models.ForeignKey(Company, on_delete=models.CASCADE, verbose_name='Empresa')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, verbose_name='Usuario')
    date = models.DateField(verbose_name='Fecha')
    opening_balance = models.DecimalField(max_digits=12, decimal_places=2, default=0, verbose_name='Saldo inicial')
    closing_balance = models.DecimalField(max_digits=12, decimal_places=2, default=0, verbose_name='Saldo final')
    cash_sales = models.DecimalField(max_digits=12, decimal_places=2, default=0, verbose_name='Ventas en efectivo')
    card_sales = models.DecimalField(max_digits=12, decimal_places=2, default=0, verbose_name='Ventas con tarjeta')
    transfer_sales = models.DecimalField(max_digits=12, decimal_places=2, default=0, verbose_name='Ventas por transferencia')
    mp_sales = models.DecimalField(max_digits=12, decimal_places=2, default=0, verbose_name='Ventas por Mercado Pago')
    expenses = models.DecimalField(max_digits=12, decimal_places=2, default=0.00, verbose_name='Gastos')
    cash_expenses = models.DecimalField(max_digits=12, decimal_places=2, default=0.00, verbose_name='Gastos en efectivo')
    transfer_expenses = models.DecimalField(max_digits=12, decimal_places=2, default=0.00, verbose_name='Gastos por transferencia')
    mp_expenses = models.DecimalField(max_digits=12, decimal_places=2, default=0.00, verbose_name='Gastos por Mercado Pago')
    card_expenses = models.DecimalField(max_digits=12, decimal_places=2, default=0.00, verbose_name='Gastos con tarjeta')
    cheque_expenses = models.DecimalField(max_digits=12, decimal_places=2, default=0.00, verbose_name='Gastos con cheque')
    other_expenses = models.DecimalField(max_digits=12, decimal_places=2, default=0.00, verbose_name='Otros gastos')
    notes = models.TextField(blank=True, null=True, verbose_name='Notas')
    is_closed = models.BooleanField(default=False, verbose_name='Caja cerrada')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    is_synced = models.BooleanField(default=False, verbose_name='Sincronizado')
    sync_id = models.CharField(max_length=100, blank=True, null=True)
    local_uuid = models.UUIDField(unique=True, default=None, null=True, editable=False, verbose_name='UUID local')

    class Meta:
        verbose_name = 'Cierre de caja'
        verbose_name_plural = 'Cierres de caja'
        ordering = ['-date', '-created_at']
        # unique_together = [['date', 'user', 'company']]  # Comentado por conflictos con datos existentes
        permissions = [
            ("close_cash_register", "Puede cerrar caja"),
            ("view_cash_register", "Puede ver cierres de caja"),
        ]

    def __str__(self):
        return f"Caja {self.date} - {self.user.get_full_name()}"

    def save(self, *args, **kwargs):
        # Generar local_uuid automáticamente para nuevos cierres de caja
        if not self.local_uuid:
            import uuid
            self.local_uuid = uuid.uuid4()
        super().save(*args, **kwargs)

    @property
    def total_sales(self):
        return self.cash_sales + self.card_sales + self.transfer_sales + self.mp_sales

    @property
    def total_expenses(self):
        return self.cash_expenses + self.transfer_expenses + self.mp_expenses + self.card_expenses + self.cheque_expenses + self.other_expenses

    @property
    def cash_movements_total(self):
        """Suma neta de movimientos de caja en efectivo (ingresos menos egresos)."""
        from django.db.models import Sum, Q
        movements = self.movements.filter(payment_type='cash').aggregate(
            in_total=Sum('amount', filter=Q(movement_type='in')),
            out_total=Sum('amount', filter=Q(movement_type='out'))
        )
        return (movements['in_total'] or 0) - (movements['out_total'] or 0)

    @property
    def calculated_balance(self):
        """Saldo esperado en efectivo en caja: apertura + ventas efectivo - gastos efectivo + movimientos efectivo."""
        return (self.opening_balance or 0) + (self.cash_sales or 0) - (self.cash_expenses or 0) + (self.cash_movements_total or 0)

    @property
    def difference(self):
        """Diferencia entre el saldo final registrado y el saldo esperado en efectivo."""
        return (self.closing_balance or 0) - (self.calculated_balance or 0)


class ProfitReport(models.Model):
    company = models.ForeignKey(Company, on_delete=models.CASCADE, verbose_name='Empresa')
    date_from = models.DateField(verbose_name='Fecha desde')
    date_to = models.DateField(verbose_name='Fecha hasta')
    total_sales = models.DecimalField(max_digits=12, decimal_places=2, default=0.00, verbose_name='Ventas totales')
    total_cost = models.DecimalField(max_digits=12, decimal_places=2, default=0.00, verbose_name='Costo total')
    total_profit = models.DecimalField(max_digits=12, decimal_places=2, default=0.00, verbose_name='Ganancia total')
    profit_margin = models.DecimalField(max_digits=5, decimal_places=2, default=0.00, verbose_name='Margen de ganancia (%)')
    total_products_sold = models.IntegerField(default=0, verbose_name='Productos vendidos')
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='Creado en')
    
    class Meta:
        verbose_name = 'Reporte de Ganancias'
        verbose_name_plural = 'Reportes de Ganancias'
        ordering = ['-date_from', '-created_at']
        indexes = [
            models.Index(fields=['company', 'date_from', 'date_to']),
        ]
    
    def __str__(self):
        return f"Reporte {self.company.name} ({self.date_from} - {self.date_to})"
    
    @property
    def period_type(self):
        """Determinar tipo de período (diario, mensual, personalizado)"""
        days = (self.date_to - self.date_from).days + 1
        if days == 1:
            return "Diario"
        elif days <= 31 and self.date_from.day == 1 and self.date_to.month == self.date_from.month:
            return "Mensual"
        else:
            return "Personalizado"
    
    def calculate_profit_data(self):
        """Calcular datos de ganancias para este período"""
        from django.db.models import Sum, Count, F, FloatField
        from django.db.models.functions import Coalesce
        
        # Obtener ventas del período
        sales = Sale.objects.filter(
            company=self.company,
            date_joined__date__range=[self.date_from, self.date_to],
            is_budget=False,
        )
        
        # Calcular totales
        self.total_sales = sales.aggregate(
            total=Coalesce(Sum('total'), 0)
        )['total'] or 0
        
        # Calcular costo total basado en productos vendidos
        total_cost = 0
        total_products = 0
        
        for sale in sales:
            for detail in sale.detsale_set.all():
                if detail.prod.cost_price:
                    product_cost = float(detail.prod.cost_price) * detail.cant
                    total_cost += product_cost
                    total_products += detail.cant
        
        self.total_cost = total_cost
        self.total_profit = self.total_sales - self.total_cost
        self.total_products_sold = total_products
        
        # Calcular margen de ganancia
        if self.total_cost > 0:
            self.profit_margin = (self.total_profit / self.total_cost) * 100
        else:
            self.profit_margin = 0
        
        self.save()


class CashMovement(models.Model):
    MOVEMENT_TYPES = (
        ('in', 'Ingreso'),
        ('out', 'Egreso'),
    )

    cash_register = models.ForeignKey(CashRegister, on_delete=models.CASCADE, related_name='movements')
    movement_type = models.CharField(max_length=3, choices=MOVEMENT_TYPES, verbose_name='Tipo de movimiento')
    amount = models.DecimalField(max_digits=12, decimal_places=2, verbose_name='Monto')
    description = models.CharField(max_length=255, verbose_name='Descripción')
    payment_type = models.CharField(max_length=10, choices=CashRegister.PAYMENT_TYPES, verbose_name='Tipo de pago')
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, verbose_name='Creado por')
    created_at = models.DateTimeField(auto_now_add=True)
    consignment_owner = models.CharField(max_length=150, blank=True, null=True,
                                         verbose_name='Dueño de consignación',
                                         help_text='Asignación manual del dueño al que corresponde este egreso de consignación')
    is_synced = models.BooleanField(default=False)
    sync_id = models.CharField(max_length=100, blank=True, null=True)

    class Meta:
        verbose_name = 'Movimiento de caja'
        verbose_name_plural = 'Movimientos de caja'
        ordering = ['-created_at']


# Modelos para Transferencias Internas entre POS
class InternalTransfer(models.Model):
    """Transferencia interna de productos entre puntos de venta"""
    STATUS_CHOICES = (
        ('pending', 'Pendiente'),
        ('in_transit', 'En Tránsito'),
        ('received', 'Recibido'),
        ('cancelled', 'Cancelado'),
    )
    
    origin_pos = models.CharField(max_length=5, verbose_name='POS Origen')
    destination_pos = models.CharField(max_length=5, verbose_name='POS Destino')
    company = models.ForeignKey(Company, on_delete=models.CASCADE, verbose_name='Empresa')
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, verbose_name='Creado por')
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='Fecha Creación')
    updated_at = models.DateTimeField(auto_now=True, verbose_name='Última Actualización')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending', verbose_name='Estado')
    observations = models.TextField(blank=True, verbose_name='Observaciones')
    transfer_number = models.CharField(max_length=20, unique=True, verbose_name='Número de Remito')
    synced_to_server = models.BooleanField(default=False, verbose_name='Sincronizado con servidor')
    
    def __str__(self):
        return f"Transferencia {self.transfer_number} - {self.origin_pos} → {self.destination_pos}"
    
    def save(self, *args, **kwargs):
        if not self.company_id:
            user = get_current_user()
            if user and not user.is_anonymous:
                self.company_id = getattr(user, 'company_id', None)
        
        if not self.transfer_number:
            self.transfer_number = self.generate_transfer_number()
        
        # Marcar para sincronizar si la transferencia ya existe y hay cambios
        if self.pk:
            # Verificar si hay cambios relevantes para sincronizar
            old_transfer = InternalTransfer.objects.filter(pk=self.pk).first()
            if old_transfer:
                changes = (
                    old_transfer.status != self.status or
                    old_transfer.observations != self.observations
                )
                if changes:
                    self.synced_to_server = False
        else:
            # Nueva transferencia, marcar para sincronizar
            self.synced_to_server = False
        
        super().save(*args, **kwargs)
    
    def generate_transfer_number(self):
        """Generar número correlativo de transferencia por empresa"""
        last = InternalTransfer.objects.filter(company_id=self.company_id).order_by('-id').first()
        if last and last.transfer_number:
            try:
                seq = int(last.transfer_number.split('-')[-1]) + 1
            except Exception:
                seq = 1
        else:
            seq = 1
        return f"REM-{seq:08d}"
    
    def get_total_amount(self):
        """Calcular monto total de la transferencia"""
        return sum(detail.quantity * detail.unit_price for detail in self.details.all())
    
    def toJSON(self):
        item = model_to_dict(self, exclude=['date_creation', 'date_updated', 'user_creation', 'user_updated'])
        item['created_by_name'] = self.created_by.get_full_name() or self.created_by.username
        item['company_name'] = self.company.name if self.company else None
        item['total_amount'] = self.get_total_amount()
        item['status_display'] = self.get_status_display()
        item['details'] = [detail.toJSON() for detail in self.details.all()]
        return item
    
    class Meta:
        verbose_name = 'Transferencia Interna'
        verbose_name_plural = 'Transferencias Internas'
        ordering = ['-created_at']


class InternalTransferDetail(models.Model):
    """Detalle de productos en una transferencia interna"""
    transfer = models.ForeignKey(InternalTransfer, on_delete=models.CASCADE, related_name='details', verbose_name='Transferencia')
    product = models.ForeignKey(Product, on_delete=models.CASCADE, verbose_name='Producto')
    quantity = models.DecimalField(max_digits=9, decimal_places=3, verbose_name='Cantidad')
    unit_price = models.DecimalField(max_digits=9, decimal_places=2, verbose_name='Precio Unitario')
    subtotal = models.DecimalField(max_digits=12, decimal_places=2, verbose_name='Subtotal')
    
    def __str__(self):
        return f"{self.product.name} - {self.quantity}"
    
    def save(self, *args, **kwargs):        # Calcular subtotal automáticamente
        self.subtotal = self.quantity * self.unit_price
        super().save(*args, **kwargs)
    
    def toJSON(self):
        item = model_to_dict(self, exclude=['date_creation', 'date_updated', 'user_creation', 'user_updated'])
        item['product_name'] = self.product.name
        item['product_code'] = self.product.code
        item['product_unit'] = self.product.get_unit_display()
        return item
    
    class Meta:
        verbose_name = 'Detalle de Transferencia'
        verbose_name_plural = 'Detalles de Transferencia'
        ordering = ['id']


class AfipConfig(models.Model):
    """Configuración de AFIP SDK por empresa"""
    ENVIRONMENT_CHOICES = (
        ('dev', 'Desarrollo'),
        ('prod', 'Producción'),
    )
    CONCEPTO_CHOICES = (
        (1, 'Productos'),
        (2, 'Servicios'),
        (3, 'Productos y Servicios'),
    )
    MONEDA_CHOICES = (
        ('PES', 'Pesos Argentinos'),
        ('DOL', 'Dólar Estadounidense'),
        ('EUR', 'Euro'),
        ('BRL', 'Real Brasileño'),
    )

    company = models.ForeignKey(Company, on_delete=models.CASCADE, verbose_name='Empresa', null=True, blank=True)
    cuit = models.CharField(max_length=20, verbose_name='CUIT', validators=[validate_cuit])
    access_token = models.CharField(max_length=255, verbose_name='Access Token AFIP SDK')
    clave_fiscal_username = models.CharField(max_length=100, blank=True, null=True, verbose_name='Usuario Clave Fiscal')
    clave_fiscal_password = models.CharField(max_length=100, blank=True, null=True, verbose_name='Contraseña Clave Fiscal')
    cert = models.TextField(blank=True, null=True, verbose_name='Certificado (solo producción)')
    key = models.TextField(blank=True, null=True, verbose_name='Key (solo producción)')
    environment = models.CharField(max_length=10, choices=ENVIRONMENT_CHOICES, default='dev', verbose_name='Ambiente')
    tipo_comprobante = models.IntegerField(default=6, verbose_name='Tipo de Comprobante (default: 6=Factura B)')
    concepto = models.IntegerField(default=1, choices=CONCEPTO_CHOICES, verbose_name='Concepto (1=Productos, 2=Servicios, 3=Ambos)')
    moneda = models.CharField(max_length=3, choices=MONEDA_CHOICES, default='PES', verbose_name='Moneda')
    cotizacion = models.DecimalField(max_digits=10, decimal_places=2, default=1.0, verbose_name='Cotización (si no es PES)')
    usar_contingencia = models.BooleanField(default=False, verbose_name='Usar Modo Contingencia (operar sin AFIP)')
    cbte_nro = models.IntegerField(default=0, verbose_name='Último número de comprobante emitido')
    wsfe_authorized = models.BooleanField(default=False, verbose_name='WSFE Autorizado')
    wsfe_authorized_at = models.DateTimeField(blank=True, null=True, verbose_name='Fecha de autorización WSFE')
    wsfe_automation_id = models.CharField(max_length=255, blank=True, null=True, verbose_name='ID de automatización de autorización WSFE')
    
    # Configuración de módulo fiscal físico
    FISCAL_PRINTER_CHOICES = (
        ('none', 'Sin impresora fiscal'),
        ('hasar', 'Hasar (715/615)'),
        ('epson', 'Epson TM-T88'),
    )
    fiscal_printer_enabled = models.BooleanField(default=False, verbose_name='Habilitar impresora fiscal física')
    fiscal_printer_type = models.CharField(max_length=20, choices=FISCAL_PRINTER_CHOICES, default='none', verbose_name='Tipo de impresora fiscal')
    fiscal_printer_port = models.CharField(max_length=50, blank=True, null=True, verbose_name='Puerto serial (ej: /dev/ttyUSB0)')
    fiscal_printer_baudrate = models.IntegerField(default=9600, verbose_name='Velocidad de comunicación')
    
    is_active = models.BooleanField(default=True, verbose_name='Activo')
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='Fecha de creación')
    updated_at = models.DateTimeField(auto_now=True, verbose_name='Fecha de actualización')
    
    def __str__(self):
        return f"AFIP Config - {self.company.name if self.company else 'Global'} ({self.cuit})"
    
    class Meta:
        verbose_name = 'Configuración AFIP'
        verbose_name_plural = 'Configuraciones AFIP'
        ordering = ['-is_active', 'company__name']


class AfipPuntoVenta(models.Model):
    """Puntos de venta AFIP por empresa"""
    company = models.ForeignKey(Company, on_delete=models.CASCADE, verbose_name='Empresa')
    numero = models.IntegerField(verbose_name='Número de Punto de Venta')
    descripcion = models.CharField(max_length=100, blank=True, null=True, verbose_name='Descripción')
    is_active = models.BooleanField(default=True, verbose_name='Activo')
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='Fecha de creación')

    def __str__(self):
        return f"Punto de Venta {self.numero:04d} - {self.company.name}"

    class Meta:
        verbose_name = 'Punto de Venta AFIP'
        verbose_name_plural = 'Puntos de Venta AFIP'
        unique_together = ['company', 'numero']
        ordering = ['company__name', 'numero']


class LibroIvaRegistro(models.Model):
    """Registros para Libro IVA Digital (compras y ventas)"""
    TIPO_REGISTRO_CHOICES = (
        ('compra', 'Compra'),
        ('venta', 'Venta'),
    )
    TIPO_COMPROBANTE_CHOICES = (
        (1, 'Factura A'),
        (2, 'Nota de Crédito A'),
        (3, 'Nota de Débito A'),
        (4, 'Recibo A'),
        (6, 'Factura B'),
        (7, 'Nota de Crédito B'),
        (8, 'Nota de Débito B'),
        (9, 'Recibo B'),
        (11, 'Factura C'),
        (12, 'Nota de Crédito C'),
        (13, 'Nota de Débito C'),
        (15, 'Recibo C'),
    )
    APLICACION_IVA_CHOICES = (
        (1, 'No Gravado'),
        (2, 'Exento'),
        (3, 'Gravado'),
        (4, 'Gravado - No Gravado'),
        (5, 'Gravado - Exento'),
        (6, 'Gravado - No Gravado - Exento'),
    )

    company = models.ForeignKey(Company, on_delete=models.CASCADE, verbose_name='Empresa')
    tipo_registro = models.CharField(max_length=10, choices=TIPO_REGISTRO_CHOICES, verbose_name='Tipo de Registro')
    fecha = models.DateField(verbose_name='Fecha del Comprobante')
    tipo_comprobante = models.IntegerField(choices=TIPO_COMPROBANTE_CHOICES, verbose_name='Tipo de Comprobante')
    punto_venta = models.IntegerField(verbose_name='Punto de Venta')
    numero_comprobante = models.BigIntegerField(verbose_name='Número de Comprobante')
    cuit_emisor = models.CharField(max_length=20, blank=True, null=True, verbose_name='CUIT Emisor')
    cuit_receptor = models.CharField(max_length=20, blank=True, null=True, verbose_name='CUIT Receptor')
    razon_social = models.CharField(max_length=200, blank=True, null=True, verbose_name='Razón Social')
    condicion_iva = models.CharField(max_length=2, choices=CONDICION_IVA_CHOICES, verbose_name='Condición IVA')
    aplicacion_iva = models.IntegerField(choices=APLICACION_IVA_CHOICES, default=3, verbose_name='Aplicación IVA')
    neto_gravado = models.DecimalField(max_digits=15, decimal_places=2, default=0, verbose_name='Neto Gravado')
    neto_no_gravado = models.DecimalField(max_digits=15, decimal_places=2, default=0, verbose_name='Neto No Gravado')
    neto_exento = models.DecimalField(max_digits=15, decimal_places=2, default=0, verbose_name='Neto Exento')
    iva_21 = models.DecimalField(max_digits=15, decimal_places=2, default=0, verbose_name='IVA 21%')
    iva_10_5 = models.DecimalField(max_digits=15, decimal_places=2, default=0, verbose_name='IVA 10.5%')
    iva_27 = models.DecimalField(max_digits=15, decimal_places=2, default=0, verbose_name='IVA 27%')
    iva_2_5 = models.DecimalField(max_digits=15, decimal_places=2, default=0, verbose_name='IVA 2.5%')
    iva_0 = models.DecimalField(max_digits=15, decimal_places=2, default=0, verbose_name='IVA 0%')
    impuesto_interno = models.DecimalField(max_digits=15, decimal_places=2, default=0, verbose_name='Impuesto Interno')
    total = models.DecimalField(max_digits=15, decimal_places=2, verbose_name='Total')
    cae = models.CharField(max_length=14, blank=True, null=True, verbose_name='CAE')
    cae_vto = models.DateField(blank=True, null=True, verbose_name='Vencimiento CAE')
    sale = models.ForeignKey('Sale', on_delete=models.SET_NULL, null=True, blank=True, verbose_name='Venta Relacionada')
    supplier = models.ForeignKey('Supplier', on_delete=models.SET_NULL, null=True, blank=True, verbose_name='Proveedor Relacionado')
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='Fecha de creación')
    synced_to_server = models.BooleanField(default=False, verbose_name='Sincronizado con servidor')
    local_uuid = models.CharField(max_length=64, blank=True, null=True, db_index=True, verbose_name='UUID local')
    synced_at = models.DateTimeField(blank=True, null=True, verbose_name='Fecha de sincronización')

    def __str__(self):
        return f"{self.get_tipo_registro_display()} - {self.fecha} - {self.get_tipo_comprobante_display()} {self.punto_venta:04d}-{self.numero_comprobante:08d}"

    class Meta:
        verbose_name = 'Registro Libro IVA'
        verbose_name_plural = 'Registros Libro IVA'
        ordering = ['-fecha', '-tipo_registro', 'numero_comprobante']
        indexes = [
            models.Index(fields=['company', 'tipo_registro', 'fecha']),
            models.Index(fields=['fecha']),
            models.Index(fields=['cae']),
        ]


class CuentaCorrienteCliente(models.Model):
    """Movimientos de cuenta corriente de clientes"""
    TIPO_MOVIMIENTO_CHOICES = (
        ('venta', 'Venta (Débito)'),
        ('pago', 'Pago (Crédito)'),
        ('nota_credito', 'Nota de Crédito (Crédito)'),
        ('nota_debito', 'Nota de Débito (Débito)'),
        ('ajuste', 'Ajuste'),
    )

    company = models.ForeignKey(Company, on_delete=models.CASCADE, verbose_name='Empresa')
    client = models.ForeignKey('Client', on_delete=models.CASCADE, verbose_name='Cliente')
    tipo_movimiento = models.CharField(max_length=20, choices=TIPO_MOVIMIENTO_CHOICES, verbose_name='Tipo de Movimiento')
    fecha = models.DateField(verbose_name='Fecha')
    descripcion = models.CharField(max_length=200, verbose_name='Descripción')
    debe = models.DecimalField(max_digits=15, decimal_places=2, default=0, verbose_name='Debe')
    haber = models.DecimalField(max_digits=15, decimal_places=2, default=0, verbose_name='Haber')
    saldo = models.DecimalField(max_digits=15, decimal_places=2, default=0, verbose_name='Saldo Acumulado')
    sale = models.ForeignKey('Sale', on_delete=models.SET_NULL, null=True, blank=True, verbose_name='Venta Relacionada')
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='Fecha de creación')
    synced_to_server = models.BooleanField(default=False, verbose_name='Sincronizado con servidor')
    local_uuid = models.CharField(max_length=64, blank=True, null=True, db_index=True, verbose_name='UUID local')
    synced_at = models.DateTimeField(blank=True, null=True, verbose_name='Fecha de sincronización')

    def __str__(self):
        return f"{self.client.names} - {self.fecha} - {self.get_tipo_movimiento_display()} - ${self.debe - self.haber}"

    class Meta:
        verbose_name = 'Movimiento Cuenta Corriente'
        verbose_name_plural = 'Movimientos Cuenta Corriente'
        ordering = ['-fecha', '-created_at']
        indexes = [
            models.Index(fields=['company', 'client', 'fecha']),
            models.Index(fields=['client', 'fecha']),
        ]


class AsientoContable(models.Model):
    """Asientos contables básicos para ventas"""
    TIPO_ASIENTO_CHOICES = (
        ('venta', 'Venta'),
        ('pago', 'Pago'),
        ('compra', 'Compra'),
        ('ajuste', 'Ajuste'),
    )

    company = models.ForeignKey(Company, on_delete=models.CASCADE, verbose_name='Empresa')
    tipo_asiento = models.CharField(max_length=20, choices=TIPO_ASIENTO_CHOICES, verbose_name='Tipo de Asiento')
    fecha = models.DateField(verbose_name='Fecha')
    descripcion = models.CharField(max_length=200, verbose_name='Descripción')
    debe_total = models.DecimalField(max_digits=15, decimal_places=2, default=0, verbose_name='Total Debe')
    haber_total = models.DecimalField(max_digits=15, decimal_places=2, default=0, verbose_name='Total Haber')
    sale = models.ForeignKey('Sale', on_delete=models.SET_NULL, null=True, blank=True, verbose_name='Venta Relacionada')
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='Fecha de creación')
    synced_to_server = models.BooleanField(default=False, verbose_name='Sincronizado con servidor')
    local_uuid = models.CharField(max_length=64, blank=True, null=True, db_index=True, verbose_name='UUID local')
    synced_at = models.DateTimeField(blank=True, null=True, verbose_name='Fecha de sincronización')

    def __str__(self):
        return f"{self.get_tipo_asiento_display()} - {self.fecha} - ${self.debe_total}"

    class Meta:
        verbose_name = 'Asiento Contable'
        verbose_name_plural = 'Asientos Contables'
        ordering = ['-fecha', '-created_at']
        indexes = [
            models.Index(fields=['company', 'fecha']),
            models.Index(fields=['tipo_asiento', 'fecha']),
        ]


class FacturaProveedor(models.Model):
    """Facturas de proveedores para Libro IVA Digital"""
    TIPO_COMPROBANTE_CHOICES = (
        (1, 'Factura A'),
        (2, 'Nota de Crédito A'),
        (3, 'Nota de Débito A'),
        (4, 'Recibo A'),
        (6, 'Factura B'),
        (7, 'Nota de Crédito B'),
        (8, 'Nota de Débito B'),
        (9, 'Recibo B'),
        (11, 'Factura C'),
        (12, 'Nota de Crédito C'),
        (13, 'Nota de Débito C'),
        (15, 'Recibo C'),
    )

    company = models.ForeignKey(Company, on_delete=models.CASCADE, verbose_name='Empresa')
    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, verbose_name='Proveedor')
    fecha = models.DateField(verbose_name='Fecha de Factura')
    tipo_comprobante = models.IntegerField(choices=TIPO_COMPROBANTE_CHOICES, verbose_name='Tipo de Comprobante')
    punto_venta = models.IntegerField(verbose_name='Punto de Venta')
    numero_comprobante = models.BigIntegerField(verbose_name='Número de Comprobante')
    cuit_proveedor = models.CharField(max_length=20, verbose_name='CUIT Proveedor')
    condicion_iva = models.CharField(max_length=2, choices=CONDICION_IVA_CHOICES, verbose_name='Condición IVA')
    neto_gravado = models.DecimalField(max_digits=15, decimal_places=2, default=0, verbose_name='Neto Gravado')
    neto_no_gravado = models.DecimalField(max_digits=15, decimal_places=2, default=0, verbose_name='Neto No Gravado')
    neto_exento = models.DecimalField(max_digits=15, decimal_places=2, default=0, verbose_name='Neto Exento')
    iva_21 = models.DecimalField(max_digits=15, decimal_places=2, default=0, verbose_name='IVA 21%')
    iva_10_5 = models.DecimalField(max_digits=15, decimal_places=2, default=0, verbose_name='IVA 10.5%')
    iva_27 = models.DecimalField(max_digits=15, decimal_places=2, default=0, verbose_name='IVA 27%')
    iva_2_5 = models.DecimalField(max_digits=15, decimal_places=2, default=0, verbose_name='IVA 2.5%')
    iva_0 = models.DecimalField(max_digits=15, decimal_places=2, default=0, verbose_name='IVA 0%')
    impuesto_interno = models.DecimalField(max_digits=15, decimal_places=2, default=0, verbose_name='Impuesto Interno')
    total = models.DecimalField(max_digits=15, decimal_places=2, verbose_name='Total')
    cae = models.CharField(max_length=14, blank=True, null=True, verbose_name='CAE')
    cae_vto = models.DateField(blank=True, null=True, verbose_name='Vencimiento CAE')
    remito_entrada = models.ForeignKey('RemitoEntrada', on_delete=models.SET_NULL, null=True, blank=True, verbose_name='Remito de Entrada Relacionado')
    remito = models.ForeignKey('Remito', on_delete=models.SET_NULL, null=True, blank=True, verbose_name='Remito Relacionado')
    observaciones = models.TextField(blank=True, null=True, verbose_name='Observaciones')
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='Fecha de creación')

    def __str__(self):
        return f"{self.supplier.name} - {self.fecha} - {self.get_tipo_comprobante_display()} {self.punto_venta:04d}-{self.numero_comprobante:08d}"

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        # Crear registro en Libro IVA automáticamente
        self._crear_registro_libro_iva()

    def _crear_registro_libro_iva(self):
        """Crea automáticamente un registro en el Libro IVA para compras."""
        from .models import LibroIvaRegistro

        try:
            # Verificar si ya existe un registro para esta factura
            if LibroIvaRegistro.objects.filter(supplier=self.supplier, tipo_registro='compra', 
                                            punto_venta=self.punto_venta, 
                                            numero_comprobante=self.numero_comprobante).exists():
                return

            # Determinar aplicación IVA según condición del proveedor
            if self.condicion_iva == 'RI':
                aplicacion_iva = 3  # Gravado
            elif self.condicion_iva == 'M':
                aplicacion_iva = 2  # Exento
            else:
                aplicacion_iva = 3  # Gravado por defecto

            LibroIvaRegistro.objects.create(
                company=self.company,
                tipo_registro='compra',
                fecha=self.fecha,
                tipo_comprobante=self.tipo_comprobante,
                punto_venta=self.punto_venta,
                numero_comprobante=self.numero_comprobante,
                cuit_emisor=self.cuit_proveedor,
                cuit_receptor=self.company.cuit,
                razon_social=self.supplier.name,
                condicion_iva=self.condicion_iva,
                aplicacion_iva=aplicacion_iva,
                neto_gravado=self.neto_gravado,
                neto_no_gravado=self.neto_no_gravado,
                neto_exento=self.neto_exento,
                iva_21=self.iva_21,
                iva_10_5=self.iva_10_5,
                iva_27=self.iva_27,
                iva_2_5=self.iva_2_5,
                iva_0=self.iva_0,
                impuesto_interno=self.impuesto_interno,
                total=self.total,
                cae=self.cae,
                cae_vto=self.cae_vto,
                supplier=self.supplier
            )
        except Exception as e:
            print(f"Error creando registro Libro IVA para factura de proveedor: {e}")

    class Meta:
        verbose_name = 'Factura de Proveedor'
        verbose_name_plural = 'Facturas de Proveedores'
        ordering = ['-fecha', '-numero_comprobante']
        indexes = [
            models.Index(fields=['company', 'supplier', 'fecha']),
            models.Index(fields=['fecha']),
            models.Index(fields=['cae']),
        ]


class CatalogoConfig(models.Model):
    """Configuración de sincronización con SitioCatalogoMarcos por empresa"""
    
    company = models.ForeignKey(Company, on_delete=models.CASCADE, verbose_name='Empresa', null=True, blank=True)
    catalogo_url = models.URLField(max_length=255, verbose_name='URL del Catálogo')
    api_key = models.CharField(max_length=255, verbose_name='API Key del Catálogo')
    erp_username = models.CharField(max_length=100, blank=True, null=True, verbose_name='Usuario ERP', help_text='Usuario del ERP para asignar ventas')
    erp_password = models.CharField(max_length=255, blank=True, null=True, verbose_name='Contraseña ERP', help_text='Contraseña del usuario ERP')
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, verbose_name='Creado por', related_name='catalogo_configs')
    is_active = models.BooleanField(default=True, verbose_name='Activo')
    auto_sync = models.BooleanField(default=False, verbose_name='Sincronización automática')
    sync_interval_hours = models.IntegerField(default=24, verbose_name='Intervalo de sincronización (horas)')
    last_sync = models.DateTimeField(blank=True, null=True, verbose_name='Última sincronización')
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='Fecha de creación')
    updated_at = models.DateTimeField(auto_now=True, verbose_name='Fecha de actualización')
    
    def __str__(self):
        return f"Catálogo Config - {self.company.name if self.company else 'Global'} ({self.catalogo_url})"
    
    class Meta:
        verbose_name = 'Configuración de Catálogo'
        verbose_name_plural = 'Configuraciones de Catálogo'
        ordering = ['-is_active', 'company__name']


class GlobalSyncStatus(models.Model):
    """Model to store global sync status that can be checked by background threads"""
    sync_enabled = models.BooleanField(default=True)
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.CharField(max_length=100, blank=True)

    class Meta:
        verbose_name = "Estado de Sincronización Global"
        verbose_name_plural = "Estados de Sincronización Global"

    @classmethod
    def is_sync_enabled(cls):
        """Check if sync is globally enabled - always returns True for operators"""
        try:
            status = cls.objects.first()
            # Always return True if no record exists or if sync is enabled
            if not status or status.sync_enabled:
                return True
            # Only return False if explicitly disabled and record exists
            return False
        except Exception:
            return True

    def __str__(self):
        return f"Sync {'Enabled' if self.sync_enabled else 'Disabled'}"


class GlobalPosConfig(models.Model):
    """Configuraciones globales del POS"""
    allow_sales_without_afip = models.BooleanField(
        default=False,
        verbose_name='Permitir ventas sin configuración AFIP',
        help_text='Permite realizar ventas sin configuración fiscal AFIP (emite ticket X sin valor fiscal)'
    )
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.CharField(max_length=100, blank=True)

    class Meta:
        verbose_name = "Configuración Global del POS"
        verbose_name_plural = "Configuraciones Globales del POS"

    @classmethod
    def allow_sales_without_afip(cls):
        """Check if sales without AFIP are allowed"""
        try:
            config = cls.objects.first()
            if not config:
                return False  # Default: require AFIP config
            return config.allow_sales_without_afip
        except Exception:
            return False

    def __str__(self):
        return f"Configuración POS - Ventas sin AFIP: {'Sí' if self.allow_sales_without_afip else 'No'}"
        return f"Sync {'Enabled' if self.sync_enabled else 'Disabled'}"


# Obtener el modelo de usuario activo (después de que todos los modelos estén definidos)
User = get_user_model()


class ActivityLog(models.Model):
    """Registro de actividades de usuarios para modo servidor"""
    user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True)
    action = models.CharField(max_length=100, verbose_name='Acción')
    description = models.TextField(blank=True, verbose_name='Descripción')
    model_name = models.CharField(max_length=50, blank=True, verbose_name='Modelo')
    object_id = models.PositiveIntegerField(null=True, blank=True, verbose_name='ID del Objeto')
    ip_address = models.GenericIPAddressField(null=True, blank=True, verbose_name='Dirección IP')
    user_agent = models.TextField(blank=True, verbose_name='User Agent')
    timestamp = models.DateTimeField(auto_now_add=True, verbose_name='Fecha y Hora')
    company = models.ForeignKey(Company, on_delete=models.SET_NULL, null=True, blank=True, verbose_name='Empresa')
    
    class Meta:
        verbose_name = 'Registro de Actividad'
        verbose_name_plural = 'Registros de Actividad'
        ordering = ['-timestamp']
        indexes = [
            models.Index(fields=['user', 'timestamp']),
            models.Index(fields=['action', 'timestamp']),
            models.Index(fields=['company', 'timestamp']),
        ]
    
    def __str__(self):
        return f"{self.user} - {self.action} - {timezone.localtime(self.timestamp).strftime('%Y-%m-%d %H:%M')}"
    
    def get_action_display(self):
        """Retorna una descripción más amigable de la acción"""
        action_descriptions = {
            'CREATE': 'Creación',
            'UPDATE': 'Actualización', 
            'DELETE': 'Eliminación',
            'LOGIN': 'Inicio de Sesión',
            'LOGOUT': 'Cierre de Sesión',
            'EMPLOYEE_ACCOUNT': 'Cuenta Corriente Empleado',
        }
        return action_descriptions.get(self.action, self.action)


class EmployeeAccountSale(models.Model):
    """Ventas por cuenta corriente - descuentan stock pero no suman al total de ventas"""
    company = models.ForeignKey(Company, on_delete=models.CASCADE, verbose_name='Empresa', null=True, blank=True)
    employee = models.ForeignKey(User, on_delete=models.CASCADE, verbose_name='Empleado', null=True, blank=True)
    client = models.ForeignKey('Client', on_delete=models.CASCADE, verbose_name='Cliente', null=True, blank=True)
    date_joined = models.DateTimeField(default=timezone.now, verbose_name='Fecha y hora')
    local_timezone = models.CharField(max_length=50, blank=True, null=True, verbose_name='Zona horaria local')
    subtotal = models.DecimalField(default=0.00, max_digits=9, decimal_places=2, verbose_name='Subtotal')
    iva = models.DecimalField(default=0.00, max_digits=9, decimal_places=2, verbose_name='IVA')
    total = models.DecimalField(default=0.00, max_digits=9, decimal_places=2, verbose_name='Total')
    notes = models.TextField(blank=True, null=True, verbose_name='Notas')
    is_paid = models.BooleanField(default=False, verbose_name='Pagado')
    paid_date = models.DateTimeField(null=True, blank=True, verbose_name='Fecha de pago')
    is_cancelled = models.BooleanField(default=False, verbose_name='Anulada')
    cancelled_at = models.DateTimeField(null=True, blank=True, verbose_name='Fecha de anulación')
    related_sale_id = models.IntegerField(null=True, blank=True, verbose_name='ID de venta relacionada')
    synced_to_server = models.BooleanField(default=False, verbose_name='Sincronizado con servidor')
    local_uuid = models.CharField(max_length=64, blank=True, null=True, db_index=True, verbose_name='UUID local', help_text='UUID para sincronización (índice para búsquedas rápidas)')
    payment_details = models.JSONField(default=dict, blank=True, verbose_name='Detalles de pago combinado')
    last_price_update = models.DateTimeField(null=True, blank=True, verbose_name='Última actualización de precios')

    def account_holder_name(self):
        if self.client:
            return f"{self.client.names} {self.client.surnames or ''}".strip()
        if self.employee:
            return self.employee.get_full_name() or self.employee.username
        return 'Sin titular'

    def amount_paid(self):
        """Total abonado mediante pagos parciales."""
        from django.db.models import Sum
        return self.payments.aggregate(t=Sum('amount'))['t'] or Decimal('0')

    def balance(self):
        """Saldo pendiente: total menos lo abonado."""
        b = (self.total or Decimal('0')) - self.amount_paid()
        return b if b > 0 else Decimal('0')

    def __str__(self):
        return f"Cta. Cte. {self.account_holder_name()} - {local_date(self.date_joined).strftime('%d/%m/%Y')}"

    def save(self, *args, **kwargs):
        if not self.company_id:
            user = get_current_user()
            if user and not user.is_anonymous:
                self.company_id = getattr(user, 'company_id', None)
        
        # Generar local_uuid para nuevos registros
        if not self.pk and not self.local_uuid:
            import uuid
            self.local_uuid = f"emp_acc_{uuid.uuid4().hex}"
        
        # Capturar la zona horaria local solo para nuevos registros
        if not self.pk and not self.local_timezone:
            try:
                import pytz
                from django.conf import settings
                # Obtener la zona horaria local del sistema
                local_tz = pytz.timezone(getattr(settings, 'TIME_ZONE', 'America/Argentina/Buenos_Aires'))
                # Guardar la zona horaria actual
                self.local_timezone = str(timezone.now().astimezone(local_tz).tzinfo)
            except Exception:
                # Si hay error, usar zona horaria por defecto
                self.local_timezone = 'America/Argentina/Buenos_Aires'
        
        super().save(*args, **kwargs)

    def toJSON(self):
        item = model_to_dict(self, exclude=['date_creation', 'date_updated', 'user_creation', 'user_updated'])
        item['employee'] = self.account_holder_name()
        item['client'] = self.account_holder_name()
        # Formatear la fecha sin conversión de zona horaria
        try:
            local_dt = timezone.localtime(self.date_joined)
            item['date_joined'] = local_dt.strftime('%Y-%m-%d %H:%M:%S')
            item['date_joined_display'] = local_dt.strftime('%d-%m-%Y %H:%M')
        except Exception:
            item['date_joined'] = self.date_joined.strftime('%Y-%m-%d %H:%M:%S') if self.date_joined else ''
            item['date_joined_display'] = self.date_joined.strftime('%d-%m-%Y %H:%M') if self.date_joined else ''
        
        if self.paid_date:
            try:
                local_paid_dt = timezone.localtime(self.paid_date)
                item['paid_date'] = local_paid_dt.strftime('%Y-%m-%d %H:%M:%S')
                item['paid_date_display'] = local_paid_dt.strftime('%d-%m-%Y %H:%M')
            except Exception:
                item['paid_date'] = self.paid_date.strftime('%Y-%m-%d %H:%M:%S') if self.paid_date else ''
                item['paid_date_display'] = self.paid_date.strftime('%d-%m-%Y %H:%M') if self.paid_date else ''
        else:
            item['paid_date'] = ''
            item['paid_date_display'] = ''
        
        # Formatear valores monetarios
        item['subtotal'] = format(self.subtotal, '.2f')
        item['iva'] = format(self.iva, '.2f')
        item['total'] = format(self.total, '.2f')
        item['local_uuid'] = self.local_uuid or ''
        item['synced_to_server'] = self.synced_to_server
        item['det'] = [i.toJSON() for i in self.detemployeeaccount_set.all()]
        return item

    class Meta:
        verbose_name = 'Venta Cuenta Corriente Empleado'
        verbose_name_plural = 'Ventas Cuenta Corriente Empleados'
        ordering = ['-date_joined']
        permissions = [
            ("manage_employee_accounts", "Puede gestionar cuentas corrientes de empleados"),
        ]


class DetEmployeeAccount(models.Model):
    """Detalle de venta por cuenta corriente de empleado"""
    employee_account = models.ForeignKey(EmployeeAccountSale, on_delete=models.CASCADE)
    prod = models.ForeignKey(Product, on_delete=models.CASCADE)
    price = models.DecimalField(default=0.00, max_digits=9, decimal_places=2)
    cant = models.DecimalField(default=0, max_digits=9, decimal_places=3)
    subtotal = models.DecimalField(default=0.00, max_digits=9, decimal_places=2)
    iva_amount = models.DecimalField(default=0.00, max_digits=9, decimal_places=2, verbose_name='Monto IVA')

    def __str__(self):
        return f"{self.prod.name} - {self.cant}"

    def calculate_iva_amount(self):
        """Calcular el monto de IVA para este detalle"""
        if self.prod and self.prod.iva_rate:
            # Calcular IVA basado en el subtotal
            iva_rate = Decimal(str(self.prod.iva_rate))
            # Normalizar rate: si es mayor que 1, tratarlo como porcentaje (21 -> 0.21)
            if iva_rate > Decimal('1.0'):
                iva_rate = iva_rate / Decimal('100.0')
            # Asegurar que subtotal es Decimal para consistencia
            subtotal_decimal = Decimal(str(self.subtotal))
            return (subtotal_decimal * iva_rate).quantize(Decimal('0.01'))
        return Decimal('0.00')
    
    def save(self, *args, **kwargs):        # Calcular el monto de IVA automáticamente
        self.iva_amount = self.calculate_iva_amount()
        super().save(*args, **kwargs)

    def toJSON(self):
        item = model_to_dict(self, exclude=['employee_account'])
        item['prod'] = self.prod.toJSON()
        item['price'] = format(self.price, '.2f') if self.price is not None else '0.00'
        item['subtotal'] = format(self.subtotal, '.2f') if self.subtotal is not None else '0.00'
        item['iva_amount'] = format(self.iva_amount, '.2f') if self.iva_amount is not None else '0.00'
        # Agregar información del IVA del producto
        item['prod']['iva_rate'] = float(self.prod.iva_rate) if self.prod and self.prod.iva_rate else 0.0
        item['prod']['pvp_with_iva'] = format(self.prod.pvp_final, '.2f') if self.prod and self.prod.pvp_final else '0.00'
        return item

    class Meta:
        verbose_name = 'Detalle Cuenta Corriente Empleado'
        verbose_name_plural = 'Detalles Cuenta Corriente Empleados'
        ordering = ['id']


class EmployeeAccountPayment(models.Model):
    """Abono/pago parcial de una venta por cuenta corriente.

    Registra el cobro y la forma de pago SIN vincularse a la caja ni crear
    una venta: el ingreso en caja lo decide el usuario cargando el
    movimiento de caja manualmente. No descuenta stock (ya se descontó al
    crear la cuenta corriente).
    """
    account = models.ForeignKey(EmployeeAccountSale, on_delete=models.CASCADE,
                                related_name='payments', verbose_name='Cuenta corriente')
    company = models.ForeignKey(Company, on_delete=models.CASCADE, verbose_name='Empresa', null=True, blank=True)
    amount = models.DecimalField(max_digits=12, decimal_places=2, verbose_name='Monto')
    payment_method = models.CharField(max_length=12, choices=payment_method_choices,
                                      default='cash', verbose_name='Forma de pago')
    notes = models.CharField(max_length=255, blank=True, null=True, verbose_name='Nota')
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
                                   verbose_name='Registrado por')
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='Fecha de registro')

    def __str__(self):
        return f'Abono ${self.amount} - {self.account}'

    def toJSON(self):
        item = model_to_dict(self, exclude=['created_by'])
        item['payment_method_display'] = self.get_payment_method_display()
        item['created_by'] = str(self.created_by) if self.created_by else ''
        try:
            item['created_at'] = timezone.localtime(self.created_at).strftime('%d/%m/%Y %H:%M')
        except Exception:
            item['created_at'] = str(self.created_at)
        return item

    class Meta:
        verbose_name = 'Pago parcial de cuenta corriente'
        verbose_name_plural = 'Pagos parciales de cuenta corriente'
        ordering = ['created_at']


class EmployeeAccountPriceUpdate(models.Model):
    """Registro de actualización de precios de una cuenta corriente pendiente.

    Cada vez que se recalculan los importes de un fiado al precio actual de
    los productos queda asentada la fecha, el usuario, el total anterior y
    el nuevo, más el detalle por línea (precio viejo -> nuevo).
    """
    account = models.ForeignKey(EmployeeAccountSale, on_delete=models.CASCADE,
                                related_name='price_updates', verbose_name='Cuenta corriente')
    company = models.ForeignKey(Company, on_delete=models.CASCADE, verbose_name='Empresa', null=True, blank=True)
    total_before = models.DecimalField(max_digits=12, decimal_places=2, verbose_name='Total anterior')
    total_after = models.DecimalField(max_digits=12, decimal_places=2, verbose_name='Total nuevo')
    details = models.JSONField(default=list, blank=True, verbose_name='Detalle por línea')
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
                                   verbose_name='Realizado por')
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='Fecha de actualización')

    def __str__(self):
        return f'Actualización #{self.id} - {self.account}'

    class Meta:
        verbose_name = 'Actualización de precios de cuenta corriente'
        verbose_name_plural = 'Actualizaciones de precios de cuentas corrientes'
        ordering = ['-created_at']


class RemitoEntrada(models.Model):
    """Remito de entrada de proveedores para cargar stock"""
    ESTADO_CHOICES = [
        ('pending', 'Pendiente'),
        ('processed', 'Procesado'),
        ('cancelled', 'Anulado'),
    ]
    
    company = models.ForeignKey(Company, on_delete=models.CASCADE, verbose_name='Empresa', null=True, blank=True)
    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, verbose_name='Proveedor')
    numero = models.CharField(max_length=50, verbose_name='Número de Remito')
    fecha = models.DateField(verbose_name='Fecha')
    estado = models.CharField(max_length=20, choices=ESTADO_CHOICES, default='pending', verbose_name='Estado')
    observaciones = models.TextField(blank=True, null=True, verbose_name='Observaciones')
    iva_porcentaje = models.DecimalField(max_digits=5, decimal_places=2, default=0, verbose_name='Porcentaje de IVA incluido')
    synced_to_server = models.BooleanField(default=False, verbose_name='Sincronizado con servidor')
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='Fecha de creación')
    updated_at = models.DateTimeField(auto_now=True, verbose_name='Fecha de actualización')
    created_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, verbose_name='Creado por')
    
    def __str__(self):
        return f"Remito {self.numero} - {self.supplier.name}"
    
    def save(self, *args, **kwargs):
        if not self.company_id:
            user = get_current_user()
            if user and not user.is_anonymous:
                self.company_id = getattr(user, 'company_id', None)
        super().save(*args, **kwargs)
    
    class Meta:
        verbose_name = 'Remito de Entrada'
        verbose_name_plural = 'Remitos de Entrada'
        ordering = ['-fecha', '-numero']
        permissions = [
            ("manage_remitos_entrada", "Puede gestionar remitos de entrada"),
        ]


class DetalleRemitoEntrada(models.Model):
    """Detalle de remito de entrada"""
    remito = models.ForeignKey(RemitoEntrada, on_delete=models.CASCADE, verbose_name='Remito')
    prod = models.ForeignKey(Product, on_delete=models.SET_NULL, null=True, blank=True, verbose_name='Producto')
    cantidad = models.DecimalField(max_digits=9, decimal_places=3, verbose_name='Cantidad')
    precio_unitario = models.DecimalField(max_digits=9, decimal_places=2, verbose_name='Precio Unitario')
    subtotal = models.DecimalField(max_digits=9, decimal_places=2, verbose_name='Subtotal')
    
    def save(self, *args, **kwargs):
        self.subtotal = self.cantidad * self.precio_unitario
        super().save(*args, **kwargs)

    def toJSON(self):
        item = model_to_dict(self, exclude=['remito'])
        item['prod'] = self.prod.toJSON() if self.prod else {'id': None, 'name': 'Producto eliminado'}
        item['cantidad'] = format(self.cantidad, '.3f') if self.cantidad is not None else '0.000'
        item['precio_unitario'] = format(self.precio_unitario, '.2f') if self.precio_unitario is not None else '0.00'
        item['subtotal'] = format(self.subtotal, '.2f') if self.subtotal is not None else '0.00'
        return item
    
    class Meta:
        verbose_name = 'Detalle Remito de Entrada'
        verbose_name_plural = 'Detalles Remitos de Entrada'
        ordering = ['id']


class Remito(models.Model):
    """Remito unificado para entrada y salida de productos"""
    TIPO_CHOICES = [
        ('entrada', 'Entrada'),
        ('salida', 'Salida'),
    ]
    ESTADO_CHOICES = [
        ('pending', 'Pendiente'),
        ('processed', 'Procesado'),
        ('facturado', 'Facturado'),
        ('cancelled', 'Anulado'),
    ]
    
    company = models.ForeignKey(Company, on_delete=models.CASCADE, verbose_name='Empresa', null=True, blank=True)
    tipo = models.CharField(max_length=20, choices=TIPO_CHOICES, verbose_name='Tipo')
    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, verbose_name='Proveedor', null=True, blank=True)
    numero = models.CharField(max_length=50, verbose_name='Número de Remito')
    fecha = models.DateField(verbose_name='Fecha')
    estado = models.CharField(max_length=20, choices=ESTADO_CHOICES, default='pending', verbose_name='Estado')
    observaciones = models.TextField(blank=True, null=True, verbose_name='Observaciones')
    iva_porcentaje = models.DecimalField(max_digits=5, decimal_places=2, default=0, verbose_name='Porcentaje de IVA incluido')
    IVA_MODO_CHOICES = [
        ('incluido', 'IVA incluido en los precios'),
        ('agregado', 'IVA adicional sobre el neto'),
    ]
    iva_modo = models.CharField(max_length=10, choices=IVA_MODO_CHOICES, default='incluido', verbose_name='Modo de IVA',
                                help_text='"Incluido": los precios cargados ya traen IVA (se extrae). "Agregado": los precios son netos y el IVA se suma al total.')
    ajuste_costo_pct = models.DecimalField(max_digits=6, decimal_places=2, default=0, verbose_name='Ajuste de costo (%)',
                                           help_text='% extra sobre el costo pagado al procesar (ej: 4 si el proveedor aumentó su lista pero esta factura se pagó a precio viejo). Los precios cargados quedan como pagados; el costo se guarda con el ajuste.')
    stock_applied = models.BooleanField(default=False, verbose_name='Stock aplicado',
                                        help_text='True si el remito ya movió stock (al procesarse). Se usa para revertir solo si corresponde.')
    synced_to_server = models.BooleanField(default=False, verbose_name='Sincronizado con servidor')
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='Fecha de creación')
    updated_at = models.DateTimeField(auto_now=True, verbose_name='Fecha de actualización')
    created_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, verbose_name='Creado por')

    def __str__(self):
        tipo_str = self.get_tipo_display()
        if self.supplier:
            return f"Remito {tipo_str} {self.numero} - {self.supplier.name}"
        return f"Remito {tipo_str} {self.numero}"
    
    def save(self, *args, **kwargs):
        if not self.company_id:
            user = get_current_user()
            if user and not user.is_anonymous:
                self.company_id = getattr(user, 'company_id', None)
        super().save(*args, **kwargs)
    
    class Meta:
        verbose_name = 'Remito'
        verbose_name_plural = 'Remitos'
        ordering = ['-fecha', '-numero']
        permissions = [
            ("manage_remitos", "Puede gestionar remitos"),
        ]


class DetalleRemito(models.Model):
    """Detalle de remito (entrada o salida)"""
    remito = models.ForeignKey(Remito, on_delete=models.CASCADE, verbose_name='Remito')
    prod = models.ForeignKey(Product, on_delete=models.SET_NULL, null=True, blank=True, verbose_name='Producto')
    cantidad = models.DecimalField(max_digits=9, decimal_places=3, verbose_name='Cantidad')
    precio_unitario = models.DecimalField(max_digits=9, decimal_places=2, verbose_name='Precio Unitario')
    pvp_final = models.DecimalField(max_digits=9, decimal_places=2, null=True, blank=True,
                                    verbose_name='PVP final acordado',
                                    help_text='Precio de venta fijado en "Ajustar precios"; al procesar pisa el recalculo por margen')
    subtotal = models.DecimalField(max_digits=9, decimal_places=2, verbose_name='Subtotal')
    
    def save(self, *args, **kwargs):
        self.subtotal = self.cantidad * self.precio_unitario
        super().save(*args, **kwargs)

    def toJSON(self):
        item = model_to_dict(self, exclude=['remito'])
        item['prod'] = self.prod.toJSON() if self.prod else {'id': None, 'name': 'Producto eliminado'}
        item['cantidad'] = format(self.cantidad, '.3f') if self.cantidad is not None else '0.000'
        item['precio_unitario'] = format(self.precio_unitario, '.2f') if self.precio_unitario is not None else '0.00'
        item['subtotal'] = format(self.subtotal, '.2f') if self.subtotal is not None else '0.00'
        return item

    class Meta:
        verbose_name = 'Detalle de Remito'
        verbose_name_plural = 'Detalles de Remitos'
        ordering = ['id']


class MarginAdjustmentHistory(models.Model):
    """Historial de ajustes masivos de margen para poder deshacer"""
    company = models.ForeignKey(Company, on_delete=models.CASCADE, verbose_name='Empresa', null=True, blank=True)
    percentage = models.DecimalField(max_digits=5, decimal_places=2, verbose_name='Porcentaje aplicado')
    product_count = models.IntegerField(verbose_name='Productos afectados')
    snapshot = models.JSONField(verbose_name='Snapshot de precios anteriores')
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='Fecha')
    created_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, verbose_name='Usuario')
    undone = models.BooleanField(default=False, verbose_name='Deshecho')

    def __str__(self):
        return f"Ajuste +{self.percentage}% - {self.product_count} productos - {self.created_at:%d/%m/%Y %H:%M}"

    class Meta:
        verbose_name = 'Ajuste de Margen'
        verbose_name_plural = 'Ajustes de Margen'
        ordering = ['-created_at']

class StockMovement(models.Model):
    """Registro auditable de cada movimiento de stock de un producto.

    Toda mutación de Product.stock debe pasar por este registro: ventas,
    fiados, anulaciones, remitos, transferencias, ajustes manuales e
    importaciones. `quantity` es el delta con signo aplicado al stock.
    """
    MOVEMENT_TYPES = [
        ('sale', 'Venta'),
        ('sale_cancel', 'Anulación de venta'),
        ('sale_edit', 'Edición de venta'),
        ('sale_delete', 'Eliminación de venta'),
        ('employee_account', 'Fiado (cuenta corriente)'),
        ('employee_account_cancel', 'Anulación de fiado'),
        ('remito', 'Remito'),
        ('remito_cancel', 'Anulación de remito'),
        ('transfer', 'Transferencia interna'),
        ('quick_add', 'Carga rápida desde venta'),
        ('manual', 'Ajuste manual'),
        ('import', 'Importación'),
        ('sync', 'Sincronización'),
    ]
    company = models.ForeignKey(Company, on_delete=models.CASCADE, verbose_name='Empresa', null=True, blank=True)
    product = models.ForeignKey(Product, on_delete=models.SET_NULL, verbose_name='Producto', null=True, blank=True, related_name='stock_movements')
    movement_type = models.CharField(max_length=30, choices=MOVEMENT_TYPES, verbose_name='Tipo de movimiento')
    quantity = models.DecimalField(max_digits=12, decimal_places=3, verbose_name='Cantidad (+/-)')
    stock_before = models.DecimalField(max_digits=12, decimal_places=2, verbose_name='Stock anterior')
    stock_after = models.DecimalField(max_digits=12, decimal_places=2, verbose_name='Stock resultante')
    sale = models.ForeignKey('Sale', on_delete=models.SET_NULL, verbose_name='Venta', null=True, blank=True)
    remito = models.ForeignKey('Remito', on_delete=models.SET_NULL, verbose_name='Remito', null=True, blank=True)
    employee_account = models.ForeignKey('EmployeeAccountSale', on_delete=models.SET_NULL, verbose_name='Cuenta corriente', null=True, blank=True)
    user = models.ForeignKey(User, on_delete=models.SET_NULL, verbose_name='Usuario', null=True, blank=True)
    ref = models.CharField(max_length=120, blank=True, default='', verbose_name='Referencia')
    notes = models.CharField(max_length=255, blank=True, default='', verbose_name='Motivo / notas')
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='Fecha')

    def __str__(self):
        prod_name = self.product.name if self.product else '(producto eliminado)'
        return f"{prod_name}: {self.quantity:+} ({self.get_movement_type_display()}) - {self.created_at:%d/%m/%Y %H:%M}"

    class Meta:
        verbose_name = 'Movimiento de Stock'
        verbose_name_plural = 'Movimientos de Stock'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['product', 'created_at']),
            models.Index(fields=['company', 'created_at']),
        ]
