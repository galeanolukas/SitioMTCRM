# Estado del proyecto / pendientes

## Deploy hecho el 12/11/2026

Commit `1d60308a` pusheado a `main` y deployado en producción
(`erp.multiliderestech.online` → VPS `148.230.73.167`):

- SSH: `ssh -i ~/.ssh/tbot_vps root@148.230.73.167` (clave instalada vía paramiko,
  usuario root — `ubuntu` no acepta password).
- Sitio: `/home/ubuntu/www/SitioMTCRM`, venv `/home/ubuntu/DJENV` (NO el DJENV del repo).
- Web: lighttpd → scgi :4600 → vassal `/etc/uwsgi/vassals/uwsgi13.ini` (uWSGI Emperor).
- Deploy: `git pull` → `manage.py collectstatic --noinput` (como root, staticfiles es
  root-owned) → `touch /etc/uwsgi/vassals/uwsgi13.ini` (el Emperor recarga el vassal).
- Migraciones 0022/0023 ya estaban aplicadas en la DB vía conexión `remote`.
- Verificado: workers respawned, GET / → 200.

## Qué se implementó (rama de trabajo actual)

- Modelo `StockMovement` + servicio `core/erp/services/stock_service.py`
  (`adjust_stock` / `log_stock_movement`). Toda mutación de `Product.stock` queda
  auditada: ventas, fiados, anulaciones, ediciones, remitos, transferencias,
  importaciones, ajustes manuales y syncs.
- `stock` removido del `ProductForm` (ya no se edita a mano). Se agregó botón
  "Ajustar stock" (modal con motivo obligatorio) y botón "Historial" en
  `product/list.html`/`list.js`; acciones `adjust_stock` y `stock_history`
  en `ProductListView.post`.
- **Revertido parcial (commit `df1b01e2`, pedido por Yasmin/AcroActivo):**
  `stock` volvió al `ProductForm` para cargar stock al crear/editar, pero
  las vistas loguean `StockMovement` (alta con stock != 0 → 'Alta de
  producto'; edición con delta → 'Edicion de producto'), así el movimiento
  sigue auditado. El modal "Ajustar stock" sigue existiendo para ajustes
  con motivo obligatorio.
- Stock negativo permitido: se eliminaron los pisos `Greatest(F('stock')-cant, 0)`
  y la validación `stock < 0` de `Product.clean()`. Remitos de salida y
  anulaciones ya no bloquean (dejan warning en log).
- Migración `erp.0022_stockmovement` aplicada en `default` y `remote`.
- Migración `erp.0023_employeeaccountpayment` aplicada en `default` y `remote`.
- Pagos parciales (abonos) en cuentas corrientes: modelo `EmployeeAccountPayment`
  (monto, forma de pago, nota, usuario, fecha) + helpers `amount_paid()`/`balance()`
  en `EmployeeAccountSale`. Botón "Abonar" (monedas) en
  `employee_account_list.html` con modal; columnas Abonado/Saldo; historial en el
  detalle. Los abonos NO crean venta ni tocan caja (el ingreso lo hace el usuario
  con movimiento de caja manual). `mark_as_paid` con abonos solo marca paga sin
  crear Sale (evita duplicar el ingreso). `total_debt` del listado ahora descuenta
  los abonos. Pedido por Pablo (Don Julio Pereiro, empresa 7).
- Alta rápida de cliente desde el modal de Cuenta Corriente del POS: action
  `add_client` en `sale/views.py` + botón "Nuevo cliente" con mini-form inline
  en `pos.html` + handlers en `sale/js/pos.js` (bump `?v=20261112`). Antes el
  modal solo permitía elegir clientes existentes (el viejo "agregar empleado"
  está comentado) y el botón tenía un `"` de más en el HTML — corregido.

## Cambios 13/11/2026 (listado de movimientos + fix de fechas UTC→local)

Commit `3d11bbc1` pusheado a `main` y deployado (GET / → 200, ruta nueva
responde 302→login).

- `StockMovementListView` (`/erp/stock-movement/list/`): listado global de
  movimientos de stock con filtros por fecha, tipo, usuario y producto
  (hasta 500 filas). Template `stock_movement/list.html`, entrada en el
  menú Inventario. Permite auditar "qué ajustes manuales hizo X usuario".
- Fix de timezone: los `DateTimeField` se guardan en UTC (USE_TZ=True) pero
  varios puntos usaban `.date()`/`strftime()`/`date.today()` que devuelven
  fecha UTC o del SO → ventas después de las 21:00 AR (00:00 UTC) caían en
  el día siguiente en Libro IVA, cuenta corriente, asientos contables, QR
  de AFIP, informes y exportaciones. Se agregó `local_date()` en models.py
  y se migró todo a `timezone.localdate()`/`timezone.localtime()`:
  - models.py: `fecha` de LibroIvaRegistro, CuentaCorrienteCliente,
    AsientoContable, `fecha_cbte` del QR AFIP, validación date_birthday,
    `__str__` de ActivityLog y EmployeeAccountSale.
  - `sync_sales_api` (sale/views.py): `make_aware(fromisoformat(...))`
    explotaba con fechas aware (`+00:00`/`Z`) → caía al `except` y la venta
    quedaba con fecha de sync, no de venta. Ahora parsea aware/naive.
  - Display: afip issue_date, pdf_utils, exports CSV/Excel de reports,
    export_iva_digital, dashboard export, operator_reports (ya usaba
    localtime), activity_log, cash_register, profit_views, forms (fecha
    inicial remitos), undo_views, history de ajustes de margen.
- `__date` del ORM ya era correcto (Django convierte al TZ activo).

## Cambios 13/11/2026 tarde (remito A00114-00004081 + carga guiada)

- Remito #147 (empresa 10, Avícola Santa Ana): Cintia cargó `$P.U.Lista`
  (con IVA, sin bonif.) en vez de `$P.U.Neto`. Corregidos los 9
  `precio_unitario` a los netos del PDF; quedó **pending** con nota en
  observaciones para que ella revise y procese. Informe PDF:
  `videos_tutoriales/informe_carga_remito_cintia.pdf`
  (`scripts/generar_informe_remito_cintia.py`).
- `remito/create.html`: campos Bonif% + IVA% por línea, radio
  "precio neto / precio de lista" (con modo `agregado`+lista el neto se
  calcula solo), etiqueta dinámica del precio, columna Neto siempre
  visible. Sin migración — solo template/JS.
- Fix `_line_iva_rate` (remito/views.py) y el `lineRate` del JS: producto
  con `iva_rate=0` ahora cae al % del remito. OJO: los productos de Acro
  tienen `iva_rate=0.0000` (dato, no "exento") — definir alícuotas reales
  con el contador antes de cargarlas (afecta desglose de IVA en ventas).
- Pendiente con Cintia: "SSEBA Pata muslo" se cargó en registro SOY
  (90348); "Soy Alas" en 90351 (duplicado conflictivo — verificar si
  físicamente entró AVEGUAY → correspondería 90328).
- Commit `eda6cac2`: modal "Nuevo Producto" alineado al flujo — radio
  neto/lista + Bonif% (calcula `cost_price` neto), al crear precarga
  `ivaPctLinea` con el `iva_rate` del producto y llena `precioUnitario`
  según el modo de la fila (antes volcaba siempre el costo neto → doble
  descuento en modo lista). Guía PDF para Cintia:
  `videos_tutoriales/guia_carga_remito.pdf`
  (`scripts/generar_guia_remito_cintia.py` + capturas en
  `videos_tutoriales/guia_remito/`).
- Commit `845e97e6`: detalle de remito pendiente muestra tabla "Impacto
  al procesar" por línea (stock actual→resultante, costo actual→nuevo,
  P. venta actual→nuevo, alerta si queda negativo) con la misma fórmula
  que `procesar_remito`. El modal "Ajustar precios" ahora previsualiza
  el PVP sobre el costo que va a quedar al procesar, no el viejo.
