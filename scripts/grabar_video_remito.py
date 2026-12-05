#!/usr/bin/env python3
"""Graba videos tutoriales del proceso de carga de un remito de entrada.

Automatiza Chrome con Playwright y graba la pantalla mientras ejecuta el
flujo. Escenarios disponibles:

  multilideres  Usuario multilideres / MultilideresTech. Muestra el alta de
                categoria, proveedor y productos (modal "Nuevo Producto"),
                con IVA 21% agregado sobre el neto (factura A).

  buscador      Mismo usuario/empresa (MultilideresTech, cuenta de ejemplo).
                Usa productos ya cargados en el inventario via buscador
                (select2) y carga el remito SIN IVA (iva 0), la forma en que
                trabaja el operador de Acro Activo.

El video queda en videos_tutoriales/<nombre>.mp4

Uso:
    DJENV/bin/python scripts/grabar_video_remito.py [multilideres|buscador]

Requisitos: playwright (pip) + google-chrome + playwright install ffmpeg.
"""
import glob
import os
import subprocess
import sys

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')

import django  # noqa: E402

django.setup()

from django.conf import settings  # noqa: E402
from django.contrib.auth import BACKEND_SESSION_KEY, HASH_SESSION_KEY, SESSION_KEY, get_user_model  # noqa: E402
from importlib import import_module  # noqa: E402

BASE_URL = os.environ.get('VIDEO_BASE_URL', 'http://127.0.0.1:8000')
OUT_DIR = os.path.join(BASE_DIR, 'videos_tutoriales')
RAW_DIR = os.path.join(OUT_DIR, 'raw')

# Datos tomados de la factura de ejemplo (FACA0012800004878.pdf)
FACTURA = {
    'supplier': 'AVICOLA SANTA ANA S.A.',
    'cuit': '30-60630423-0',
    'address': 'Av. Independencia 4.437 - Corrientes Capital',
    'phone': '0379-4458068',
    'numero': 'A00128-00004878',
    'fecha': '2026-10-29',
    'items': [
        {'name': 'CAL PATITAS REB. CRUNCH 6KG', 'cant': '3', 'costo': '37520.66'},
        {'name': 'NOE MILANESA DE POLLO 6KG', 'cant': '12', 'costo': '35567.61'},
        {'name': 'CAL MILANESA CLASICA 5KG', 'cant': '5', 'costo': '35845.29'},
    ],
}

SCENARIOS = {
    'multilideres': {
        'user': 'multilideres',
        'company_id': 4,
        'company_label': 'MultilideresTech',
        'output': 'tutorial_carga_remito.mp4',
        'intro': 'CARGA DE REMITO DE ENTRADA — Operador: multilideres / Empresa: MultilideresTech',
        'create_category': True,          # el video muestra el alta de categoria
        'create_supplier': True,          # y de proveedor
        'products_mode': 'modal',         # productos se crean con "Nuevo Producto"
        'numero': FACTURA['numero'],
        'fecha': FACTURA['fecha'],
        'iva': '21',
        'iva_modo': 'agregado',
        'items': [dict(i, unidad='bx') for i in FACTURA['items']],
    },
    'buscador': {
        # Variante: productos ya cargados en el inventario (video 1), se
        # agregan con el buscador y el remito se carga SIN IVA (iva 0),
        # como lo hace el operador de Acro Activo. Se graba igual en la
        # empresa de ejemplo MultilideresTech para no tocar datos reales.
        'user': 'multilideres',
        'company_id': 4,
        'company_label': 'MultilideresTech',
        'output': 'tutorial_remito_buscador_sin_iva.mp4',
        'intro': 'REMITO CON PRODUCTOS DEL INVENTARIO — SIN IVA — Operador: multilideres / MultilideresTech',
        'create_category': False,
        'create_supplier': False,
        'products_mode': 'search',
        'numero': '0004-00008912',
        'fecha': '2026-11-05',
        'iva': '0',
        'iva_modo': 'incluido',
        'items': [
            {'name': 'CAL PATITAS REB. CRUNCH 6KG', 'cant': '3', 'term': 'PATITAS'},
            {'name': 'NOE MILANESA DE POLLO 6KG', 'cant': '12', 'term': 'NOE'},
            {'name': 'CAL MILANESA CLASICA 5KG', 'cant': '5', 'term': 'CLASICA'},
        ],
    },
}

# Cursor rojo en cada click + barra de subtitulo fija abajo.
INIT_JS = r"""
document.addEventListener('mousedown', function (e) {
  var d = document.createElement('div');
  d.style.cssText = 'position:fixed;left:' + (e.clientX - 14) + 'px;top:' + (e.clientY - 14) +
    'px;width:28px;height:28px;border-radius:50%;background:rgba(220,53,69,.55);' +
    'border:2px solid rgba(220,53,69,.9);z-index:2147483646;pointer-events:none;' +
    'transition:transform .35s ease-out,opacity .45s';
  document.body.appendChild(d);
  setTimeout(function () { d.style.transform = 'scale(1.7)'; d.style.opacity = '0'; }, 30);
  setTimeout(function () { d.remove(); }, 600);
}, true);

(function () {
  function ensureCaption() {
    var el = document.getElementById('__tutorial_caption');
    if (!el) {
      el = document.createElement('div');
      el.id = '__tutorial_caption';
      document.documentElement.appendChild(el);
    }
    var txt = localStorage.getItem('__tutorial_caption') || '';
    el.style.cssText = 'position:fixed;bottom:0;left:0;right:0;background:rgba(0,0,0,.78);' +
      'color:#fff;font:600 21px/1.5 Arial,sans-serif;padding:12px 28px;' +
      'z-index:2147483645;text-align:center;pointer-events:none;' +
      (txt ? 'display:block' : 'display:none');
    el.textContent = txt;
  }
  setInterval(ensureCaption, 300);
})();
"""


