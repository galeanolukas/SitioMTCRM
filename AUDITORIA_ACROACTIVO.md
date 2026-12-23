# Auditoría Acro Activo (empresa 10) — pata muslo / alas / fiados

Registro de datos verificados del proceso. Todo número fue chequeado contra la
base de producción (`erp.multiliderestech.online`, VPS 148.230.73.167).
Fecha de referencia del servidor: diciembre 2026.

**Objetivo**: llegar al correcto funcionamiento del sistema — informes sin datos
incorrectos + eliminar faltantes. Ya está probado que el stock físico está
correcto; lo que falla es el sistema o la forma de cargarlo.

---

## 1. Estado verificado del ledger (StockMovement existe desde el 12/11)

- PATA MUSLO x15 ficha única: **90348** (SOY IQF) — 188 movimientos auditados.
- ALAS x15 ficha única: **90351** (SOY) — 92 movimientos; AVEGUAY 90328 sigue
  activa con 19 movs (duplicado pendiente de unificar).
- Todo `sale` / `employee_account` / `sale_cancel` / `manual` queda con
  `stock_before` → `stock_after`, usuario, nota y hora.
- Ventas anteriores al 12/11 NO tienen movimientos (el ledger no existía) —
  por eso fichas ZZ DUP viejas tienen ventas históricas sin movimientos.

## 2. Carga y drenaje de pata muslo x15 (semana 27/11→03/12)

| Fecha | Evento | Stock |
|---|---|---|
| 26/11 19:54 | Venta deja ficha en 0 (última del lote de 135 del 20/11) | 0 |
| **27/11 19:57:27** | **Carga manual +150** (formulario, sin remito) | 150 |
| 27/11 20:26→ | primeras ventas reales | 139 cierre |
| 28/11 | −38 vendidas, −8 fiadas | 93 |
| 30/11 | −22 vendidas, +2 anuladas | 73 |
| 01/12 | −42 vendidas, −1 fiada, +2 anuladas | 32 |
| 02/12 | −8 vendidas, −6 fiadas | 18 |
| 03/12 | −8 vendidas, **−10 ajuste conteo** (faltante real) | 0 |
| 04/12 | — | **0** |

- Esperado según sistema: 12 — físico contado: 2 → **faltante real ~10 cajas**
  (~$400.000) que salieron sin ticket ni fiado.
- Todas las cajas registradas salieron a $43.000 exactas; medios de pago normales.
- Fiadas tienen titular: ctas 378 Ariadna (1), 379 Pollería Águila (7),
  383 SUFI (1), 384 Braian (1), 385 Pollería Águila (1), 386 Marisa Orquera (4).

## 3. Alas x15 (90351): sin faltante real

- +80 (27/11) − 63 vendidas − 7 fiadas = 10 esperado.
- Primer conteo (8, solo cámara) → ajuste −10 ficticio; segundo conteo
  (13, cámara + heladera) → +11. **El "faltante" era mercadería en la heladera.**
- Stock 04/12: 8 (tras vender 3 más). Regla: contar cámara + heladera juntas.

## 4. Hipótesis descartadas (verificadas una por una)

| Hipótesis | Verificación | Resultado |
|---|---|---|
| Yasmin vendió stock que no tenía en sistema antes de la carga del 27/11 | Único ticket pre-carga: #7144 09:49 = cobro cta 356 (Jorge Meza, fiada 21/11, no toca stock). Primera venta real 20:26, post-carga. Movimientos con `stock_before ≤ 0`: **0**. Ventana ficha en 0 (26/11 19:54→27/11 19:57): **0 movimientos** | **DESCARTADA** — nunca vendió cajas fantasma |
| Ventas a precio raro / medio de pago sospechoso | 135 cajas todas a $43.000 exactas; métodos efvo/MP/combinado/tarjeta todos íntegros | Descartada |
| Anulaciones que no devuelven stock | #7231, #7271, #7294 → las 3 devolvieron correctamente (+2, +2, +2 bruto) | Descartada |
| Faltante escondido en ficha SSEBA | 90370 cargó +80 el 13/11 y drenó a 0 el 18/11 (38 movs); 90369 nunca tuvo stock; ambas en 0 al cerrar | Descartada |
| El faltante de alas era real | Segundo conteo 13 (cámara+heladera) | Era error de conteo |
| Diferencia ranking vista vs PDF | Misma función `get_product_ranking_data` — datos idénticos | Nunca existió |