- Commit `f3b745c0`: el modal "Ajustar precios" es bidireccional — se
  puede tipear el PVP final directamente (el margen muestra el implícito)
  o el margen (recalcula el PVP). Al guardar con PVP manual persiste el
  `pvp_final` exacto y el `margin_percentage` implícito para que futuros
  recalculos de remito no pisen el precio acordado. Endpoint
  `actualizar-margen` acepta `{items:[{id, margin|pvp_final}]}` +
  formato viejo `{margins:{}}`.
- Commit `c06c8490`: modal de producto compartido (alta/edición) con
  dto. proveedor, flete, IVA, margen, PVP neto y PVP final bidireccional.
  `ProductUpdateView` action `quick_update` actualiza solo esos campos
  (verifica empresa). Flujo de remito: al elegir producto existente y
  apretar Agregar, el modal de edición se abre con datos de la DB + el
  costo tipeado; la línea se confirma recién al Guardar (`_pendingLinea`).
  Si cancela el modal, la línea NO se agrega. Lápices junto al buscador
  y en cada fila para editar sin agregar.
- Commit `b5d20d59`: proyección "Qué pasará al procesar" también en el
  formulario de carga (tabla live con stock→queda, costo→nuevo,
  PVP→nuevo por línea, misma fórmula que `procesar_remito`). El
  detalle usa el mismo formato compacto "antes → nuevo". El buscador
  viaja con snapshot completo vía `toJSON` + nuevo campo
  `supplier_default_discount`. Fix autocompletado de precio: en modo
  lista/incluido sugiere `costo×(1+IVA)` (el campo espera con IVA).

## Normalización aplicada (12/11, conteo físico Acro Activo, empresa 10)

Ajustes `manual` ya escritos en el servidor con `adjust_stock(using='remote')`:
90348 pata muslo 36→41 (+5), 90216 milanesas 6kg 1→4 (+3), 90328 alas AVEGUAY 21→22 (+1),
90332 cogote 5→6 (+1), 90276 milanesa 1kg 7→8 (+1). Resto del conteo: exacto.

## Pendiente al retomar (estado remito #147 / factura A00114-00004081)

Hecho directo en producción vía `manage.py shell` (simulando el modal nuevo):

- Los 9 productos del remito quedaron con `cost_price` = neto factura y
  `pvp_final` = **precio de lista × 1,10** (valores exactos que pidió el
  usuario, ref. imagen "Con 10% agregado"): milanesa 49313, patitas 52107,
  medallón 52668, soy alas 41250, carne mecánica 30250, carcasa 19305,
  suprema 126500, bifecito 131813, pata muslo 42504. En cada uno se
  guardó el `margin_percentage` implícito (4,64%–38,65%) para que el
  recálculo al procesar no pise el precio.
- **La línea PATA MUSLO x80 (neto 33219.91) había desaparecido del remito**
  (quedaban 8 de 9 renglones) — se re-agregó como `DetalleRemito` 510.
  Avisar a Cintia: posiblemente se borró al re-editar el remito.
- Neto total remito: 8.676.171,17 vs factura 8.676.171,15 (2¢ redondeo). OK.
- Remito sigue `pending` con nota en observaciones; al procesar solo debe
  impactar stock (costos/PVP ya quedaron como corresponde).
- OJO: solo `OPT SUPREMA BLOQUE` (90367) tiene `iva_rate=0.21` real; el
  resto sigue en 0 → su `pvp` = `pvp_final`. Pendiente con contador.
- Duplicados sin resolver: línea "SOY ALAS" sigue en prod 90351 (si
  entró AVEGUAY físico corresponde 90328); pata muslo todo en SOY 90348.

## REVISAR MAÑANA — Yasmin (usuario AcroActivo) editó precios a mano

Después de mi ajuste ×1,10, ella editó los productos por
`/erp/product/update/` (ActivityLog 23:30–23:53 UTC del 13/11) y puso
precios **redondos**:

| Prod | ×1,10 que dejé | PVP final actual (manual) |
|---|---|---|
| 90216 milanesa | 49313 | **50000** |
| 90289 medallón | 52668 | **52000** |
| 90351 soy alas | 41250 | **42000** |
| 90297 carne mec. | 30250 | **31000** |
| 90338 carcasa | 19305 | **22000** |
| 90236 bifecito | 131813 | **132000** |
| 90348 pata muslo | 42504 | **43000** |
| 90227? patitas | 52107 | **52000** |
| 90367 suprema | 126500 | 126500 (sin cambio) |

