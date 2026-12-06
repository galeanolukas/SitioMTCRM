#!/usr/bin/env python3
"""Graba videos tutoriales para Peña (Distribuidora Acro Activo, empresa 10).

Dos videos, grabados contra PRODUCCION con el usuario Pena. Ambos flujos son
de solo lectura (historial de movimientos y ranking de productos): no crean
ni modifican datos.

  historial   Como ver el historial de movimientos de un producto desde el
              inventario (ejemplo: CAJA SOY DE PATA MUSLO IQF X 15KG).

  ranking     Como generar el Ranking de Productos para ver cantidad vendida,
              stock al cierre y stock valorizado.

Los videos quedan en videos_tutoriales/<nombre>.mp4

Uso:
    VIDEO_BASE_URL=https://erp.multiliderestech.online \
    VIDEO_SESSION_KEY=<sessionid generado en el server> \
    DJENV/bin/python scripts/grabar_video_historial_y_ranking.py [historial|ranking|all]

Requisitos: playwright (pip) + google-chrome + playwright install ffmpeg.
"""
import glob
import os
import secrets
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

SCENARIOS = {
    'historial': {
        'output': 'tutorial_historial_stock_producto.mp4',
        'intro': 'CÓMO VER LOS MOVIMIENTOS DE UN PRODUCTO — Ejemplo: PATA MUSLO 15KG — Acro Activo',
    },
    'ranking': {
        'output': 'tutorial_ranking_productos.mp4',
        'intro': 'CÓMO VER VENDIDOS, STOCK Y STOCK VALORIZADO — Ranking de Productos — Acro Activo',
    },
    'ingresado': {
        'output': 'tutorial_ranking_ingresado.mp4',
        'intro': 'NUEVA COLUMNA "INGRESADO" — cuánto entró, cuándo y cómo se cargó — Acro Activo',
    },
    'anular': {
        'output': 'tutorial_anular_venta.mp4',
        'intro': 'CÓMO ANULAR UNA VENTA SIN ROMPER EL STOCK — Acro Activo',
        'sale_id': 7486,  # la venta recargada real (ejemplo didáctico)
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
    env_key = os.environ.get('VIDEO_SESSION_KEY')
    if env_key:
        return env_key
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


def open_browser(p, session_key):
    browser = p.chromium.launch(channel='chrome', headless=True)
    context = browser.new_context(
        viewport={'width': 1600, 'height': 900},
        record_video_dir=RAW_DIR,
        record_video_size={'width': 1600, 'height': 900},
        locale='es-AR',
    )
    context.add_init_script(INIT_JS)
    context.add_cookies([
        {'name': 'sessionid', 'value': session_key, 'url': BASE_URL},
        {'name': 'csrftoken', 'value': secrets.token_urlsafe(32), 'url': BASE_URL},
    ])
    page = context.new_page()
    page.on('dialog', lambda d: d.accept())
    page.set_default_timeout(20000)
    return browser, context, page


def nav_sidebar(page, parent_icon, item_text):
    menu = page.locator(
        'li.nav-item.has-treeview',
        has=page.locator(f'i.{parent_icon}'),
    ).first
    menu.locator('> a.nav-link').click()
    pause(page, 800)
    menu.locator('ul.nav-treeview a', has_text=item_text).click()
    page.wait_for_load_state('networkidle')
    pause(page, 1000)


def save_video(context, browser, output):
    context.close()
    browser.close()
    raw_videos = sorted(glob.glob(os.path.join(RAW_DIR, '*.webm')), key=os.path.getmtime)
    if not raw_videos:
        raise RuntimeError('Playwright no genero ningun video')
    raw = raw_videos[-1]
    out = os.path.join(OUT_DIR, output)
    subprocess.run(
        ['ffmpeg', '-y', '-i', raw, '-c:v', 'libx264', '-pix_fmt', 'yuv420p',
         '-movflags', '+faststart', out],
        check=True, capture_output=True,
    )
    os.remove(raw)
    print('VIDEO=' + out)


def run_historial(p, session_key):
    scn = SCENARIOS['historial']
    browser, context, page = open_browser(p, session_key)

    page.goto(BASE_URL + '/erp/dashboard/')
    page.wait_for_load_state('networkidle')
    caption(page, scn['intro'])
    pause(page, 3500)

    caption(page, 'PASO 1 — Menú Inventario → Productos')
    nav_sidebar(page, 'fa-boxes', 'Productos')
    page.wait_for_url('**/erp/product/list/**')
    pause(page, 2500)

    caption(page, 'PASO 2 — Buscar el producto en la tabla (ej: PATA MUSLO)')
    search = page.locator('.dataTables_filter input').first
    search.click()
    search.type('PATA MUSLO', delay=80)
    pause(page, 2200)

    caption(page, 'PASO 3 — Botón reloj "Historial de stock" en la fila del producto')
    row = page.locator('#data tbody tr', has_text='SOY DE PATA MUSLO').first
    row.locator('.btnStockHistory').click()
    page.wait_for_selector('#modalStockHistory.show', state='visible')
    pause(page, 2500)

    caption(page, 'Cada fila = un movimiento: fecha, tipo, cantidad, stock antes/después, usuario')
    pause(page, 3500)

    # Scroll dentro del modal para recorrer el historial
    page.evaluate("document.querySelector('#modalStockHistory .modal-body').scrollTop = 99999")
    pause(page, 2500)
    page.evaluate("document.querySelector('#modalStockHistory .modal-body').scrollTop = 0")
    pause(page, 2000)

    caption(page, 'En "Detalle" se ve el ticket/remito/ajuste que originó cada movimiento')
    pause(page, 3500)

    caption(page, 'LISTO — Así se audita cada caja que entró o salió del producto')
    pause(page, 3500)
    save_video(context, browser, scn['output'])


def run_ranking(p, session_key):
    scn = SCENARIOS['ranking']
    browser, context, page = open_browser(p, session_key)

    page.goto(BASE_URL + '/erp/dashboard/')
    page.wait_for_load_state('networkidle')
    caption(page, scn['intro'])
    pause(page, 3500)

    caption(page, 'PASO 1 — Menú Reportes → Reporte de Ventas')
    nav_sidebar(page, 'fa-chart-bar', 'Reporte de Ventas')
    page.wait_for_url('**/erp/operator/sales/**')
    pause(page, 2500)

    caption(page, 'PASO 2 — Elegir el período (ej: Últimos 7 días)')
    page.select_option('#report_type', value='weekly')
    pause(page, 1200)

    caption(page, 'PASO 3 — Formato: Ranking de Productos')
    page.select_option('#report_format', value='products')
    pause(page, 1500)

    caption(page, 'PASO 4 — Marcar "Solo productos con ventas" para ver solo lo que salió')
    page.check('#only_sold')
    pause(page, 1500)

    caption(page, 'PASO 5 — Generar')
    page.click('button:has-text("Generar")')
    page.wait_for_selector('#sales-tbody tr', state='visible')
    pause(page, 3000)

    caption(page, 'Columnas clave: Cantidad vendida | Stock al cierre | Stock valorizado | Total vendido')
    pause(page, 4000)

    caption(page, 'Stock valorizado = cajas que quedan × precio de venta = plata en la cámara')
    pause(page, 3500)

    caption(page, 'También se puede filtrar por Categoría o exportar a PDF / CSV')
    pause(page, 3000)

    caption(page, 'LISTO — Con este reporte se controla qué salió y qué quedó por vender')
    pause(page, 3500)
    save_video(context, browser, scn['output'])


def run_ingresado(p, session_key):
    scn = SCENARIOS['ingresado']
    browser, context, page = open_browser(p, session_key)

    page.goto(BASE_URL + '/erp/dashboard/')
    page.wait_for_load_state('networkidle')
    caption(page, scn['intro'])
    pause(page, 3500)

    caption(page, 'IMPORTANTE — Si no se ve la columna nueva, recargar con Ctrl + F5')
    pause(page, 4000)

    caption(page, 'PASO 1 — Menú Reportes → Reporte de Ventas')
    nav_sidebar(page, 'fa-chart-bar', 'Reporte de Ventas')
    page.wait_for_url('**/erp/operator/sales/**')
    pause(page, 2500)

    caption(page, 'PASO 2 — Período (ej: Últimos 7 días) + Formato "Ranking de Productos"')
    page.select_option('#report_type', value='weekly')
    pause(page, 1000)
    page.select_option('#report_format', value='products')
    pause(page, 1500)
    page.check('#only_sold')
    pause(page, 1200)

    caption(page, 'PASO 3 — Generar')
    page.click('button:has-text("Generar")')
    page.wait_for_selector('#sales-tbody tr', state='visible')
    pause(page, 3000)

    caption(page, 'INGRESADO = total de cajas que entraron en el período')
    pause(page, 3500)

    caption(page, 'Abajo del total: fecha y hora de la última carga · Manual o Remito · cuánto había')
    pause(page, 4500)

    caption(page, '"(×2 cargas)" = el producto tuvo más de una entrada en el período')
    pause(page, 3500)

    caption(page, '"—" = no entró mercadería de ese producto en el período')
    pause(page, 3500)

    caption(page, 'LISTO — Si la columna no aparece: Ctrl + F5 para recargar la página')
    pause(page, 4000)
    save_video(context, browser, scn['output'])


def run_anular(p, session_key):
    scn = SCENARIOS['anular']
    browser, context, page = open_browser(p, session_key)
    sale_id = scn['sale_id']

    page.goto(BASE_URL + '/erp/dashboard/')
    page.wait_for_load_state('networkidle')
    caption(page, scn['intro'])
    pause(page, 3500)

    caption(page, 'PASO 1 — Menú Ventas → Ventas (listado de tickets)')
    nav_sidebar(page, 'fa-shopping-cart', 'Ventas')
    page.wait_for_url('**/erp/sale/list/**')
    pause(page, 2500)

    caption(page, 'PASO 2 — En la fila de la venta, el botón tachito "Anular venta"')
    page.wait_for_selector('#data tbody tr a[title="Anular venta"]', timeout=20000)
    search = page.locator('.dataTables_filter input').first
    search.click()
    search.type(str(sale_id), delay=80)
    pause(page, 2500)
    btn = page.locator(f'a[href$="/sale/delete/{sale_id}/"]').first
    try:
        btn.click(timeout=6000)
    except Exception:
        page.goto(BASE_URL + f'/erp/sale/delete/{sale_id}/')
    page.wait_for_load_state('networkidle')
    try:
        page.wait_for_selector('#restore_yes', timeout=8000)
    except Exception:
        page.goto(BASE_URL + f'/erp/sale/delete/{sale_id}/')
        page.wait_for_load_state('networkidle')
        page.wait_for_selector('#restore_yes', timeout=8000)
    pause(page, 2500)

    caption(page, 'El sistema pregunta: ¿la mercadería volvió al depósito/heladera?')
    pause(page, 3500)

    caption(page, 'CASO A — La vas a recargar (pago/producto mal cargado) o sigue en el local → "Sí, volvió"')
    page.evaluate("""
      document.getElementById('restore_yes').closest('.form-check').style.cssText =
        'background:#d4edda;border:3px solid #28a745;border-radius:8px;padding:10px;transition:all .3s';
    """)
    pause(page, 4500)

    caption(page, 'Con "Sí, volvió" el stock REGRESA al inventario y la venta nueva lo descuenta de nuevo')
    pause(page, 4500)

    caption(page, 'CASO B — El cliente ya se llevó la mercadería y NO la recargás → "No, ya se entregó"')
    page.evaluate("""
      document.getElementById('restore_yes').closest('.form-check').style.cssText = '';
      document.getElementById('restore_no').closest('.form-check').style.cssText =
        'background:#f8d7da;border:3px solid #dc3545;border-radius:8px;padding:10px;transition:all .3s';
    """)
    pause(page, 4500)

    caption(page, 'OJO: "No se entregó" descuenta el stock definitivamente — usar solo si la mercadería se fue sin ticket válido')
    pause(page, 4500)

    caption(page, 'En este video NO anulamos nada — solo mostramos las opciones. Apretamos Cancelar')
    page.evaluate("document.querySelector('a[href*=\"sale/list\"]').click()")
    page.wait_for_load_state('networkidle')
    pause(page, 2500)

    caption(page, 'REGLA — ¿La recargás o sigue en el local? → "Sí volvió" | ¿Se fue sin ticket? → "No volvió"')
    pause(page, 5000)
    save_video(context, browser, scn['output'])


def main():
    which = sys.argv[1] if len(sys.argv) > 1 else 'all'
    os.makedirs(RAW_DIR, exist_ok=True)
    for f in glob.glob(os.path.join(RAW_DIR, '*.webm')):
        os.remove(f)

    session_key = make_session_key('Pena', 10)

    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        if which in ('historial', 'all'):
            run_historial(p, session_key)
        if which in ('ranking', 'all'):
            run_ranking(p, session_key)
        if which in ('ingresado', 'all'):
            run_ingresado(p, session_key)
        if which in ('anular', 'all'):
            run_anular(p, session_key)


if __name__ == '__main__':
    main()