## 5a. Ranking: columna "Stock al cierre" (commit ed637f71, deployado 04/12)

- Antes mostraba el stock de HOY sin importar el período filtrado.
- Ahora `get_product_ranking_data` reconstruye el stock al cierre del período
  desde `StockMovement`: último movimiento ≤ end_date → `stock_after`; si no
  hay, primer movimiento posterior → `stock_before`; si nunca tuvo → stock actual.
- Verificado prod: 27/11 → 11 vendidas / stock 139; 28/11 → 46 / 93;
  27/11→03/12 → 140 / 0. Aplica a vista web, CSV y PDF del ranking.

## 5. Causa raíz de los informes que no cerraban (YA ARREGLADO, commit 6a80e79e + c8b2578f)

- Planilla (método de pago) contaba plata/tickets del día; el fiado no crea
  ticket hasta el cobro → día del fiado "hueco", día del cobro "inflado".
- Fix deployado: filas de fiados con titular, columna "Cobros CC",
  línea de cierre `ventas + fiados = ranking`, PDF landscape.
- Fórmula verificada exacta los 5 días hábiles:
  `planilla − cobros CC + fiados del día = ranking` (en $ y en unidades).

## 5b. Detalle día a día verificado (90348, ledger completo)

| Día | Apertura | Eventos auditados | Cierre |
|---|---|---|---|
| 27/11 | 0 | +150 carga 19:57 → 10 tickets −11 (primera venta 20:26). Cobro #7144 (cta 356) solo plata | 139 |
| 28/11 | 139 | −38 vendidas (19 tickets, ráfaga 21:02–21:12) − 8 fiadas (cta 378 −1, cta 379 −7) | 93 |
| 29/11 | 93 | cerrado | 93 |
| 30/11 | 93 | −22 vendidas +2 anuladas (#7231, #7271 — correcciones de caja al minuto) | 73 |
| 01/12 | 73 | −42 vendidas +2 anuladas (#7294) −1 fiada SUFI (cta 383, impaga). #7312: 20 cajas de una | 32 |
| 02/12 | 32 | −6 fiadas (ctas 384/385/386) −8 vendidas. Cobros sin tocar stock: #7321 (cta 379), #7328 (cta 386 — fiada 17:38, paga 17:54) | 18 |
| 03/12 | 18 | −6 vendidas → 12 a las 11:48. **17:19 ajuste −10** (físico 2 vs sistema 12, recuento camara+heladera, user AcroActivo). Cobro #7383 (cta 385). −2 vendidas → 0 | **0** |

Verificado: 0 ventas con `stock_before ≤ 0` en toda la ficha (nadie vendió lo que
no estaba cargado). El ticket de cobro NO genera movimiento de stock — el
descuento ocurre al fiar, no al pagar. Cta 388 (suprema) abierta 18:37, un
minuto después de pagar la 385 — ciclo normal de mayorista.

## 6. Faltante real confirmado — el problema a atacar

- **~10 cajas de pata muslo salieron del depósito sin registro** (fiado de
  palabra / venta no cargada / consumo). No es error de cálculo del sistema.
- Pata muslo es el artículo de mayor rotación (140 cajas/semana registradas):
  donde más fácil sale mercadería "de palabra".

## 7. Informes generados (videos_tutoriales/)

- `informe_fix_reportes_fiados_cobros.pdf` — Nro 9: problema, prueba y solución.
- `informe_ventas_diarias_patamuslo_alas.pdf` — Nro 10: ventas + stock día a día.
- `tickets_patamuslo_28-11.pdf` y `tickets_patamuslo_27-11_al_03-12.pdf` —
  detalle ticket por ticket (anulados rojo, cobros CC verde).
- `informe_rendicion_patamuslo_alas.pdf` — Nro 8: rendición de caja.

## 8. Pendientes / siguientes verificaciones

- [ ] Unificación del resto de duplicados (grupo A listo; grupo B espera
      respuesta de Yasmin sobre marcas NOELMA/AVEGUAY/SOY/SSEBA intercambiables).
- [ ] Alas: AVEGUAY 90328 vs SOY 90351 aún conviven (19 vs 92 movs).
- [ ] Muslo x3kg: dos fichas activas (90257 y 90262) vendiendo en paralelo.
- [ ] Proceso para salidas informales: ¿bloquear despacho sin ticket/fiado?
      Regla ya propuesta: todo lo que sale pasa por POS o cuenta corriente.
- [ ] Revisar si otras cargas "manuales" (+135 del 20/11, +150 del 27/11)
      corresponden a remito/factura real o a conteo.

## 9. Forense final del faltante (04/12) — todo descartado en DB

Ronda de verificación completa sobre la ventana 27/11→04/12:

- **Ventas sin movimiento de stock**: ninguna — todas las líneas "sin
  movimiento" son cobros de CC (la mercadería ya se descontó al fiar).
  Incluido #7289 con ficha ZZ DUP 90370 = cobro de cta 351 (fiada 18/11).
- **Anulaciones con pata muslo**: solo 3 (#7231, #7271, #7294), todas con
  `sale_cancel` correcto. #7294 tiene ventana física de 21 min (máximo
  2 cajas de las 10).
- **CC anuladas en el período**: ninguna (las únicas son de octubre).
- **Corte de ledger**: único salto −13 el 12/11 (día del deploy, antes de
  que el ledger capturara ventas) — histórico, no de esta semana.
- **Stock negativo en fichas**: ninguno — nadie cobró pata muslo por otra
  ficha.
- **Remitos**: el último cargado es #147 (12/11, sigue pending) — TODAS las
  cargas desde entonces fueron números tipeados a mano, sin comprobante.
- **Facturas del 04/12 verificadas**: A00121-00004482 (125 pata muslo + 50
  alas + 12 cogote + 12 enercop8 + 8 carne mec + 9 milanesa 5kg + 20
  milanesa 6kg + 10 menudos) y A00121-00004501 (10 suprema AVEGUAY) —
  Jazmín cargó las 9 líneas exactas y en las fichas correctas (incluida la
  trampa AVEGUAY vs NOELMA y Enercop Nº8 vs Nº9).

### Conclusión matemática del faltante

`error_de_carga + salidas_sin_registro = 10` — indistinguible desde el
sistema. Hipótesis vivas en orden: (1) la carga +150 del 27/11 fue ~140
real (sin remito, tipeada); (2) el conteo del 03/12 erró hacia abajo (ese
mismo día el primer conteo de alas dijo −10 y el recuento encontró +11);
(3) salidas de palabra sin comprobante. Prueba definitiva: contar físico
ahora — el sistema dice 112; si da 122, las 10 nunca salieron.

## 10. Bugs encontrados y corregidos en la auditoría

- **Cierre de caja inflado por anulaciones** (04/12, commits 977e41ab +
  a98a6e1a): `form_valid` guardaba totales sin filtrar `status='confirmed'`
  → la caja del 01/12 reportaba $180.000 de más (#7294 −149k cash, #7316
  −31k mp contada en dos cajas por el cierre al día siguiente). Fix:
  snapshot solo `confirmed` + descuento automático al anular en
  `SaleDeleteView`. Cajas históricas emp10 corregidas al centavo.
- **Timezone verificado**: las 17 ventas post-21:00 ART (ráfaga del 28/11,
  $3.015.000) caen en el día local correcto — el fix del 13/11 funciona.
  Las cajas agrupan por fecha de negocio local.

## 11. Ciclo anterior verificado: +135 del 20/11 → 26/11 (cierre perfecto)

| Día | Apertura | Eventos | Cierre |
|---|---|---|---|
| 20/11 | 0 | +135 carga 19:06 → 17 ventas −44 (#6946 de −25), fiado cta 355 −2, anulada +1 (#6951) | 89 |
| 21/11 | 89 | 18 ventas −41, fiados ctas 356 (−4), 358 (−1), 359 (−1) | 42 |
| 22/11 | 42 | domingo | 42 |
| 23/11 | 42 | 16 ventas −21, fiado cta 362 −1 | 20 |
| 24/11 | 20 | 2 ventas −2, fiados ctas 366 (−1), 367 (−5), 373 (−1); CC anulada/re-hecha neto correcto | 10 |
| 25/11 | 10 | sin movimientos | 10 |
| 26/11 | 10 | #7123 −1 → #7140 −9 (19:54) | **0** |

**135 cargadas = 119 vendidas netas + 16 fiadas netas → 0 exacto, sin ajuste.**

Contraste clave: el ciclo 20/11 cerró en cero solo por salidas registradas;
el ciclo 27/11 necesitó un ajuste −10 para cerrar. Si las cargas venían bien
(en el ciclo 20/11 el proceso funcionó), el −10 apunta a: carga 27/11
sobrestimada O 10 salidas sin registro ESA semana (que además tuvo 154
cajas en 5 días vs 135 en 7 — el doble de exposición a salidas informales).

## 12. Carga del 27/11 verificada contra facturas A00120-00004741/4747 (26/11)

Factura 4741: pata muslo **150 → +150 (90348) EXACTO**, alas 80→+80, carcasa
12→+12, carne mecánica 8→+8, milanesa NOELMA 6kg 25→+25. Factura 4747:
suprema 20→+20 (90377 AVEGUAY, ficha correcta), Enercop Nº9 10→+10 (90314),
Nº10 5→+5 (90378).

Discrepancias menores (no explican las 10 cajas): milanesa clásica 5kg factura 6
cargó 3 (+15 al producto 1kg — ¿reempaque?), patitas 9→8, medallón jamón 9→8,
medallón espinaca 1→0, chicken finger facturado como caja 5kg cargó +5 en
ficha "Bastones 1kg". Sin factura: +12 bifecitos, −4 Enercop Nº8 (baja).

**Consecuencia**: hipótesis "carga inflada" REFUTADA — la factura respalda las
150. El −10 del 03/12 es mercadería facturada que no está: o salió sin
registro, o el conteo del 03/12 erró (verificable: sistema dice 112; físico
122 = nunca faltó).

## 13. Análisis del dinero de las 10 cajas faltantes

Verificado 27/11→05/12: **cero CashMovement manuales** en toda la ventana y los
cierres de caja (post-corrección de anuladas) matchean exacto sus ventas
confirmadas — sin sobrantes. Si las 10 cajas se vendieron por fuera del
sistema, la plata tampoco entró a caja: o salieron sin cobrar, o se cobraron
informalmente sin registrar.

Impacto: 10 × $43.000 PVP = **$430.000** de ingreso potencial perdido;
10 × $33.219,91 costo neto (factura 4741) = **$332.199** ya pagados a Avícola.
La pérdida mínima real es el costo: $332.199.

Contraste: ciclo 20/11 (135 cajas) cerró perfecto con cada venta registrando
su plata; el faltante ocurrió solo en la semana de mayor rotación (154 cajas
en 5 días hábiles, ráfagas de 12 tickets en 10 minutos).

## 14. Cierre del diagnóstico — 05/12

Con la carga +150 confirmada por factura (§12) y la plata ausente de caja (§13),
la hipótesis de conteo erróneo queda descartada en la práctica: el ajuste −10
del 03/12 igualó sistema a físico tras un recuento completo (cámara+heladera)
y cualquier conteo posterior da el valor del sistema por construcción — las 10
cajas no pueden "reaparecer".

**Conclusión**: entre el 27/11 19:57 y el 03/12 17:19 salieron del depósito 10
cajas de pata muslo sin ticket, sin fiado y sin plata registrada. El sistema
nunca falló: registró todo lo que le informaron; el faltante es un problema de
PROCESO (salidas de mercadería sin comprobante), no de software.

Costo de la pérdida: $332.199 pagados a Avícola / $430.000 de venta potencial.

**Recomendación de proceso** (a definir con AcroActivo): regla "nada sale del
depósito sin ticket o fiado cargado en el momento", o un tipo de movimiento
"salida sin cobro" para registrar retiros informales con responsable y motivo.

## 15. Reconciliación 18–21/12 (reporte de Yasmin, 21/12)

Yasmin reportó: milanesa NOELMA 6kg sistema 20 vs físico 19; pata muslo
15kg sistema 14 vs cámara 11; **sobrante de $106.000 en efectivo**.

**Verificación de sistema**: ambas cadenas de StockMovement son
internamente consistentes, sin saltos ni anulaciones sin restaurar:

- Milanesa #90216: 6 → −2 (vta 7908) → +30 carga manual → −1,−1,
  −3 (CC409), −2, −6, −1 (CC411) = 20.
- Pata muslo #90400 (alta nueva 18/12): +130 → −103 en 47 ventas
  (incl. #7990 ×30, #8014 ×6) → −13 en 4 fiados (CC406/408/409/411) = 14.

Falsa alarma descartada: ventas #5759/5840/7980/8028 "sin movimientos"
resultaron ser **ventas-cobro de fiados** (payment mark_as_paid crea Sale
con `local_uuid` uuid4 plano sin tocar stock — el stock ya se descontó al
crear el fiado). No son ventas perdidas.

**Sobrante $106.000**: Yasmin confirmó = venta en efectivo NO ticketeada:
1 pata muslo X3KG + 1 caja milanesa + 1 caja pata muslo 15kg
(13+50+47=110; cobraron 106 — precio editado/descuento).

**Pata muslo**: sistema 130−103 ventas −13 fiados = 14 vs físico 11.
La venta #7990 del 19/12 (−30 cajas en una entrega) es sospechosa de
error de carga física. Pendiente confirmar conteo del comprador/chofer.

## 16. Pollos ENERCOP N°8/N°9 — resolución (21/12)

- La carga del camión (25 cajas N°9) entró en la ficha NOELMA #90233, no
  en la ENERCOP N°9 #90314 (sigue en 0). Todo el flujo de ventas/fiados
  de N°9 operó sobre NOELMA.
- Hipótesis del sábado ("la caja abierta para suelto era N°8 y el −1
  cayó en NOELMA") **descartada por el conteo del 21/12**: sistema
  NOELMA=1 y físico N9=1 — el −1 del 18/12 20:11 fue correcto (la caja
  abierta para pollo suelto SÍ era N°9).
- 21/12 ~21:00: Yasmin movió la última caja NOELMA (1→0) a la ficha N°8
  (+1) para poder cargar el fiado **CC #414 ZALAZAR $407.000** (1 caja
  pollo + 5 pata muslo + 1 soy alas + 1 milanesa). Físico N9=1 = la caja
  etiquetada de Zalazar pendiente de retiro. Stock pollos cierra 0=0.

## 17. Corrección CC #414 — milanesa en ficha equivocada (21/12)

Yasmin reportó que la milanesa del fiado Zalazar era NOELMA 6kg, no
CLASICA 5kg. Corregido en producción: det 548 → prod 90216; stock
90275 +1 (0→1), 90216 −1 (15→14), movimientos `manual` con ref
"Correccion CC #414". Total del fiado sin cambio ($407.000).
Este cruce también resuelve el −1 físico de milanesa del reporte
matutino (la caja que faltaba era la de Zalazar, no una venta sin
ticket).

**Pendientes abiertos**: 2 cajas pata muslo 15kg sin ticket (sospechosa
la entrega mayorista #7990 de 30 cajas del 19/12); verificación física
de PATA MUSLO X3KG (#90260: sistema 4, esperado 3 si la venta de $106K
fue real); confirmar si la venta de $106.000 se carga retroactivamente.

## 18. Cierre definitivo del ciclo de pollos + venta sin ticket (noche 21/12)

**Hipótesis del sábado descartada**: el −1 manual del 18/12 20:11 en NOELMA
era CORRECTO — la caja abierta para pollo suelto era una N°9, no una N°8.
Prueba: antes de los ajustes de la noche, sistema NOELMA=1 y físico N9=1;
sistema N°8=0 y físico N8=0. Coincidencia exacta sin corrección.

**Movimientos de Yasmin 21/12 ~21:00 AR**: ajuste manual −1 NOELMA (1→0)
y +1 ENERCOP N°8 (0→1), luego fiado **CC #414 ZALAZAR $407.000**
(1 caja pollo + 5 pata muslo 15kg + 1 soy alas + 1 milanesa). Movió la
última caja física (una N°9) a la ficha N°8 para poder fiadoarla → la caja
N9 que queda en el depósito es la de Zalazar, etiquetada pendiente de
retiro. Pollos cierran 0=0 libres.

**Venta sin ticket confirmada por Yasmin**: el sobrante de $106.000 fue
1 pata muslo X3KG + 1 caja milanesa + 1 caja pata muslo 15kg cobrados en
efectivo sin ticket (la cuenta exacta a precio de lista da $110.000; el
X3KG salió a ~$9.000, precio editado). Explica: milanesa −1, una pata
muslo, y el sobrante de caja. Pendiente: cargar la venta retroactivamente
(fecha a confirmar — si el efectivo sigue en caja conviene fecha de hoy).

**Corrección CC #414 (det 548)**: milanesa CLASICA X5KG → NOELMA X6KG;
stock 90275 0→1, 90216 15→14. Total sin cambio.

**Sigue abierto**: 2 cajas pata muslo 15kg sin ticket (sospechosa la
entrega mayorista #7990 ×30 del 19/12 — verificar conteo real con el
comprador/chofer). Venta de $106.000 pendiente de carga retroactiva
(fecha a definir según dónde esté el efectivo).