- **Inconsistencia:** los `margin_percentage` quedaron con MIS valores
  implícitos (38,65 / 35,13 / 26,61 / 27,95%) → ya no matchean el PVP.
  Si se procesa un remito o recalcula por margen, el precio vuelve al
  valor ×1,10, no al redondo. Decidir: ¿corregir margen para que
  coincida con el PVP redondo, o restaurar precios ×1,10?
- También creó productos: `CAJA PATA MUSLO SSEBA X15KG` (23:25),
  `CAJA SSEBA PATA MUSLO X15KG` (23:42), `CAJA OPT SUPREMA X20KG`
  (23:43) y **borró el producto 90368**. Verificar si resolvió
  duplicados por su cuenta y qué producto usa el remito/POS ahora.
- Remito 147 sigue `pending` (updated 19:53 UTC).

## Fix 14/11 — productos Acro con IVA que el POS sumaba encima

Yasmin carga **precio final** (costo + PVP final, no usa IVA). Tenía 6
productos con `iva_rate=0.21` → el POS cobraba `pvp × 1.21` (ej. pata
muslo tipeado a 43000 → cobraba 52030). Se corrigió en producción:
`iva_rate=0`, `pvp=pvp_final`=precio que ella quiso cobrar, margen
recomputado (90367 suprema quedó 126500, margen 26,61%).
Después del fix, `emp10` tiene `pvp == pvp_final` en todos los
productos (verificado: 0 diferencias).

**Regla para ella:** en el form de producto dejar **IVA 0%** — si pone
21% el POS le suma IVA al precio que tipea. Las otras empresas (4/7)
trabajan al revés (pvp neto + IVA) y NO se tocaron: tienen 1200+
productos con `pvp_final = pvp×1.21` a propósito.

## Hallazgo conocido sin corregir

- `core/erp/views/transfer/views.py`: al recibir transferencia suma stock al
  producto de ORIGEN (`detail.product`) aunque el destino ya fue acreditado al
  crearla → fabrica stock en destino y restaura origen. Quedó auditado por
  StockMovement; decidir si se corrige la lógica.
- Acro Activo vende "CAJA SOY ALAS" (114 en 35 días) con stock 0 mientras
  despacha cajas físicas AVEGUAY → el stock se desfasa por uso del registro
  equivocado. Sugerir unificar productos duplicados SOY/AVEGUAY o revisar
  qué registro se usa al cobrar.

## Fix 14/11 — venta combinada con plan de cuotas no se registraba (Pablo, DJP)

Síntoma: POS avisaba "se aplicó el recargo" pero la venta no aparecía y
no mostraba error. Causa (uwsgi.log): `UnboundLocalError` —
`CardInstallmentPlan` se importaba solo dentro del bloque
`payment_method=='card'`; con `combined` + `card_plan_id` en
`combined_payments` el nombre quedaba sin ligar → `{'error'}` con
status 200 → el `.done` de jQuery lo tragaba en silencio y limpiaba el
carrito.

Commit `93401607`:
- views/sale: imports locales redundantes eliminados; action `invoice`
  ahora también persiste `combined_payments` (antes perdía el detalle).
- pos.js (`?v=20261114`): `.done` de `create_sale`/`invoice` (flujo
  normal y combinado) muestran `resp.error` y NO limpian el carrito si
  el server devolvió error JSON — patrón de fallo silencioso corregido.

## Venta manual registrada #6766 (DJP, 14/11)

La venta combinada que Pablo no pudo cargar por el bug se registró a
mano vía shell en producción (mismo flujo que `create_sale`):

- Items: #912 guitarra Stagg (467702,51), #5002 ampli NUX con lista 6%
  (649309,81), #827 funda con lista 10% (44116,48), #783 correa (6026,90),
  #1605 cable (24576,31), #1509 limpiador (42358,47) — cantidad 1 c/u.
- Neto 1.019.909,49 + IVA 21% 214.180,99 = 1.234.090,48 + redondeo
  +10.909,52 → **total $1.245.000**.
- `payment_method='combined'`, `payment_details`: transferencia $750.000
  + tarjeta $495.000 (Naranja X 6 cuotas, plan 56, `card_plan`/`card_installments` seteados).
- Stock descontado en los 6 productos vía `adjust_stock` (auditado,
  user=djp), `SaleVatBreakdown` 21% y `LibroIvaRegistro` creados (1 reg).
- Cliente CF anónimo, ticket (no factura AFIP).

## Informes generados

- `videos_tutoriales/informe_desfasaje_stock_2_acroactivo.pdf` (informe Nro 5,
  diagnóstico + guía del ranking). Script: `scripts/generar_informe_desfasaje_v2.py`.

## Carga de factura/remito con IA (commit 999172d4, deployado 17/11)

Portado del repo de referencia ERPOutlet + adaptado a nuestro flujo:

- `core/erp/services/factura_vision.py`: PDF→PNG (pymupdf) → OpenRouter
  (modelo `nvidia/nemotron-3.5-super-vl:free`, gratis; configurable con
  `FACTURA_VISION_MODELO`) → JSON con proveedor/CUIT/fecha/nro/tipo/IVA
  y por ítem: codigo, cod_barras, descripcion, cantidad, **precio_neto**
  y **precio_lista** por separado, bonif_pct por renglón.
  - OJO: el prompt original pedía "precio de lista SIN IVA" (ambiguo) y
    devolvía los precios CON IVA. Se corrigió para pedir ambas columnas
    por separado — verificado con la factura real A00114-00004081:
    netos exactos (milanesa 35567.60, no 44830).
- `escanear_remito` (`/erp/remito/escanear/`): POST con el archivo →
  matchea proveedor por CUIT→nombre, ítems por codigo_proveedor/barras/
  SKU, y por similitud de nombre devuelve hasta 5 `candidatos` por ítem
  sin match. Devuelve `prod_data` (toJSON completo) para que funcionen
  el lápiz de edición y la tabla "Qué pasará al procesar".