def make_session_key(username, company_id):
    user = get_user_model().objects.get(username=username)
    engine = import_module(settings.SESSION_ENGINE)
    s = engine.SessionStore()
    s[SESSION_KEY] = str(user.pk)
    s[BACKEND_SESSION_KEY] = 'django.contrib.auth.backends.ModelBackend'
    s[HASH_SESSION_KEY] = user.get_session_auth_hash()
    s['company_id'] = company_id
    s.create()
    return s.session_key


def caption(page, text):
    page.evaluate("t => localStorage.setItem('__tutorial_caption', t)", text)


def pause(page, ms):
    page.wait_for_timeout(ms)


def main():
    scenario_name = sys.argv[1] if len(sys.argv) > 1 else 'buscador'
    scn = SCENARIOS[scenario_name]

    os.makedirs(RAW_DIR, exist_ok=True)
    # Limpiar webm de corridas anteriores para ahorrar disco
    for f in glob.glob(os.path.join(RAW_DIR, '*.webm')):
        os.remove(f)

    session_key = make_session_key(scn['user'], scn['company_id'])

    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch(channel='chrome', headless=True)
        context = browser.new_context(
            viewport={'width': 1600, 'height': 900},
            record_video_dir=RAW_DIR,
            record_video_size={'width': 1600, 'height': 900},
            locale='es-AR',
        )
        context.add_init_script(INIT_JS)
        # Cookie CSRF: los POST de DataTables (searchdata) usan el header
        # X-CSRFToken leido de esta cookie; sin ella responden 403 y la
        # pagina redirige a /login -> /erp/launcher/.
        import secrets
        context.add_cookies([
            {'name': 'sessionid', 'value': session_key, 'url': BASE_URL},
            {'name': 'csrftoken', 'value': secrets.token_urlsafe(32), 'url': BASE_URL},
        ])
        page = context.new_page()
        page.on('dialog', lambda d: d.accept())
        page.set_default_timeout(15000)

        def tipo(sel, text, delay=45):
            page.click(sel)
            page.fill(sel, '')
            page.type(sel, text, delay=delay)

        def nav_sidebar(parent_icon, item_text):
            """Abre un menu del sidebar (treeview) y clickea la opcion."""
            menu = page.locator(
                'li.nav-item.has-treeview',
                has=page.locator(f'i.{parent_icon}'),
            ).first
            menu.locator('> a.nav-link').click()
            pause(page, 800)
            menu.locator('ul.nav-treeview a', has_text=item_text).click()
            page.wait_for_load_state('networkidle')
            pause(page, 800)

        def buscar_producto(term, pick):
            """Abre el select2, escribe el termino y elige la opcion."""
            page.click('.select2-selection')
            page.wait_for_selector('.select2-search__field', state='visible')
            page.type('.select2-search__field', term, delay=90)
            opt = page.locator('.select2-results__option', has_text=pick).first
            opt.wait_for(state='visible')
            pause(page, 600)
            opt.click()

        # --- Portada: dashboard -------------------------------------------
        page.goto(BASE_URL + '/erp/dashboard/')
        page.wait_for_load_state('networkidle')
        caption(page, scn['intro'])
        pause(page, 3500)

        step = 0

        # --- Alta de categoria (opcional) ----------------------------------
        if scn['create_category']:
            step += 1
            caption(page, f'PASO {step} — Crear la categoría del producto (si no existe)')
            nav_sidebar('fa-boxes', 'Categorías')
            pause(page, 800)
            page.click('.card-footer a:has-text("Nuevo registro")')
            page.wait_for_load_state('networkidle')
            pause(page, 1000)
            page.select_option('#id_company', label=scn['company_label'])
            tipo('#id_name', 'CONGELADOS')
            tipo('#id_desc', 'Productos congelados')
            pause(page, 800)
            page.click('button[type=submit]')
            page.wait_for_selector('#ajaxModalConfirm', state='visible')
            pause(page, 900)
            page.click('#ajaxModalConfirm')
            page.wait_for_url('**/erp/category/list/**')
            pause(page, 1800)

        # --- Alta de proveedor (opcional) ----------------------------------
        if scn['create_supplier']:
            step += 1
            caption(page, f'PASO {step} — Dar de alta el proveedor de la factura')
            nav_sidebar('fa-truck', 'Proveedores')
            page.click('.btnAdd')
            page.wait_for_selector('#myModalSupplier.show', state='visible')
            pause(page, 700)
            page.select_option('#myModalSupplier #id_company', label=scn['company_label'])
            tipo('#myModalSupplier #id_name', FACTURA['supplier'])
            tipo('#myModalSupplier #id_cuit', FACTURA['cuit'])
            tipo('#myModalSupplier #id_address', FACTURA['address'])
            tipo('#myModalSupplier #id_phone', FACTURA['phone'])
            pause(page, 900)
            page.click('#myModalSupplier button[type=submit]')
            page.wait_for_selector('#ajaxModalConfirm', state='visible')
            pause(page, 900)
            page.click('#ajaxModalConfirm')
            page.wait_for_selector('#myModalSupplier', state='hidden')
            pause(page, 2000)

        # --- Remito: cabecera ----------------------------------------------
        step += 1
        caption(page, f'PASO {step} — Cargar el remito con los datos del comprobante')
        nav_sidebar('fa-truck', 'Remitos')
        page.click('.card-footer a:has-text("Nuevo")')
        page.wait_for_url('**/erp/remito/add/**')
        page.wait_for_load_state('networkidle')
        pause(page, 1200)

        page.select_option('#id_tipo', label='Entrada')
        page.select_option('#id_supplier', label=FACTURA['supplier'])
        pause(page, 600)
        tipo('#id_numero', scn['numero'])
        page.fill('#id_fecha', scn['fecha'])
        if scn['iva'] != '0':
            tipo('#id_iva_porcentaje', scn['iva'])
            page.select_option('#id_iva_modo', value=scn['iva_modo'])
        tipo('#id_observaciones', 'Ingreso según comprobante ' + scn['numero'])
        pause(page, 1000)

        # --- Remito: lineas -------------------------------------------------
        for i, item in enumerate(scn['items'], 1):
            if scn['products_mode'] == 'modal':
                caption(page, f'PASO {step}.{i} — Alta y carga del producto: {item["name"]}')
                page.click('button[onclick="mostrarModalNuevoProducto()"]')
                page.wait_for_selector('#modalNuevoProducto.show', state='visible')
                pause(page, 700)
                tipo('#nuevoProductoNombre', item['name'])
                page.select_option('#nuevoProductoCategoria', label='CONGELADOS')
                tipo('#nuevoProductoPrecioCosto', item['costo'])
                page.select_option('#nuevoProductoUnidad', value=item.get('unidad', 'bx'))
                pause(page, 900)
                page.click('button[onclick="crearNuevoProducto()"]')
                page.wait_for_selector('#modalNuevoProducto', state='hidden')
                pause(page, 900)
            else:
                caption(page, f'PASO {step}.{i} — Buscar el producto en el inventario: {item["name"]}')
                buscar_producto(item['term'], item['name'])
                pause(page, 900)
            tipo('#cantidad', item['cant'])
            pause(page, 500)
            page.click('button[onclick="agregarProducto()"]')
            pause(page, 1300)

        # --- Guardar --------------------------------------------------------
        # Dejar el buscador limpio: si queda un producto seleccionado con
        # cantidad/precio, al guardar el formulario pregunta si agregarlo y
        # se duplicaria la linea.
        page.evaluate(
            "$('#productSelect').val(null).trigger('change');"
            "$('#cantidad').val('');$('#precioUnitario').val('');"
        )
        step += 1
        caption(page, f'PASO {step} — Guardar el remito')
        pause(page, 800)
        page.click('button[type=submit]:has-text("Guardar registro")')
        page.wait_for_url('**/erp/remito/list/**')
        page.wait_for_load_state('networkidle')
        pause(page, 2000)

        # --- Detalle + procesar ---------------------------------------------
        step += 1
        caption(page, f'PASO {step} — Abrir y verificar el detalle del remito')
        row = page.locator('tr', has_text=scn['numero']).first
        row.locator('a[title="Ver detalle"]').click()
        page.wait_for_url('**/erp/remito/detail/**')
        page.wait_for_load_state('networkidle')
        pause(page, 3000)

        step += 1
        caption(page, f'PASO {step} — Procesar el remito: actualiza stock y costos')
        page.click('button:has-text("Procesar")')
        # El confirm() se acepta automaticamente; esperar reload
        page.wait_for_load_state('load')
        pause(page, 1500)
        page.wait_for_load_state('networkidle')
        pause(page, 3000)

        caption(page, 'LISTO — El remito quedó procesado y el stock actualizado')
        pause(page, 3500)

        context.close()
        browser.close()

    raw_videos = sorted(glob.glob(os.path.join(RAW_DIR, '*.webm')), key=os.path.getmtime)
    if not raw_videos:
        raise RuntimeError('Playwright no genero ningun video')
    raw = raw_videos[-1]
    out = os.path.join(OUT_DIR, scn['output'])
    subprocess.run(
        ['ffmpeg', '-y', '-i', raw, '-c:v', 'libx264', '-pix_fmt', 'yuv420p',
         '-movflags', '+faststart', out],
        check=True, capture_output=True,
    )
    print('VIDEO=' + out)


if __name__ == '__main__':
    main()
