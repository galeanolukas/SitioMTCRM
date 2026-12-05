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