- Template: botón "Escanear factura/remito" + alerta "ítems sin match"
  con select de candidatos. Las líneas entran DIRECTO a la tabla (no
  abre el modal por línea — el operador revisa con el lápiz). Ítems con
  solo precio de lista: el JS calcula el neto con el IVA del producto o
  del comprobante y lo avisa en el estado.
- **API key en `/etc/uwsgi/vassals/uwsgi13.ini` como `env = OPENROUTER_API_KEY=...`
  (fuera del repo)**. Si falta, el endpoint devuelve 422 con mensaje claro.
- Verificado en producción con la factura real: 9/9 ítems con el
  producto correcto como primer candidato (esta factura no trae códigos,
  todo fue por similitud de nombre — muy buena precisión).
- Pendiente: nada se guarda solo — es un borrador; el operador confirma.

## Conteo físico 18/11 — AVEGUAY 90328 (6→4)

Yasmin reportó 2 cajas de menos vs sistema. Auditoría completa del libro de
movimientos: TODO cuadra — conteo nocturno 12/11=20, −11 ventas 13-16/11,
hoy +2 restauradas (cta.cte. #334 eliminada y venta #6883 anulada, ambas
re-registradas enseguida) y −5 entregadas → 6. Las 2 cajas faltantes no
tienen movimiento: salida física no registrada o cobrada como SOY ALAS
(90351). Normalizado 6→4 vía adjust_stock (ref conteo-fisico).

**Sospecha nueva descubierta:** al eliminar cta.cte. #334 se restauró +1 a
pata muslo SOY 90348 (0→1) pero el re-registro #350 descontó SSEBA 90370 —
Yasmin cambió el SKU al re-cargar. 90348 quedó con +1 fantasma y 90370 con
−1 de más. Verificar con ella en el próximo conteo.

## SSL renovado 18/11

`erp.multiliderestech.online` vencía hoy → renovado hasta 16/02/2027 con
`/home/ubuntu/DJENV/bin/certbot renew` (authenticator standalone: parar
lighttpd → renew → start). El deploy-hook rebuilda combined.pem solo.
Fallaron 9 certs por NXDOMAIN en `*.multilideres.com` (DNS caído) y
shoppingformosa.online apunta a otra IP — revisar DNS o limpiar esos certs.

## Fix 19/11 — pvp_final corrupto en productos con iva_rate=0 (DJP, emp 7)

Reporte de Pablo: el POS le mostraba el precio "con el IVA sumando" en
productos que siempre vendió planos. Caso disparador: BATERIA 9V DURACELL
(cod. interno 672, prod 89143) saltó de ~$9.494 a $11.488,95 tras procesar
el remito R-008914 (12/11) — Pablo la vendió 2 veces anuladas y terminó
vendiendo a $9.000 manual (ventas 6900/6902/6911).

- **Bug:** `prod.iva_rate or Decimal('0.21')` en 7 puntos — trataba IVA 0
  como "sin dato" y recalculaba `pvp_final = pvp × 1.21`. El POS muestra
  `pvp_final` → cobraba 21% de más. Corregido a
  `iva_rate if iva_rate is not None else 0.21` en: `procesar_remito`,
  proyección de impacto, datos del modal de margen,
  `actualizar_margen_remito` (remito/views.py), `adjust_margin`,
  `increase_cost` (product/views.py) y apply de costo (models.py).
  OJO: `_line_iva_rate` se dejó igual a propósito — para EXTRAER el neto
  de un precio con IVA sí corresponde caer al % del remito.
- **Dato:** 50 productos emp7 con `iva_rate=0` quedaron con
  `pvp_final = pvp × 1.21` (corruptos por ajustes de margen del 3/11 y
  17/11 y remitos R-000010/R-000015/R-008913/A0004-88675/R-088676).
  Snapshots de MarginAdjustmentHistory prueban que antes tenían
  `pvp_final == pvp`. Corregidos en producción: `pvp_final = pvp`,
  `synced_to_server=False`. Incluye las guitarras del remito R-088676
  (90374/90375): ahora $120.000 plano, no $145.200.
- Empresas 4 y 10 verificadas: 0 productos afectados.
- Regla de lectura: en DJP conviven productos `iva_rate=0.21` (neto+IVA,
  pvp_final=pvp×1.21) y `iva_rate=0` (precio plano, pvp_final=pvp).
  Cualquier cálculo de pvp_final debe respetar el 0.
- Commit `f8777061` pusheado y deployado (GET / → 200).

## 21/11 — Stock fantasma por carga rápida del POS (DJP)

Pablo reportó guitarra 90197 (7 cuerdas Solar) con stock 1 debiendo ser 0.
Auditoría: venta 6714 (13/11 21:22) la dejó en 0; 3 min después un
`quick_add` +1 ("Carga rápida desde la venta", user djp) la volvió a 1 —
clic accidental en el botón "+1" de las sugerencias del buscador del POS,
que sumaba stock SIN confirmación (el Enter por código sí preguntaba).
- Stock corregido a 0 vía adjust_stock (manual, auditado).
- Commit `4c72692f`: el botón "+1" ahora pide `confirm()` igual que el
  camino por Enter. Bump `?v=20261121`. Deployado (GET / → 200).

## 21/11 — Ticket térmico chico/corrido en impresora 80mm (DJP)

Pablo reportó que el ticket salía chico y a la izquierda "como config de
58mm". Los templates `ticket_print.html` y `ticket_budget.html` estaban
hardcodeados a **48mm** (`@page 48mm`, `.ticket 46mm`); `ticket_x.html`
ya usaba 80mm.

- Nuevo campo `Company.ticket_width_mm` (default 48 = comportamiento
  anterior, migración `erp.0024`). Las vistas pasan `paper_mm` /
  `content_mm` (paper−2) a ambos templates; columnas en % para escalar.
- Producción: emp7 (DJP) seteada a **80** → `Company.objects.filter(pk=7).update(ticket_width_mm=80)`.
- Para otra empresa con impresora 58: `update(ticket_width_mm=58)`
  (o el ancho real del rollo; contenido queda ancho−2mm).
- Commit `6ff655ac` pusheado y deployado; migración aplicada, GET / → 200.
- Commit `c243db2e`: logo de empresa en el encabezado del ticket (venta y
  presupuesto), chico (~12mm) y forzado a escala de grises + contraste via
  CSS `filter` — estilo controlador fiscal. Solo si `company.logo` existe;
  usa `company.get_logo_url` (cae a `logo_remote_url` si el archivo no está
  local).

## 24/11 — Fix "Cannot reinitialise DataTable" en Movimientos de Stock

Error tn/3 en `/erp/stock-movement/list/` (reportado por Yasmin, afectaba
a todos). Causa: `{% block javascript %}` está declarado DOS veces en la
jerarquía — en `base/list.html` (dentro de `content`, línea ~50) y en
`base/home.html` (final, línea ~54). Django inserta el contenido del
bloque hijo en AMBAS posiciones → el init inline corría 2 veces.
Las demás listas no fallaban porque cargan su init en `list.js` externos
vía `head_list` (aunque sus handlers inline en `javascript` igual se
bindean doble — latente). Fix: `stock_movement/list.html` usa
`{% block extra_js %}` (declarado una sola vez). Commit `b11bd8af`.
OJO al crear listados nuevos: si el script es inline, usar `extra_js`,
no `javascript`.

## 25/11 — Fix raíz del doble render: `block javascript` renombrado en base/list.html

El problema del bloque duplicado (ver 24/11) no era solo el DataTable:
**TODO** el script inline de `{% block javascript %}` en cualquier hija
de `base/list.html` se incluía y ejecutaba DOS veces → todos los
handlers `$(document).on('click', ...)` quedaban bindeados doble → cada
click en botones de modal generaba 2 POST en paralelo.

Daño medido en producción (auditado vía StockMovement + uwsgi.log):

- **Ajuste de stock del modal duplicado siempre**: 9 pares de
  StockMovement 'manual' a <50ms (prods 88632, 89212, 89456, 89638,
  89728 — user djp; y un producto borrado — user AcroActivo). Ej. hoy:
  Pablo puso 89728 en 0 por conteo físico → se aplicó -1 DOS veces
  (quedó -1) → al procesar remito 188 (0003-00012746) sumó +1 → quedó
  0 en vez de 1. El remito nunca falló; el dato de partida estaba mal.
- **Ajustar Margen / Aumento de Costos también doble**: registros de
  `MarginAdjustmentHistory` en pares idénticos a <1s (ids 19/20 +5%
  sobre 231 prods, 17/18 +20% sobre 28, 15/16, 13/14, 10/11, 7/8 —
  todos emp7). Los aumentos que Pablo quiso aplicar una vez se aplicaron
  DOS veces desde octubre → **márgenes/PVP de DJP posiblemente
  inflados** (ej. 17/11 quiso +5% y quedó +10%; 4/11 quiso +20% y quedó
  +40%). Los `snapshot` de cada registro tienen los valores previos por
  producto si se decide revertir, pero pisan cambios posteriores —
  decisión pendiente con Pablo.
- Productos con posible +1 fantasma por conteo físico duplicado del
  17/11 (verificar físicamente): **89212, 89456, 89638**; 88632 con
  historia confusa (conteo 19/11 -1×2, 20/11 +1×2 → desfasado).

Fix (commit `d45eb283`, deployado 25/11, GET / → 200):

- `base/list.html`: `{% block javascript %}` → `{% block list_javascript %}`
  (conserva el script btnTest en una sola posición). Ahora `javascript`
  solo se declara en `base/home.html` → el override del hijo renderiza
  una única vez al final del body. Verificado: `btnConfirmAdjustStock`
  pasa de 4 a 2 ocurrencias en el HTML renderizado.
- `adjust_stock` en `ProductListView.post`: delta calculado bajo
  `select_for_update`; si `delta==0` responde "sin cambios" sin crear
  movimiento → un doble submit futuro es no-op (idempotente).
- Dato corregido: prod 89728 (#1553) +1 → stock 1 (físico 0 + remito 1),
  movimiento 'manual' con nota explicativa, user djp.

Regla nueva: **nunca redeclarar `{% block javascript %}` ni
`{% block extra_js %}`** en templates intermedios — si un bloque se
declara en dos posiciones de la cadena, el override del hijo se emite
en ambas. Los `{% block %}` de scripts deben tener nombres únicos por
posición.

## 01/12 — PDF de detalle de cuenta corriente (DJP, commit 12983975)

Pablo quería imprimir/entregar el detalle de cada cuenta corriente (el
modal de `employee-account/`).

- Nueva vista `employee_account_detail_pdf` (sale/views.py) + ruta
  `/erp/employee-account/<id>/pdf/` (`erp:employee_account_detail_pdf`).
  PDF A4 reportlab con el mismo estilo del export de listado: empresa,
  "Cuenta Corriente N° X", titular (cliente/empleado), fecha, estado
  (Impago/Pagado/Anulada), notas, fecha de pago, venta relacionada,
  tabla de productos (código/producto/cantidad/precio/subtotal/IVA),
  totales, y tabla de abonos con "Abonado"/"Saldo" cuando hay pagos
  parciales. Footer "Generado por …".
- Botón "PDF" en el footer del modal `#detailsModal`
  (`employee_account_list.html`): `showDetails` arma la URL con
  `{% url ... 0 %}` + replace('/0/', id) y abre en pestaña nueva
  (`inline`, no attachment → imprime directo).
- Permiso `erp.manage_employee_accounts` + chequeo de empresa activa.
- Sin migración (la 0024 ya estaba; en local había que correrla).
- Ya existía `employee_account_pdf_export` (`/erp/employee-account/pdf/`)
  que exporta el LISTADO filtrado — esto es el detalle individual.

## 02/12 — Fix mark_as_paid con venta debt (Nadia Gómez, emp10, commit 2d8eaa4)

Síntoma: Yasmin no podía marcar pagadas las cuentas fiado de Nadia Gómez
(cliente 3469) cobradas por Mercado Pago — alerta genérica de error.

- Causa: el camino `existing_debt_sale` de `mark_as_paid` (cuentas que ya
  tienen su venta `payment_method='debt'` del POS) asignaba
  `account.payment_details = None` para pagos simples →
  `IntegrityError` (la columna es NOT NULL). El 07/11 funcionó porque
  esas cuentas no tenían venta debt y creaban una venta nueva.
- Fix: `payment_details` simple queda `{}` (como el default del campo).
- Hecho en prod vía shell (mismo efecto que el botón): cuentas
  **282, 275, 262, 254** marcadas pagas; ventas debt **5908, 5864, 5723,
  5636** → `payment_method='mp'`, `date_joined`=02/12 (cobro del día,
  $56.000 total), `local_server_response.debt_origin_account` seteado →
  `mark_as_unpaid` las revierte a 'debt' en vez de borrarlas.

## 03/12 — Desfase CAJA SOY ALAS X15KG 90351 (emp10): 18→8

Yasmin reportó stock inflado; físico declara **8 cajas**. Auditoría del
StockMovement: log 100% consistente (18 = +80 manual del 27/11 − 62
vendidos/fiados verificados en ventas confirmadas) → el desfase es
operativo: sobrecuento de la carga manual del 27/11 o salidas sin
registrar (donaciones/roturas — desde el 20/11 emp10 no carga NINGÚN
remito de entrada, todo entra por edición manual de stock).

- Ajuste `manual` −10 → stock 8, user AcroActivo, nota explicativa.
- **Hallazgo peligroso resuelto preventivamente**: remito 147 (factura
  A00114-00004081, pending desde el 12/11) tenía x35 de este producto y
  sus líneas matchean EXACTO las cargas manuales del 13/11 20:43-46
  (Yasmin cargó la mercadería a mano). Procesarlo duplicaría +202
  unidades. Se agregó "NO PROCESAR" en `observaciones` (sigue pending;
  queda la decisión de anularlo).
- Recomendación a Yasmin: entradas por remito (documenta factura), no
  por edición de stock.

## 03/12 — Informe Nro 6: ventas en productos duplicados (emp10)

- `videos_tutoriales/informe_ventas_duplicadas_acroactivo.pdf`
  (script `scripts/generar_informe_duplicados_acroactivo.py`).
- Evidencia clave: venta #6886 cobró pata muslo en DOS fichas
  (90348 SOY x1 + 90370 SSEBA x26, mismo precio $43.000) y alas en dos
  (90328 AVEGUAY + 90351 SOY). La misma mercadería física se vende por
  varios registros → cada ficha se desfasa del físico.
- 90370 SSEBA creada el 13/11 con +80 (la línea SSEBA del remito 147 que
  el remito apunta a 90348) → el pata muslo entró por dos fichas.
- DB local vieja de AcroActivo (db.sqlite3 en repo local): congelada al
  29/10, ÚNICA actividad = venta #5614 el 01/12 20:33 ($50.000 noelma)
  que también se registró online como #7305 a los 4 seg — cobrada en los
  dos sistemas, la física salió una vez.
- Pendiente estructural: unificar fichas duplicadas (18 pata muslo,
  14 medallón, 8 suprema, 6 milanesa, 6 alas) — propuesta de fusión a
  definir con Yasmin.

## 04/12 — Fix planilla de ventas: fiados y cobros CC visibles por día (commit 6a80e79e)

Cintia reportó que "Ranking de Productos" y la planilla por método de
pago nunca coincidían día a día. Causa estructural (no bug de datos):
los fiados (`EmployeeAccountSale`) NO crean `Sale` hasta el cobro → el
día del fiado la planilla quedaba hueca y el día del cobro inflaba
"ventas del día" con plata de mercadería vieja. Ejemplo real 28/11
(emp10): planilla $4.330.000 vs ranking $5.161.000 — los $831.000 eran
los 4 fiados del día. Reconciliación exacta todos los días:
planilla − cobros incluidos + fiados del día = ranking.

Fix en `operator_reports/views.py` + `sales_report.html` (pantalla,
CSV, Excel, PDF):

- Filas nuevas `cc-{id}`: cuentas corrientes creadas en el período
  aparecen en columna Deber/Fiado con badge "CC Titular (fiada
  impaga/cobrada)" — la mercadería salida ya no es invisible.
- Cobros de CC (Sale.related_sale_id de cuenta paga): el importe va a
  columna nueva "Cobros CC" en vez de inflar métodos de pago.
- Cierre contable al pie: Ventas del día | Cobros CC | Fiados |
  Plata que entró (V+cobros) | Mercadería que salió (V+fiados).
  Ventas+fiados == total del ranking del mismo período.
- `EmployeeAccountSale.related_sale_id` es IntegerField plano (no FK):
  para excluir fiados ya ligados a venta debt se usa subquery
  `related_sale_id__in=Sale.objects.filter(payment_method='debt')`.
- Fix extra: la planilla ordenaba filas por string dd/mm/aaaa
  (desordenaba entre días); ahora `sort_key` por fecha real.

Verificado en producción con RequestFactory: 28/11 → 41 filas
(37 tickets + 4 fiados), ventas $4.330.000 + fiados $831.000 =
$5.161.000 = ranking. 02/12 → cobros CC $1.393.000 separados,
ventas reales del día $746.000.

## 04/12 — Fix cierre de caja: anuladas inflaban los totales (commits 977e41ab + a98a6e1a)

Auditoría AcroActivo descubrió $180.000 ficticios en la caja del 01/12:
`form_valid` del cierre (`cash_register/views.py`) computaba los totales
guardados SIN filtrar `status='confirmed'` (las vistas sí lo hacían → la
preview se veía bien pero el snapshot quedaba inflado). Además las cajas
cierran recién al abrir la del día siguiente → una venta podía contarse en
dos cierres (ej. #7316 en cajas 376 y 379).

Fix:

- `compute_sales_totals()` + `sale_payment_parts()`: helpers de módulo que
  unifican totales por método real con desglose de combinadas (incluye el
  formato `{'payments':[...]}` de cobros CC que el código viejo ignoraba).
- `form_valid` usa el helper → solo `confirmed` en el snapshot.
- `discount_sale_from_closed_registers(sale)`: al anular, descuenta la
  venta de las cajas cerradas que la contabilizaron (el cierre ≈ created_at
  de la siguiente caja). Las abiertas no necesitan ajuste (totales vivos).
- Guardia: descuento solo si el cierre está a ≤5 días de la venta — las
  cajas #59–#339 fueron migradas en masa el 29/10/2026 y su `created_at`
  NO es la apertura real (falso positivo para ventas viejas).
- Llamada desde `SaleDeleteView.post` tras marcar `cancelled` (venta local
  + remota anulada antes, igual que siempre).
- Retro-fix en producción: corregidas cajas emp10 #370 (−75k/−75k),
  #374 (−86k), #376 (−149k/−31k), #379 (−31k), #380 (−22k/−40k). emp7 se
  dejó intacto: sus snapshots se computan en el POS local de Pablo y no se
  puede verificar a distancia si incluían las ventas (las vistas en vivo
  ya muestran valores correctos).

## 05/12 — Usuario Peña (jefe, emp10)

Creado por el usuario en producción. Configurado: grupos `operadores` + `admin_empresa`
(82 perms — nivel Yasmin + Libro IVA, empresa, pricelists, delete proveedores/cashmovements).
`is_staff=False` (sin /admin/ — evita borrados que salteen la lógica del ERP) y
`is_superuser=False` (suscripciones solo para superuser). company_id=10.
Fix mismo día: filtro "usuario" en `/erp/stock-movement/list/` ahora limita a
usuarios con movimientos de la empresa activa (antes listaba usuarios de todas
las empresas — aparecía Pablo/djp para AcroActivo). Commit `d2f5df56`.

## 05/12 — Formato "Análisis Inteligente (IA)" en reporte de ventas (commit e4e64d51)

Nueva opción `ai_analysis` en el combo Formato del reporte de ventas. Servicio
`core/erp/services/reporte_ia.py`: arma resumen agregado (ventas vs período
anterior, métodos de pago con desglose combinado, top productos vía
`get_product_ranking_data`, categorías, CC/fiados, ajustes manuales de stock,
patrones día/hora, anulaciones) → OpenRouter → JSON {resumen, alertas,
observaciones, recomendaciones} renderizado por secciones.

**RESUELTO (mismo día)**: modelo `nvidia/nemotron-3-ultra-550b-a55b:free`
(los llama/gemma no existen o están 429 en OpenRouter; nemotron-3.5-lightning
gasta todos los tokens en `reasoning` y devuelve `content` vacío). Clave:
pasar `'reasoning': {'enabled': False}` en el payload — sin eso el modelo
razona y nunca emite el JSON. Verificado end-to-end con datos reales.
El balance incluye variación de inventario (pagos de camión = stock, no pérdida)
y el resumen lleva generado_por + empresa del usuario.

## 05/12 — Corrección #7477 + columna "Ingresado" y nota "anulada s/dev" en ranking

- Ranking de productos: columna **Ingresado** (total + fecha/hora última carga +
  Manual/Remito + "había N al cargar" = stock antes de la última entrada) y nota
  **"−N anulada s/dev (#ticket)"** bajo Cantidad Vendida cuando una venta anulada
  no devolvió stock (las tres salidas: web, CSV, PDF).
- **Ticket #7477** (05/12, $317.000, MP) anulado con "no volvió" y recargado como
  #7486 en efectivo → doble descuento (−3 PM, −2 alas, −2 patitas vs físico).
  Corregido: devolución `sale_cancel` diferida aplicada (stock: PM 80→83, alas
  36→38, patitas 90327 0→2). Regla para Yasmin: **anular para recargar =
  "sí volvió"; mercadería entregada sin ticket válido = "no volvió"**.
- Verificado que el faltante fantasma de 10 PM (27/11→03/12) NO se explica por
  anuladas sin devolución: todas las anuladas de esa ventana devolvieron stock.

## 08/12 — Categoría "FUNDAS Y ESTUCHES" creada (DJP, emp7)

Pablo quería filtrar el reporte de ventas por tipo de producto. En DJP el campo
`cat` se usa como marca (NUSDEO, SAMBONG, ONLY ONE...), no como tipo. Solución:

- Creada `Category` id=8403 "FUNDAS Y ESTUCHES" (company 7, type 'category').
- Reasignados **106 productos** cuyo nombre empieza con `FUNDA`/`ESTUCHE`
  (vía `Product.objects.filter(name__iregex=r'^(FUNDA|ESTUCHE)').update(cat=...)`).
  Origen: NUSDEO 49, ONLY ONE 32, JINCHUAN 7, ANCONA 4, DOBLE AA 3, WESTERN 3 + singles.
- Excluidos a propósito (~37): instrumentos que "incluyen" funda/estuche
  (acordeones, guitarras, ukeleles "con funda", micrófonos "con estuche",
  soporte "mas funda") y "COVER MIC" (cubremics, no estuches).
- Categorías ONLY ONE y MUSIC AREA quedaron en 0 productos (todos eran fundas).
- El proveedor NO se tocó — el filtro del reporte es por categoría.
- OJO: el filtro `detsale__prod__cat_id` trae ventas que *contienen* al menos
  un producto de la categoría — la fila muestra todos los ítems del ticket.

## 09/12 — Jornada DJP (emp7): remitos, costos y redondeo de precios

- **Categoría FUNDAS Y ESTUCHES** (id 8403): 106 productos reasignados
  (nombre empieza FUNDA/ESTUCHE). Pablo filtra el reporte de ventas por esa
  categoría. Proveedores intactos.
- **Fix venta editada** (deploy `9525be33`): el form de edición no mandaba
  `rounding_amount` ni hora → pisaba el total sin redondeo y la fecha a 00:00
  ("la venta se borró"). Campo agregado + se conserva la hora original.
  Reparada #7544 a mano (total $15.500, CashMovement +$4.500 por diferencia
  cobrada de más, caja #389).
- **Bug margen implícito** (deploy `0d648045`): `actualizar_margen_remito`
  computaba el margen del pvp_final tipeado sobre `prod.cost_price` VIEJO;
  `procesar_remito` recalcula con el costo nuevo → el precio se estiraba por
  el % de aumento del costo. Ahora la base es el PU de la línea (como la
  vista previa). Reparados: #88697 →16000, #88813 →7000, #88996 →147000
  (había quedado 269478 por costo casi x2). Otros 12 ítems normalizados a
  números redondos con margen implícito.
- **Convención útil**: descuento por UN solo producto en remito → cargar la
  línea a PRECIO DE LISTA + observación con lo realmente pagado (remito #227:
  Gauchita pagado 3635.76, lista 4636, obs documenta los $200.048 de
  diferencia). `ajuste_costo_pct` del remito solo sirve si el descuento es
  parejo en todas las líneas.
- **emp10**: caja de alas adeudada (ticket #7352 cobró 2, entregó 1; hoy se
  despachó la pendiente) → StockMovement manual -1 en prod 90351 (29→28)
  vinculado a la venta. NO editar el ticket ni crear venta de $0.
- Pendiente: mic violín #88992 quedó 113815.02 (margen 45.15%) — no se
  normalizó por no tener número redondo evidente.

## 11-12/12 — emp10: desfases pata muslo y pollos ENERCOP

- **#7662 anulada sin devolver stock**: Yasmin anuló venta (MP) y la rehizo
  como #7664 (combined) usando `restore_stock=no` → la caja de pata muslo
  se descontó dos veces. Reparado: StockMovement `sale_cancel` +1 en
  prod 90348 (2→3) vinculado a la venta anulada. Enseñanza: para cambiar
  SOLO el método de pago usar el lápiz (editar venta), no anular+rehacer;
  y si anula, elegir "devolver stock: sí".
- **Nota en movimiento #7588** (pata muslo cobrada 10/12 mañana,
  mercadería retirada 09/12 noche): aclaración en su StockMovement.
- **Venta no registrada = desfase de stock**: cobró $80.000 por MP
  (1× N9 ENERCOP 90314) sin hacer ticket → físico 14 vs sistema 15.
  N8 (90345) nunca estuvo mal (sistema 1 = físico 1; el "2 cajas" del
  primer conteo fue error de conteo, no cruce con ticket #7681).
  Reparado: Sale #7691 fechada 11/12 20:45 MP confirmed + StockMovement
  `sale` -1 (15→14). La venta se fechó el día del cobro real (11/12)
  para que entre en la planilla/caja de ese día. OJO campos Sale:
  `cli` (no `client`), sin `notes`/`user` — nota en `budget_notes`,
  usuario solo en el StockMovement.
- **Doble movimiento manual en historial**: guardar el form de producto
  dos veces (doble submit ~2s) loguea dos StockMovement "0→24" idénticos
  — es set absoluto, NO duplica stock; solo duplica la línea. Cosmético.
- Fiados pendientes emp10 al 12/12: CC#399 Braian $240.000 (3× N8),
  CC#400 Sufi $160.000 (2× N9), ambos del 11/12 impagos.

## 23-24/12 — DJP (emp7): POS combinado débito+crédito y remito PVP redondeado

- **Commit `89493451`**: pago combinado ahora admite Tarjeta en ambas partes
  (débito + crédito en la misma venta). Antes el segundo select ocultaba el
  método ya elegido y había un solo radio tipo/plan compartido → una parte
  débito quedaba forzada a plan de crédito con recargo (o un crédito podía
  salir sin recargo). Ahora cada parte tarjeta tiene su propio bloque
  tipo+plan en el paso 2; el recargo se calcula por parte de crédito;
  `payment_details` guarda `card_type`/plan por parte.
- **Commit `40d478c2` + migración 0026**: `DetalleRemito.pvp_final` guarda el
  PVP acordado por línea desde el modal "Ajustar precios". `procesar_remito`
  lo aplica tal cual (pvp = pvpf/(1+IVA), margen implícito vs costo nuevo) en
  vez de recalcular con `ceil(pvp)×1.21` que estiraba el final ~$1-2 por
  encima del redondo cargado (caso remito R-001176: $95.000 cargado →
  $95.001,94 al procesar). Líneas ajustadas solo por margen siguen el
  recálculo de siempre.
- **Reparados 24 productos del R-001176** (vía shell, snapshot en
  MarginAdjustmentHistory): pvp_final al múltiplo de 5 acordado (ej. funda
  20mm 95000, funda 10mm 57000, soportes 18050/11400/23750/50220/36270).
- Pendiente DJP: facturación AFIP (ventas salen pendiente_autorizacion sin
  CAE); panel Consignaciones ya deployado (Finanzas → Consignaciones) —
  propuesto ledger automático de deuda por dueño, aguardando respuesta.

## 24/12 — emp10: venta $106.000 movida al sábado + formato "Cierre semanal"

- Venta sin ticket de $106.000 (la de la auditoría de stock) movida de
  domingo 20/12 a sábado 19/12 19:30 para que caiga en la fila del sábado
  de la planilla de Cintia (era la única diferencia del cierre semanal).
- Commit `f69b4206`: nuevo formato "Cierre semanal (planilla)" en
  Ventas → Reporte de Ventas (Formato, NO "Tipo de Reporte" — ese solo
  fija fechas; "Últimos 7 días" = 7 corridos desde hoy, no vie→jue).
  Una fila por día con Efectivo/MP/Transferencias/Tarjeta/Cheque/Gastos,
  comisión MP 1.6%, totales y bloque "Compras de la semana" itemizado.
- **Convención emp10**: los egresos se cargan como `Expense` (no
  CashMovement). Compras de mercadería = Expense con proveedor cargado
  o descripción que empieza con "CAMION" (CAMION SANTA ANA / NOELMA).
  Gastos = el resto. emp10 no usa remitos de entrada para compras.
- Los dos camiones del 18/12 (NOELMA 1.837.500 + SANTA ANA 16.118.260)
  los había reportado en el cierre anterior → se les cambió `date` a
  17/12 (ids 555/556). El cierre 18-24 muestra solo el camión del 21
  ($13.312.082) = su Excel.
- Export PDF/CSV/Excel del formato weekly_close: commit siguiente —
  `get_weekly_close_data()` compartido + `generate_weekly_close_pdf_report`
  (antes el export caía al generador genérico de ventas).
- Dif. menor conocida: gastos mié 23/12 sistema 128.800 vs su planilla
  128.000 ($800 — el "AGUA" lo anotó distinto).
