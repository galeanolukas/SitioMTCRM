(function () {
  const $input = $('#barcodeInput');
  const $tbody = $('#posItems tbody');
  const $suggest = $('#suggestions');
  const $tItems = $('#tItems'), $tSubtotal = $('#tSubtotal'), $tIva = $('#tIva'), $tTotal = $('#tTotal'), $tSavings = $('#tSavings');
  const $summaryCard = $('#posSummaryCard');

  const getIvaRate = (forInvoice = false) => {
    // Usar siempre 21% por defecto (se sobrescribe con iva_rate del producto si está disponible)
    return 0.21;
  };
  let items = [];
  let selectedIndex = -1;
  let lastSaleId = null; // ID de la última venta registrada (para ticket)
  let lastSaleIsBudget = false; // True si la última venta fue un presupuesto
  let pendingWeightProduct = null; // Producto pendiente de ingresar peso
  let originalPrices = {}; // Precios originales para restaurar al cambiar cliente
  let originalFinals = {}; // PVP final original (con IVA) por item con lista/descuento
  let currentPriceList = null; // Lista de precios activa del cliente seleccionado
  let roundingAdj = 0;       // Ajuste de redondeo del total (- descuento / + recargo)
  let roundingBase = null;   // Total base al que se aplicó el ajuste
  let lastBaseTotal = 0;     // Último total calculado sin ajuste

  function csrftoken() {
    const name = 'csrftoken';
    const cookies = document.cookie ? document.cookie.split('; ') : [];
    for (const c of cookies) { const [k, v] = c.split('='); if (k === name) return decodeURIComponent(v); }
    return '';
  }

  function fmt(n) { 
  const num = parseFloat(n || 0);
  return '$' + num.toLocaleString('en-US', {minimumFractionDigits: 2, maximumFractionDigits: 2});
}
  
  // Función para formatear números para inputs (punto decimal)
  function fmtNumber(n) { return (parseFloat(n || 0)).toFixed(2); }

  // Función para parsear formato US (punto decimal, coma miles)
  function parseFormattedAmount(text) {
    const cleanText = text.replace('$', '').replace(/,/g, '');
    return parseFloat(cleanText) || 0;
  }

  function showToast(type, message) {
    const toastEl = document.getElementById('posToast');
    if (!toastEl) {
      alert(message);
      return;
    }
    const toastBody = document.getElementById('posToastBody');
    const toastTitle = document.getElementById('posToastTitle');
    const header = toastEl.querySelector('.toast-header');

    let title = 'Información';
    let headerClass = 'toast-header bg-primary text-white';
    if (type === 'error') {
      title = 'Error';
      headerClass = 'toast-header bg-danger text-white';
    } else if (type === 'success') {
      title = 'Éxito';
      headerClass = 'toast-header bg-success text-white';
    } else if (type === 'warning') {
      title = 'Atención';
      headerClass = 'toast-header bg-warning text-dark';
    }

    toastBody.textContent = message;
    toastTitle.textContent = title;
    header.className = headerClass;

    const toast = new bootstrap.Toast(toastEl);
    toast.show();
  }

  function flashSummary() {
    if (!$summaryCard.length) return;
    $summaryCard.addClass('pos-summary-highlight border border-success');
    setTimeout(() => {
      $summaryCard.removeClass('pos-summary-highlight border border-success');
    }, 700);
  }

  function recalc() {
    let subtotal = 0;  // PVP con IVA (precio original sin descuento)
    let total = 0;     // Total a pagar (con descuento aplicado)
    
    // Calcular totales
    items.forEach(it => {
      const price = parseFloat(it.price) || 0;  // PVP sin IVA (con descuento si aplica)
      const cant = parseFloat(it.cant) || 0;
      
      // Calcular IVA: PVP sin IVA * tasa IVA
      let rate = (typeof it.iva_rate !== 'undefined' && !isNaN(parseFloat(it.iva_rate))) ? parseFloat(it.iva_rate) : getIvaRate();
      if (rate > 1) {
        rate = rate / 100;
      }
      
      // Calcular PVP con IVA para el total (con descuento): usar el
      // pvp_final persistido — recomputar neto x (1+IVA) genera centavos
      // de drift (ej: pvp 7066.12 x 1.21 = 8550.01 en vez de 8550.00)
      const price_with_iva = (it.pvp_final && !isNaN(parseFloat(it.pvp_final)))
        ? parseFloat(it.pvp_final)
        : price * (1 + rate);
      it.subtotal = price_with_iva * cant;
      total += it.subtotal;

      // Calcular subtotal usando precio original (sin descuento de lista)
      const origNet = originalPrices[it.id] !== undefined ? originalPrices[it.id] : price;
      const origFinalStored = parseFloat(originalFinals[it.id]);
      const origPriceWithIva = (!isNaN(origFinalStored) && origFinalStored > 0)
        ? origFinalStored
        : (originalPrices[it.id] !== undefined ? origNet * (1 + rate) : price_with_iva);
      subtotal += origPriceWithIva * cant;
    });
    
    const savings = subtotal - total;

    // Si el carrito cambió desde que se aplicó el redondeo, resetearlo
    if (roundingAdj !== 0 && roundingBase !== null && Math.abs(total - roundingBase) > 0.005) {
      roundingAdj = 0;
      roundingBase = null;
      showToast('info', 'El ajuste de redondeo se quitó porque cambió el carrito.');
    }
    lastBaseTotal = total;
    const totalFinal = total + roundingAdj;

    // Actualizar totales
    $tItems.text(items.length);
    $tSubtotal.text(fmt(subtotal));
    $tTotal.text(fmt(totalFinal));

    // Fila de redondeo
    if (Math.abs(roundingAdj) > 0.005) {
      $('#roundingRow').show();
      $('#tRounding').text((roundingAdj < 0 ? '-' : '+') + fmt(Math.abs(roundingAdj)));
    } else {
      $('#roundingRow').hide();
      $('#tRounding').text('$0.00');
    }
    
    // Mostrar/ocultar ahorro por lista
    if (currentPriceList && savings > 0.01) {
      $('#priceListSavingsRow').show();
      $('#priceListName').text('(' + currentPriceList.list_name + ')');
      $tSavings.text('-' + fmt(savings));
    } else {
      $('#priceListSavingsRow').hide();
      $('#priceListName').text('');
      $tSavings.text('$0.00');
    }
    
    // Renderizar items
    render();
  }

  function clearItems() {
    items = [];
    selectedIndex = -1;
    // Resetear también la lista de precios aplicada para que el
    // descuento no persista en el resumen ni en la próxima venta
    originalPrices = {};
    originalFinals = {};
    currentPriceList = null;
    roundingAdj = 0;
    roundingBase = null;
    $('#selectedPriceListId').val('');
    $('#selectedPriceListName').text('-');
    recalc();
    $input.val('').focus();
  }

  function render() {
    $tbody.empty();
    items.forEach((it, idx) => {
      // Formatear la cantidad según la unidad
      let displayCant = it.cant;
      let cantStep = "1";
      let cantMin = "1";
      
      if (it.unit === 'kg') {
        displayCant = parseFloat(it.cant).toFixed(3);
        cantStep = "0.001";
        cantMin = "0.001";
      } else {
        displayCant = Math.round(it.cant);
      }
      
      // Calcular PVP con IVA para mostrar en la columna
      let rate = (typeof it.iva_rate !== 'undefined' && !isNaN(parseFloat(it.iva_rate))) ? parseFloat(it.iva_rate) : getIvaRate();
      if (rate > 1) {
        rate = rate / 100;
      }
      const pvp_with_iva = it.pvp_final && !isNaN(parseFloat(it.pvp_final)) ? parseFloat(it.pvp_final) : it.price * (1 + rate);
      
      const tr = $(`
        <tr data-idx="${idx}" class="${idx===selectedIndex ? 'table-primary' : ''}">
          <td>${it.name}${it.unit === 'kg' ? ' <small class="text-muted">(kg)</small>' : ''}${it.list_applied ? ` <small class="badge bg-success">${it.list_applied}</small>` : ''}</td>
          <td class="text-center">
            <div class="input-group input-group-sm">
              <button class="btn btn-outline-secondary btnMinus">-</button>
              <input type="number" class="form-control text-center inpCant" value="${displayCant}" min="${cantMin}" step="${cantStep}" style="max-width: 72px">
              <button class="btn btn-outline-secondary btnPlus">+</button>
            </div>
          </td>
          <td class="text-end">
            <input type="number" class="form-control form-control-sm text-end inpPrice" value="${pvp_with_iva}" min="0" step="0.01" style="max-width: 90px; margin: 0 auto;">
          </td>
          <td class="text-end">${fmt(it.subtotal)}</td>
          <td class="text-center">
            <button class="btn btn-outline-secondary btn-sm btnListItem" title="Aplicar lista de descuento a este artículo"><i class="fas fa-tags"></i></button>
            <button class="btn btn-danger btn-sm btnDel"><i class="fas fa-trash"></i></button>
          </td>
        </tr>
      `);
      $tbody.append(tr);
    });
  }

  function findById(id) { return items.find(x => x.id === id); }

  function showWeightModal(product) {
    pendingWeightProduct = product;
    $('#weightProductName').text(product.name);
    $('#weightInput').val('').focus();
    const modal = new bootstrap.Modal(document.getElementById('weightModal'));
    modal.show();
  }

  function addOrInc(prod, quantity = null) {
    // Validar que el producto tenga un ID válido
    if (!prod || !prod.id) {
      console.error("Invalid product data:", prod);
      showToast('error', 'Producto inválido');
      return;
    }
    
    // Validación simple de stock
    const currentStock = parseFloat(prod.stock) || 0;
    if (currentStock <= 0) {
      showToast('error', `SIN STOCK - No hay unidades disponibles de ${prod.name}`);
      return;
    }
    
    if (currentStock <= 5) {
      showToast('warning', `STOCK BAJO - Solo ${currentStock} unidades disponibles de ${prod.name}`);
    }
    
    let it = findById(prod.id);
    
    // Determinar la cantidad a agregar
    let addQuantity = 1;
    if (quantity !== null) {
      addQuantity = parseFloat(quantity) || 1;
    }
    
    if (it) {
      // Si el producto es por kg, sumar el peso
      if (prod.unit === 'kg') {
        it.cant = (parseFloat(it.cant) || 0) + addQuantity;
      } else {
        it.cant = (parseFloat(it.cant) || 0) + 1;
      }
    } else {
      // Calcular precio según unidad
      let finalPrice = parseFloat(prod.pvp || prod.price || 0);
      let displayQuantity = 1;
      
      if (prod.unit === 'kg') {
        // Si es por kg y se especifica cantidad, usar esa cantidad
        displayQuantity = addQuantity;
        // El precio ya es por kg, solo se multiplicará por la cantidad en recalc()
      }
      
      // price = pvp neto; pvp_final se usará solo al facturar
      it = {
        id: prod.id,
        name: prod.name || 'Producto sin nombre',
        price: finalPrice,
        pvp_final: parseFloat(prod.pvp_final || 0),
        iva_rate: (typeof prod.iva_rate !== 'undefined' && !isNaN(parseFloat(prod.iva_rate))) ? parseFloat(prod.iva_rate) : getIvaRate(),
        cant: displayQuantity,
        subtotal: 0,
        unit: prod.unit || 'unit',
        prod_data: prod // Guardar datos completos del producto para validación de stock
      };
      // Si hay lista de precios activa, obtener precio ajustado
      if (currentPriceList && currentPriceList.has_price_list) {
        // Hacer request para obtener el precio de este producto específico
        $.ajax({
          url: window.location.pathname,
          type: 'POST',
          data: {
            action: 'get_client_prices',
            client_id: $('#selectedClientId').val(),
            product_ids: String(prod.id),
            csrfmiddlewaretoken: csrftoken()
          },
          dataType: 'json',
          async: false, // Sincrónico para aplicar el precio antes de agregar al carrito
          success: function(resp) {
            if (resp.has_price_list && resp.prices && resp.prices[String(prod.id)] !== undefined) {
              const adjusted = resp.prices[String(prod.id)];
              originalPrices[prod.id] = finalPrice;
              originalFinals[prod.id] = it.pvp_final;
              const ratio = adjusted / finalPrice;
              finalPrice = adjusted;
              it.price = adjusted;
              it.pvp_final = it.pvp_final * ratio;
            }
          }
        });
      }
      items.push(it);
    }
    
    selectedIndex = items.indexOf(it);
    recalc();
    flashSummary();
  }

  function ajaxAction(action, data) {
    return $.ajax({
      url: window.location.pathname,
      method: 'POST',
      data: { action, ...data },
      headers: { 'X-CSRFToken': csrftoken() },
      dataType: 'json'
    });
  }

  // Sumar stock rápido a un producto (ej: +1 para poder venderlo)
  function quickAddStock(productId, qty) {
    const req = ajaxAction('quick_add_stock', { product_id: productId, qty: qty });
    req.done(r => {
      if (r && r.error) {
        showToast('error', r.error);
      } else {
        showToast('success', `Stock actualizado: ${r.name} → ${r.stock}`);
      }
    });
    req.fail(() => showToast('error', 'No se pudo actualizar el stock'));
    return req;
  }

  // Debounce helper
  function debounce(fn, wait) {
    let t; return function(...args){ clearTimeout(t); t=setTimeout(()=>fn.apply(this,args), wait); };
  }

  // Sugerencias por palabras clave
  const doSuggest = debounce(function () {
    const term = ($input.val() || '').trim();
    if (term.length < 2) { $suggest.hide().empty(); return; }
    
    ajaxAction('search_products', { term })
      .done(list => {
        $suggest.empty();
        if (!Array.isArray(list) || !list.length) { $suggest.hide(); return; }

        // Si hay un único producto cuyo código coincide exactamente con el término, agregarlo directo
        if (list.length === 1) {
          const p = list[0];
          const effectiveCode = (p.code || p.sys_code || '').toLowerCase();
          if (effectiveCode && effectiveCode === term.toLowerCase()) {
            if (p.unit === 'kg') {
              showWeightModal(p);
            } else {
              addOrInc(p);
            }
            $input.val('').focus();
            $suggest.hide().empty();
            return;
          }
        }

        list.forEach(p => {
          const stock = parseFloat(p.stock) || 0;
          const badge = stock <= 0
            ? "<span class='badge bg-danger ms-1'>SIN STOCK</span>"
            : `<span class='badge bg-secondary ms-1'>stock ${stock}</span>`;
          const item = $(`<div class="list-group-item list-group-item-action" role="button" style="cursor:pointer;">${p.name} <span class='text-muted small'>${p.code || p.sys_code || ''}</span> ${badge} <span class='float-end'>$${parseFloat(p.pvp).toFixed(2)}</span></div>`);
          item.on('click', function(e) {
            e.preventDefault();
            if (p.unit === 'kg') {
              showWeightModal(p);
            } else {
              addOrInc(p);
            }
            $suggest.hide().empty();
            $input.val('').focus();
          });
          if (stock <= 0) {
            const btnStock = $(`<span class='btn btn-sm btn-success ms-2' title='Sumar 1 de stock y agregar a la venta'>+1</span>`);
            btnStock.on('click', function(e) {
              e.preventDefault();
              e.stopPropagation();
              if (!confirm(`"${p.name}" no tiene stock. ¿Sumar 1 unidad al stock para venderla?`)) return;
              quickAddStock(p.id, 1).done(r => {
                if (r.error) return;
                p.stock = r.stock;
                if (p.unit === 'kg') {
                  showWeightModal(p);
                } else {
                  addOrInc(p);
                }
              });
              $suggest.hide().empty();
              $input.val('').focus();
            });
            item.append(btnStock);
          }
          $suggest.append(item);
        });
        $suggest.show();
      })
      .fail(() => { $suggest.hide().empty(); });
  }, 200);

  $input.on('input', function (e) {
    if (e.originalEvent && e.originalEvent.inputType === 'insertLineBreak') return; // handled by keydown
    doSuggest();
  });

  // Leer producto por código / nombre al presionar Enter
  $input.on('keydown', function (e) {
    if (e.key === 'Enter') {
      const code = ($input.val() || '').trim();
      if (!code) return;
      $suggest.hide().empty();
      ajaxAction('product_by_code', { code })
        .done(resp => {
          const add = () => {
            if (resp.unit === 'kg') {
              showWeightModal(resp);
            } else {
              addOrInc(resp);
            }
          };
          if ((parseFloat(resp.stock) || 0) <= 0) {
            if (confirm(`"${resp.name}" no tiene stock. ¿Sumar 1 unidad al stock para venderla?`)) {
              quickAddStock(resp.id, 1).done(r => {
                if (r.error) return;
                resp.stock = r.stock;
                add();
              });
            }
          } else {
            add();
          }
          $input.val('').focus();
        })
        .fail((jqXHR, textStatus, errorThrown) => {
          // Si no encontró exacto por código/nombre, intenta sugerencias inmediatamente
          doSuggest();
          $input.select();
        });
    }
  });

  // Ocultar sugerencias al hacer click fuera
  $(document).on('click', function (e) {
    if (!$(e.target).closest('#suggestions, #barcodeInput').length) {
      $suggest.hide();
    }
  });

  // Botones +/- y delete
  $tbody.on('click', '.btnPlus', function () {
    const idx = $(this).closest('tr').data('idx');
    const current = parseFloat(items[idx].cant || 0);
    
    // Determinar el incremento según la unidad
    let increment = 1;
    if (items[idx].unit === 'kg') {
      increment = 0.1; // Incrementar por 100g para productos por kg
    }
    
    const newCant = current + increment;
    
    // Validación simple de stock
    const productStock = parseFloat(items[idx].prod_data?.stock || 0);
    if (newCant > productStock && productStock > 0) {
      const unit = items[idx].unit === 'kg' ? 'kg' : 'unidades';
      showToast('error', `Stock insuficiente. Disponible: ${productStock} ${unit}`);
      return;
    }
    
    items[idx].cant = newCant;
    selectedIndex = idx; recalc();
  });
  $tbody.on('click', '.btnMinus', function () {
    const idx = $(this).closest('tr').data('idx');
    const current = parseFloat(items[idx].cant || 0);
    
    // Determinar el decremento según la unidad
    let decrement = 1;
    let minVal = 1;
    if (items[idx].unit === 'kg') {
      decrement = 0.1; // Decrementar por 100g para productos por kg
      minVal = 0.001; // Mínimo 1 gramo
    }
    
    items[idx].cant = Math.max(minVal, (current || 0) - decrement);
    selectedIndex = idx; recalc();
  });
  $tbody.on('change', '.inpCant', function () {
    const idx = $(this).closest('tr').data('idx');
    const v = parseFloat($(this).val() || 0);
    
    // Determinar el mínimo según la unidad
    let minVal = 1;
    if (items[idx].unit === 'kg') {
      minVal = 0.001; // Mínimo 1 gramo para productos por kg
    }
    
    const newCant = Math.max(minVal, v || 0);
    
    // Validación simple de stock
    const productStock = parseFloat(items[idx].prod_data?.stock || 0);
    if (newCant > productStock && productStock > 0) {
      const unit = items[idx].unit === 'kg' ? 'kg' : 'unidades';
      showToast('error', `Stock insuficiente. Disponible: ${productStock} ${unit}`);
      $(this).val(items[idx].cant); // Restaurar valor anterior
      return;
    }
    
    items[idx].cant = newCant;
    selectedIndex = idx; recalc();
  });
  $tbody.on('change', '.inpPrice', function () {
    const idx = $(this).closest('tr').data('idx');
    const v = parseFloat($(this).val() || 0);
    // El input muestra PVP con IVA, calcular PVP sin IVA
    let rate = (typeof items[idx].iva_rate !== 'undefined' && !isNaN(parseFloat(items[idx].iva_rate))) ? parseFloat(items[idx].iva_rate) : getIvaRate();
    if (rate > 1) {
      rate = rate / 100;
    }
    // PVP sin IVA = PVP con IVA / (1 + tasa)
    items[idx].price = Math.max(0, v / (1 + rate));
    // Actualizar pvp_final también
    items[idx].pvp_final = v;
    selectedIndex = idx; recalc();
  });
  $tbody.on('click', '.btnDel', function () {
    const idx = $(this).closest('tr').data('idx'); items.splice(idx, 1); selectedIndex = -1; recalc();
  });
  $tbody.on('click', '.btnListItem', function () {
    const idx = $(this).closest('tr').data('idx');
    selectedIndex = idx;
    window.openPriceListModalForItem(idx);
  });
  $tbody.on('click', 'tr', function (e) {
    // Clic en input/botón de la fila: no re-renderizar (destruiría el foco)
    if ($(e.target).is('input, button, a, select, i')) return;
    const idx = $(this).data('idx');
    if (idx === selectedIndex) return;
    selectedIndex = idx; render();
  });

  // Atajos de teclado
  $(document).on('keydown', function (e) {
    if (e.key === 'Delete' && selectedIndex >= 0 && !$(e.target).is('input, textarea, select')) {
      items.splice(selectedIndex, 1); selectedIndex = -1; recalc();
    }
    if (e.key === 'F2') {
      if (window.posMode === 'budget') {
        $('#btnCreateBudget').trigger('click');
      } else {
        $('#btnCheckout').trigger('click');
      }
      e.preventDefault();
    }
    if (e.key === 'F4') {
      setPosMode(window.posMode === 'budget' ? 'sale' : 'budget');
      e.preventDefault();
    }
  });

  // Toggle modo Venta / Presupuesto
  window.posMode = 'sale';
  window.setPosMode = function(mode) {
    window.posMode = mode;
    var btnSale = document.getElementById('btnModeSale');
    var btnBudget = document.getElementById('btnModeBudget');
    var btnCheckout = document.getElementById('btnCheckout');
    var btnEmployeeAccount = document.getElementById('btnEmployeeAccount');
    var btnCreateBudget = document.getElementById('btnCreateBudget');
    var notesContainer = document.getElementById('budgetNotesContainer');
    if (mode === 'budget') {
      if (btnSale) btnSale.classList.remove('active');
      if (btnBudget) btnBudget.classList.add('active');
      if (btnCheckout) btnCheckout.classList.add('d-none');
      if (btnEmployeeAccount) btnEmployeeAccount.classList.add('d-none');
      if (btnCreateBudget) btnCreateBudget.classList.remove('d-none');
      if (notesContainer) notesContainer.classList.remove('d-none');
    } else {
      if (btnSale) btnSale.classList.add('active');
      if (btnBudget) btnBudget.classList.remove('active');
      if (btnCheckout) btnCheckout.classList.remove('d-none');
      if (btnEmployeeAccount) btnEmployeeAccount.classList.remove('d-none');
      if (btnCreateBudget) btnCreateBudget.classList.add('d-none');
      if (notesContainer) notesContainer.classList.add('d-none');
    }
  };

  // Limpiar
  $('#btnClear').on('click', function () {
    clearItems();
  });

  // Producto genérico: abrir modal
  // Cargar categorías para el modal de producto genérico
  function loadCategories(selectId, callback) {
    ajaxAction('list_categories', { action: 'list_categories' })
      .done(function(categories) {
        const $select = $(`#${selectId}`);
        $select.empty();
        
        // Agregar categoría predeterminada "Varios"
        $select.append('<option value="">Seleccione una categoría</option>');
        $select.append('<option value="Varios" selected>Varios</option>');
        
        // Agregar categorías existentes
        if (categories && categories.length > 0) {
          categories.forEach(function(cat) {
            if (cat.name !== 'Varios') {
              $select.append(`<option value="${cat.name}">${cat.name}</option>`);
            }
          });
        }
        
        if (typeof callback === 'function') {
          callback();
        }
      })
      .fail(function() {
        showToast('error', 'No se pudieron cargar las categorías');
        $(`#${selectId}`).html('<option value="">Error al cargar categorías</option>');
      });
  }

  // Mostrar/ocultar el formulario de nueva categoría
  $(document).on('click', '#btnNewCategory', function() {
    $('#newCategoryGroup').show();
    $('#newCategoryName').focus();
  });

  // Guardar nueva categoría
  $(document).on('click', '#btnSaveCategory', function() {
    const categoryName = $('#newCategoryName').val().trim();
    if (!categoryName) {
      showToast('warning', 'Ingrese un nombre para la categoría');
      return;
    }
    
    ajaxAction('create_category', {
      action: 'create_category',
      name: categoryName
    })
    .done(function() {
      showToast('success', 'Categoría creada correctamente');
      loadCategories('genericProdCategory', function() {
        $('#genericProdCategory').val(categoryName);
        $('#newCategoryGroup').hide();
        $('#newCategoryName').val('');
      });
    })
    .fail(function(jqXHR) {
      const errorMsg = jqXHR.responseJSON && jqXHR.responseJSON.error 
        ? jqXHR.responseJSON.error 
        : 'Error al crear la categoría';
      showToast('error', errorMsg);
    });
  });

  // Inicializar el modal de producto genérico
  $('#btnGenericProduct').on('click', function () {
    const modalEl = document.getElementById('genericProductModal');
    if (!modalEl) return;
    
    // Resetear formulario
    $('#genericProdName').val('PRODUCTO GENERICO');
    $('#genericProdPrice').val('');
    $('#genericProdIva').val('0');
    $('#genericProdCode').val('');
    $('#newCategoryGroup').hide();
    $('#newCategoryName').val('');
    
    // Cargar categorías
    loadCategories('genericProdCategory');
    
    // Mostrar modal
    const modal = new bootstrap.Modal(modalEl);
    modal.show();
  });

  // Guardar producto genérico desde modal
  $(document).on('click', '#btnGenericProductSave', function () {
    const name = ($('#genericProdName').val() || 'PRODUCTO GENERICO').trim();
    const price = $('#genericProdPrice').val();
    const iva_rate = $('#genericProdIva').val();
    const code = $('#genericProdCode').val();

    const category = $('#genericProdCategory').val() || 'Varios';
    
    ajaxAction('quick_create_product', {
      action: 'quick_create_product',
      name,
      price,
      iva_rate,
      code,
      category
    })
      .done(function (prod) {
        if (prod && prod.id) {
          addOrInc(prod);
          const modalEl = document.getElementById('genericProductModal');
          if (modalEl) {
            const modal = bootstrap.Modal.getInstance(modalEl) || new bootstrap.Modal(modalEl);
            modal.hide();
          }
          showToast('success', 'Producto genérico agregado.');
          $input.focus();
        } else {
          showToast('error', 'No se pudo crear el producto genérico.');
        }
      })
      .fail(function (jq) {
        const msg = jq.responseJSON && jq.responseJSON.error ? jq.responseJSON.error : jq.statusText;
        showToast('error', 'Error al crear producto genérico: ' + msg);
      });
  });

  // Importar compra rápida (QuickOrder) por preference_id o ID
  $('#btnImportQuickOrder').on('click', function () {
    const raw = ($('#quickOrderInput').val() || '').trim();
    if (!raw) {
      showToast('warning', 'Ingrese un preference_id o ID de orden rápida.');
      return;
    }

    const data = { action: 'import_quickorder' };
    if (/^\d+$/.test(raw)) {
      data.quickorder_id = raw;
    } else {
      data.preference_id = raw;
    }

    ajaxAction('import_quickorder', data)
      .done(resp => {
        if (resp && resp.id) {
          showToast('success', 'Compra rápida importada como venta #' + resp.id + '.');
          $('#quickOrderInput').val('');
        } else if (resp && resp.error) {
          showToast('error', resp.error);
        } else {
          showToast('error', 'No se pudo importar la compra rápida.');
        }
      })
      .fail(jq => {
        const msg = jq.responseJSON && jq.responseJSON.error ? jq.responseJSON.error : jq.statusText;
        showToast('error', 'Error al importar compra rápida: ' + msg);
      });
  });

  function buildPayload(forInvoice = false) {
    let subtotal_neto = 0;  // PVP sin IVA (Base imponible)
    let iva_total = 0;       // IVA total
    let subtotal_con_iva = 0;  // PVP con IVA (Total a cobrar)
    let subtotal_original = 0;  // Subtotal original sin descuento (con IVA)
    
    // Agrupar IVA por alícuota para Libro IVA Digital
    let vat_breakdown = {};  // { '21': { base: 0, amount: 0 }, '10.5': { base: 0, amount: 0 }, ... }
    
    items.forEach(it => {
      const net = parseFloat(it.price) || 0;           // PVP sin IVA (con descuento si aplica)
      const cant = parseFloat(it.cant) || 0;
      const sub_neto = net * cant;
      subtotal_neto += sub_neto;
      
      // Calcular IVA: PVP sin IVA * tasa IVA
      const rate = (typeof it.iva_rate !== 'undefined' && !isNaN(parseFloat(it.iva_rate))) ? parseFloat(it.iva_rate) : getIvaRate(forInvoice);
      // Convert to decimal if it's in percentage format (> 1)
      const rate_decimal = rate > 1 ? rate / 100 : rate;
      const iva_item = net * rate_decimal * cant;
      iva_total += iva_item;
      
      // Agrupar por alícuota para Libro IVA
      const rate_percent = (rate_decimal * 100).toFixed(1); // 21.0, 10.5, 27.0, etc.
      if (!vat_breakdown[rate_percent]) {
        vat_breakdown[rate_percent] = { base: 0, amount: 0 };
      }
      vat_breakdown[rate_percent].base += sub_neto;
      vat_breakdown[rate_percent].amount += iva_item;
      
      // Calcular subtotal con IVA (con descuento)
      const pvp_with_iva = it.pvp_final && !isNaN(parseFloat(it.pvp_final)) ? parseFloat(it.pvp_final) : net * (1 + rate_decimal);
      subtotal_con_iva += pvp_with_iva * cant;
      
      // Calcular subtotal original (sin descuento, con IVA)
      const origPrice = originalPrices[it.id] || net;
      const origPriceWithIva = origPrice * (1 + rate_decimal);
      subtotal_original += origPriceWithIva * cant;
    });
    
    const discount_amount = subtotal_original - subtotal_con_iva;
    
    const items_net = items.map(it => {
      const net = parseFloat(it.price) || 0;
      const cant = parseFloat(it.cant) || 0;
      return {
        id: it.id,
        cant,
        price: net,
        subtotal: net * cant,
      };
    });
    const items_final = items.map(it => {
      const net = parseFloat(it.price) || 0;
      const rate = parseFloat(it.iva_rate) || 0;
      const final = it.pvp_final && !isNaN(parseFloat(it.pvp_final))
        ? parseFloat(it.pvp_final)
        : net * (1 + rate);
      const cant = parseFloat(it.cant) || 0;
      // Precio original (sin descuento de lista) con IVA, igual al de subtotal_original
      const rate_decimal = rate > 1 ? rate / 100 : rate;
      const origNet = originalPrices[it.id] !== undefined ? originalPrices[it.id] : net;
      const price_original = origNet * (1 + rate_decimal);
      return {
        id: it.id,
        name: it.name || 'Producto',
        cant,
        price: final,
        price_original,
        subtotal: final * cant,
      };
    });
    const clientId = $('#selectedClientId').val() || null;
    const clientName = $('#selectedClientName').text() || 'Anónimo';
    const priceListId = $('#selectedPriceListId').val() || null;
    const priceListName = $('#selectedPriceListName').text() || null;
    
    const items_with_names = items.map(it => {
      const net = parseFloat(it.price) || 0;
      const cant = parseFloat(it.cant) || 0;
      return {
        id: it.id,
        name: it.name || 'Producto',
        cant,
        price: net,
        pvp: net,
        subtotal: net * cant,
      };
    });
    return {
      subtotal_neto,
      iva_total,
      subtotal_con_iva,
      subtotal_original,
      discount_amount,
      vat_breakdown,  // Desglose de IVA por alícuota para Libro IVA Digital
      items_net: items_with_names,
      items_final,
      client_id: clientId,
      client_name: clientName,
      price_list_id: priceListId,
      price_list_name: priceListName,
    };
  }

  // Función para cargar clientes
  let clientSearchTimer = null;
  function loadClients(searchTerm = '') {
    clearTimeout(clientSearchTimer);
    clientSearchTimer = setTimeout(function() {
      $.ajax({
        url: window.location.pathname,
        type: 'POST',
        data: {
          action: 'search_clients',
          term: searchTerm,
          csrfmiddlewaretoken: csrftoken()
        },
        dataType: 'json',
        success: function(data) {
          const tbody = $('#clientListBody');
          tbody.empty();
          
          if (data.length === 0) {
            tbody.append('<tr><td colspan="4" class="text-center text-muted">No se encontraron clientes</td></tr>');
            return;
          }
          
          data.forEach(function(client) {
            const fullName = (client.names || '') + ' ' + (client.surnames || '');
            const dni = client.dni || '-';
            const address = client.address || '-';
            
            const row = `
              <tr>
                <td>${fullName}</td>
                <td>${dni}</td>
                <td>${address}</td>
                <td>
                  <button class="btn btn-sm btn-primary btn-select-client" data-client-id="${client.id}" data-client-name="${fullName}">
                    <i class="fas fa-check"></i>
                  </button>
                </td>
              </tr>
            `;
            tbody.append(row);
          });
        },
        error: function(xhr) {
          console.error('Error loading clients:', xhr.responseText);
          showToast('error', 'Error al cargar clientes');
        }
      });
    }, 300);
  }

  // Función global para abrir modal de cliente (accesible desde onclick)
  window.openClientModal = function() {
    const modalEl = document.getElementById('clientSelectModal');
    if (!modalEl) {
      console.error('[POS] Modal clientSelectModal no encontrado');
      return;
    }
    const modal = bootstrap.Modal.getInstance(modalEl) || new bootstrap.Modal(modalEl);
    modal.show();
    loadClients();
  };

  // Evento para abrir modal de selección de cliente (respaldo jQuery)
  $('#btnSelectClient').on('click', function(e) {
    e.preventDefault();
    e.stopPropagation();
    window.openClientModal();
  });

  // Evento para buscar clientes
  $('#clientSearchInput').on('input', function() {
    const searchTerm = $(this).val();
    loadClients(searchTerm);
  });

  // Evento para consultar padrón AFIP
  $('#btnConsultAfip').on('click', function() {
    const cuit = $('#afipCuitInput').val().trim();
    if (!cuit) {
      showToast('error', 'Ingrese un CUIT');
      return;
    }

    // Validar formato de CUIT (11 dígitos)
    const cuitClean = cuit.replace(/[^0-9]/g, '');
    if (cuitClean.length !== 11) {
      showToast('error', 'El CUIT debe tener 11 dígitos');
      return;
    }

    showToast('info', 'Consultando padrón AFIP...');

    $.ajax({
      url: window.location.pathname,
      type: 'POST',
      data: {
        action: 'consult_afip_padron',
        cuit: cuitClean,
        csrfmiddlewaretoken: csrftoken()
      },
      success: function(response) {
        if (response.success) {
          // Crear cliente automáticamente desde datos AFIP
          createClientFromAfip(response);
        } else if (response.error) {
          showToast('error', 'Error AFIP: ' + response.error);
        }
      },
      error: function() {
        showToast('error', 'Error al consultar padrón AFIP');
      }
    });
  });

  // Función para crear cliente desde datos AFIP
  function createClientFromAfip(afipData) {
    showToast('info', 'Creando cliente desde datos AFIP...');

    $.ajax({
      url: window.location.pathname,
      type: 'POST',
      data: {
        action: 'create_client_from_afip',
        afip_data: JSON.stringify(afipData),
        csrfmiddlewaretoken: csrftoken()
      },
      success: function(response) {
        if (response.success) {
          showToast('success', 'Cliente creado: ' + afipData.name);
          // Seleccionar el cliente creado
          $('#selectedClientId').val(response.client_id);
          $('#selectedClientName').text(afipData.name);
          // Actualizar tipo de comprobante según condición IVA
          updateInvoiceTypeByClientCondition(afipData.condicion_iva);
          // Cerrar modal
          const modalEl = document.getElementById('clientSelectModal');
          const modal = bootstrap.Modal.getInstance(modalEl);
          if (modal) modal.hide();
          // Limpiar input
          $('#afipCuitInput').val('');
        } else if (response.error) {
          showToast('error', 'Error al crear cliente: ' + response.error);
        }
      },
      error: function() {
        showToast('error', 'Error al crear cliente');
      }
    });
  }

  // Evento para seleccionar cliente
  $(document).on('click', '.btn-select-client', function() {
    const clientId = $(this).data('client-id');
    const clientName = $(this).data('client-name');

    $('#selectedClientId').val(clientId);
    $('#selectedClientName').text(clientName);

    const modalEl = document.getElementById('clientSelectModal');
    const modal = bootstrap.Modal.getInstance(modalEl);
    if (modal) modal.hide();
    showToast('success', 'Cliente seleccionado: ' + clientName);

    // Obtener datos del cliente para determinar tipo de comprobante
    $.ajax({
      url: window.location.pathname,
      type: 'POST',
      data: {
        action: 'get_client_data',
        client_id: clientId,
        csrfmiddlewaretoken: csrftoken()
      },
      success: function(response) {
        if (response && response.condicion_iva) {
          updateInvoiceTypeByClientCondition(response.condicion_iva);
        }
      },
      error: function() {
        console.error('Error al obtener datos del cliente');
      }
    });

    // Aplicar lista de precios si el cliente tiene una
    applyClientPriceList(clientId);
  });

  // Función para actualizar tipo de comprobante según condición IVA del cliente
  function updateInvoiceTypeByClientCondition(condicionIva) {
    const $invoiceType = $('#invoiceType');
    if (!$invoiceType.length) return;

    // Lógica según normativa AFIP:
    // - Responsable Inscripto (RI) → Factura A
    // - Monotributista (M) → Factura B
    // - Consumidor Final (CF) → Factura B
    // - Exento (EX) → Factura B
    // - No Categorizado (NC) → Factura B

    let newInvoiceType = 'B'; // Default: Factura B

    if (condicionIva === 'RI') {
      newInvoiceType = 'A';
      showToast('info', 'Cliente Responsable Inscripto - Cambiando a Factura A');
    } else {
      showToast('info', 'Cliente ' + (condicionIva === 'CF' ? 'Consumidor Final' : condicionIva) + ' - Factura B');
    }

    $invoiceType.val(newInvoiceType);
  }

  // Función para restaurar tipo de comprobante por defecto
  function restoreDefaultInvoiceType() {
    const $invoiceType = $('#invoiceType');
    if (!$invoiceType.length) return;

    // Obtener tipo por defecto del atributo data-default-invoice-type si existe
    const defaultType = $invoiceType.data('default-invoice-type') || 'B';
    $invoiceType.val(defaultType);
    showToast('info', 'Restaurando tipo de comprobante por defecto: Factura ' + defaultType);
  }

  // Guardar precios originales para poder restaurar al limpiar cliente
  // (declarados arriba junto a items)

  function applyClientPriceList(clientId, silent) {
    if (!clientId) return;
    $.ajax({
      url: window.location.pathname,
      type: 'POST',
      data: {
        action: 'get_client_prices',
        client_id: clientId,
        product_ids: '', // Enviar vacío para obtener info de lista sin precios específicos
        csrfmiddlewaretoken: csrftoken()
      },
      dataType: 'json',
      success: function(resp) {
        if (resp.has_price_list) {
          currentPriceList = resp;
          // Si hay items en el carrito, recalcular sus precios
          if (items.length > 0) {
            const productIds = items.map(it => it.id).join(',');
            // Obtener precios para los productos actuales
            $.ajax({
              url: window.location.pathname,
              type: 'POST',
              data: {
                action: 'get_client_prices',
                client_id: clientId,
                product_ids: productIds,
                csrfmiddlewaretoken: csrftoken()
              },
              dataType: 'json',
              success: function(resp2) {
                if (resp2.has_price_list) {
                  items.forEach(it => {
                    if (originalPrices[it.id] === undefined) {
                      originalPrices[it.id] = it.price;
                      originalFinals[it.id] = it.pvp_final;
                    }
                    const adjusted = resp2.prices[String(it.id)];
                    if (adjusted !== undefined) {
                      const ratio = adjusted / (originalPrices[it.id] || adjusted);
                      it.price = adjusted;
                      it.pvp_final = (it.pvp_final || 0) * ratio;
                    }
                  });
                  recalc();
                  if (!silent) {
                    const interestText = resp.interest_percentage > 0 ? ' + ' + resp.interest_percentage + '% int' : '';
                    showToast('info', 'Lista de precios aplicada: ' + resp.list_name + ' (' + resp.discount_percentage + '% desc' + interestText + ')');
                  }
                }
              }
            });
          } else if (!silent) {
            const interestText = resp.interest_percentage > 0 ? ' + ' + resp.interest_percentage + '% int' : '';
            showToast('info', 'Lista de precios activa: ' + resp.list_name + ' (' + resp.discount_percentage + '% desc' + interestText + ')');
          }
        } else {
          restoreOriginalPrices();
        }
      },
      error: function() {
        // Silencioso: si falla, no bloquea la venta
      }
    });
  }

  function restoreOriginalPrices() {
    if (Object.keys(originalPrices).length > 0) {
      items.forEach(it => {
        if (originalPrices[it.id] !== undefined) {
          const orig = originalPrices[it.id];
          const ratio = orig / (it.price || orig);
          it.price = orig;
          it.pvp_final = (it.pvp_final || 0) * ratio;
        }
      });
      originalPrices = {};
      originalFinals = {};
    }
    // Siempre limpiar la lista activa, aunque no haya precios guardados
    currentPriceList = null;
    recalc();
  }

  // Evento para limpiar cliente
  $('#btnClearClient').on('click', function() {
    $('#selectedClientId').val('');
    $('#selectedClientName').text('Anónimo');
    restoreOriginalPrices();
    restoreDefaultInvoiceType();
    // También limpiar lista de precios seleccionada manualmente
    $('#selectedPriceListId').val('');
    $('#selectedPriceListName').text('-');
    const modalEl = document.getElementById('clientSelectModal');
    const modal = bootstrap.Modal.getInstance(modalEl);
    if (modal) modal.hide();
    showToast('info', 'Cliente limpiado');
  });

  // Modo del modal de listas: 'cart' aplica a toda la venta, 'item' solo al ítem elegido
  let priceListModalItemIdx = null;

  // Función global para abrir modal de lista de precios (accesible desde onclick)
  window.openPriceListModal = function() {
    const modalEl = document.getElementById('priceListSelectModal');
    if (!modalEl) {
      console.error('[POS] Modal priceListSelectModal no encontrado');
      return;
    }
    priceListModalItemIdx = null;  // modo venta completa
    const modal = bootstrap.Modal.getInstance(modalEl) || new bootstrap.Modal(modalEl);
    modal.show();
    loadPriceLists();
  };

  // Abrir el mismo modal pero para aplicar la lista solo a un artículo del carrito
  window.openPriceListModalForItem = function(idx) {
    const modalEl = document.getElementById('priceListSelectModal');
    if (!modalEl) return;
    if (idx < 0 || !items[idx]) {
      showToast('warning', 'Seleccioná un artículo del carrito primero');
      return;
    }
    priceListModalItemIdx = idx;
    const modal = bootstrap.Modal.getInstance(modalEl) || new bootstrap.Modal(modalEl);
    modal.show();
    loadPriceLists();
  };

  // Evento para abrir modal de selección de lista de precios (respaldo jQuery)
  $('#btnSelectPriceList').on('click', function(e) {
    e.preventDefault();
    e.stopPropagation();
    window.openPriceListModal();
  });

  // Cargar listas de precios disponibles
  function loadPriceLists() {
    $.ajax({
      url: window.location.pathname,
      type: 'POST',
      data: {
        action: 'get_price_lists',
        csrfmiddlewaretoken: csrftoken()
      },
      dataType: 'json',
      success: function(resp) {
        const tbody = $('#priceListTableBody');
        tbody.empty();
        
        if (resp.length === 0) {
          tbody.append('<tr><td colspan="2" class="text-center text-muted">No hay listas de precios disponibles</td></tr>');
          return;
        }
        
        resp.forEach(pl => {
          const infoText = `${pl.discount_percentage}% desc` + (pl.interest_percentage > 0 ? ` + ${pl.interest_percentage}% int` : '');
        tbody.append(`
            <tr>
              <td>${pl.name} <span class="text-muted small">(${infoText})</span></td>
              <td>
                <button class="btn btn-sm btn-outline-primary" onclick="selectPriceList(${pl.id}, '${pl.name}', ${pl.discount_percentage}, ${pl.interest_percentage})">
                  <i class="fas fa-check"></i> Seleccionar
                </button>
              </td>
            </tr>
          `);
        });
      },
      error: function() {
        showToast('error', 'Error al cargar listas de precios');
      }
    });
  }

  // Seleccionar lista de precios
  window.selectPriceList = function(priceListId, priceListName, discountPercentage, interestPercentage) {
    // Modo ítem: aplicar la lista solo al artículo seleccionado
    if (priceListModalItemIdx !== null) {
      const it = items[priceListModalItemIdx];
      priceListModalItemIdx = null;
      if (!it) return;
      if (originalPrices[it.id] === undefined) {
        originalPrices[it.id] = it.price;
        originalFinals[it.id] = it.pvp_final;
      }
      $.ajax({
        url: window.location.pathname,
        type: 'POST',
        data: {
          action: 'get_price_list_prices',
          price_list_id: priceListId,
          product_ids: String(it.id),
          csrfmiddlewaretoken: csrftoken()
        },
        dataType: 'json',
        success: function(resp) {
          const newPrice = resp.prices && resp.prices[String(it.id)];
          if (resp.has_price_list && newPrice) {
            const rate = (typeof it.iva_rate !== 'undefined' && !isNaN(parseFloat(it.iva_rate))) ? parseFloat(it.iva_rate) : getIvaRate();
            const rate_decimal = rate > 1 ? rate / 100 : rate;
            it.price = newPrice;              // Precio neto con descuento (sin IVA)
            it.pvp_final = newPrice * (1 + rate_decimal);
            it.list_applied = priceListName;  // Marca para mostrar en el renglón
            recalc();
            showToast('success', `Lista "${priceListName}" aplicada a ${it.name}`);
          } else {
            showToast('info', `La lista no tiene precio definido para ${it.name}`);
          }
        },
        error: function() {
          showToast('error', 'Error al aplicar lista de precios');
        }
      });
      const modalEl0 = document.getElementById('priceListSelectModal');
      const modal0 = bootstrap.Modal.getInstance(modalEl0);
      if (modal0) modal0.hide();
      return;
    }

    $('#selectedPriceListId').val(priceListId);
    $('#selectedPriceListName').text(priceListName);
    
    // Guardar precios originales de los items que aún no los tienen
    items.forEach(it => {
      if (originalPrices[it.id] === undefined) {
        originalPrices[it.id] = it.price;
        originalFinals[it.id] = it.pvp_final;
      }
    });
    
    // Aplicar lista de precios
    currentPriceList = {
      list_name: priceListName,
      discount_percentage: discountPercentage,
      interest_percentage: interestPercentage || 0,
      has_price_list: true
    };
    
    // Obtener precios ajustados para los productos actuales
    if (items.length > 0) {
      const productIds = items.map(it => it.id).join(',');
      $.ajax({
        url: window.location.pathname,
        type: 'POST',
        data: {
          action: 'get_price_list_prices',
          price_list_id: priceListId,
          product_ids: productIds,
          csrfmiddlewaretoken: csrftoken()
        },
        dataType: 'json',
        success: function(resp) {
          if (resp.has_price_list) {
            items.forEach(it => {
              const newPrice = resp.prices[String(it.id)];
              if (newPrice && newPrice !== it.price) {
                it.price = newPrice; // Precio neto con descuento (sin IVA)
                // Calcular pvp_final con IVA
                const rate = (typeof it.iva_rate !== 'undefined' && !isNaN(parseFloat(it.iva_rate))) ? parseFloat(it.iva_rate) : getIvaRate();
                const rate_decimal = rate > 1 ? rate / 100 : rate;
                it.pvp_final = newPrice * (1 + rate_decimal); // Precio con IVA
              }
            });
            recalc();
            showToast('success', `Lista "${priceListName}" aplicada`);
          }
        },
        error: function() {
          showToast('error', 'Error al aplicar lista de precios');
        }
      });
    } else {
      recalc();
      showToast('success', `Lista "${priceListName}" seleccionada`);
    }
    
    // Cerrar modal
    const modalEl = document.getElementById('priceListSelectModal');
    const modal = bootstrap.Modal.getInstance(modalEl);
    if (modal) modal.hide();
  };

  // Evento para limpiar lista de precios
  $('#btnClearPriceList').on('click', function() {
    $('#selectedPriceListId').val('');
    $('#selectedPriceListName').text('-');
    restoreOriginalPrices();
    const modalEl = document.getElementById('priceListSelectModal');
    const modal = bootstrap.Modal.getInstance(modalEl);
    if (modal) modal.hide();
    showToast('info', 'Lista de precios limpiada');
  });

  function showAfipInfo(resp) {
    const infoBox = document.getElementById('afipInfoBox');
    const errorBox = document.getElementById('afipErrorBox');
    if (!infoBox || !errorBox) return;
    infoBox.style.display = 'none';
    errorBox.style.display = 'none';
    if (resp.afip_error) {
      errorBox.style.display = '';
      document.getElementById('afipErrorText').textContent = 'AFIP: ' + resp.afip_error;
      // Mostrar toast de error más visible
      showToast('error', 'Error AFIP: ' + resp.afip_error);
    } else if (resp.afip_cae) {
      infoBox.style.display = '';
      document.getElementById('afipCaeText').textContent = resp.afip_cae;
      document.getElementById('afipVtoText').textContent = resp.afip_cae_vto || '-';
      if (resp.afip_qr) {
        document.getElementById('afipQrImg').src = resp.afip_qr;
      }
    }
  }

  function doCreateSale() {
    const calc = buildPayload(false); // Ticket
    const subtotal = calc.subtotal_neto; // Subtotal = PVP sin IVA (neto)
    const iva = calc.iva_total; // IVA total
    const baseTotal = calc.subtotal_con_iva; // Total sin ajuste
    const total = baseTotal + roundingAdj; // Total a Pagar (incluye redondeo)
    const payMethod = ($('#payMethod').val() || 'cash');
    const invoiceType = ($('#invoiceType').val() || 'B'); // Tipo de factura seleccionado

    // Manejar notas de crédito (NC-A, NC-B, NC-C)
    let isCreditNote = false;
    let invoiceLetter = invoiceType;
    if (invoiceType.startsWith('NC-')) {
      isCreditNote = true;
      invoiceLetter = invoiceType.split('-')[1]; // Extraer A, B, o C
    }

    // Generar token único para esta venta
    const saleToken = 'sale_' + Date.now() + '_' + Math.random().toString(36).substr(2, 9);

    const payload = {
      cli: calc.client_id,
      items: calc.items_net,     // Detalle con precio neto
      subtotal, iva, total,
      rounding_amount: roundingAdj, // Ajuste de redondeo aplicado
      vat_breakdown: calc.vat_breakdown,  // Desglose de IVA por alícuota
      payment_method: payMethod,
      invoice_type: invoiceLetter, // Letra de factura (A, B, C)
      is_credit_note: isCreditNote, // Indicador de nota de crédito
      sale_token: saleToken  // Agregar token
    };
    
    // Agregar datos de tarjeta si corresponde
    if (payMethod === 'card' && window.cardPaymentData) {
      payload.card_type = window.cardPaymentData.card_type;
      payload.card_brand = window.cardPaymentData.card_brand;
      payload.card_plan_id = window.cardPaymentData.card_plan_id;
      payload.card_auth_code = window.cardPaymentData.card_auth_code;
      
      // Si es crédito con cuotas, recalcular total con multiplicador
      if (window.cardPaymentData.card_type === 'credit' && window.cardPaymentData.card_plan_id) {
        const cardPlanOption = $('#cardPlan').find(':selected');
        const multiplier = parseFloat(cardPlanOption.data('multiplier'));
        console.log('[DEBUG] Multiplicador para cálculo (doCreateSale):', multiplier);
        
        let effMultiplier = (!isNaN(multiplier) && multiplier > 0) ? multiplier : 1;
        if (effMultiplier !== 1) {
          payload.subtotal = (subtotal * effMultiplier).toFixed(2);
          payload.iva = (iva * effMultiplier).toFixed(2);
          // El redondeo se aplica después del recargo por tarjeta
          payload.total = (baseTotal * effMultiplier + roundingAdj).toFixed(2);
          console.log('[DEBUG] Totales con recargo - Subtotal:', payload.subtotal, 'IVA:', payload.iva, 'Total:', payload.total);
        } else {
          console.log('[DEBUG] Multiplicador 1 o 0, sin recargo');
        }
      }
      
      // Limpiar datos de tarjeta después de usar
      window.cardPaymentData = null;
    }
    // Vincular orden de pago QR de Mercado Pago si corresponde
    if (payMethod === 'mp' && window.mpQrOrderId) {
      payload.mp_qr_order_id = window.mpQrOrderId;
      window.mpQrOrderId = null;
    }
    ajaxAction('create_sale', { action: 'create_sale', sale: JSON.stringify(payload), sale_token: saleToken })
      .done(resp => {
        if (resp && resp.error) {
          showToast('error', 'Error al registrar: ' + resp.error);
          return;
        }
        if (resp && resp.id) {
          lastSaleId = resp.id;
          lastSaleIsBudget = false;
          flashSummary();
          showToast('success', 'Venta registrada correctamente.');
          showAfipInfo(resp);
          const modalEl = document.getElementById('printTicketModal');
          if (modalEl) {
            const modal = new bootstrap.Modal(modalEl);
            modal.show();
            // Recargar página después de que el modal se cierre
            modalEl.addEventListener('hidden.bs.modal', function () {
              window.location.reload();
            }, { once: true });
          }
          $('#btnClear').trigger('click');
        }
      })
      .fail(jq => {
        showToast('error', 'Error al registrar: ' + (jq.responseJSON ? jq.responseJSON.error : jq.statusText));
      });
  }

  function doInvoiceSale() {
    const calc = buildPayload(true); // Factura con IVA
    const subtotal = calc.subtotal_neto; // Subtotal = PVP sin IVA (neto)
    const iva = calc.iva_total;
    const baseTotal = calc.subtotal_con_iva; // Total sin ajuste
    const total = baseTotal + roundingAdj; // Total a Pagar (incluye redondeo)
    const payMethod = ($('#payMethod').val() || 'cash');
    const invoiceType = ($('#invoiceType').val() || 'B'); // Tipo de factura seleccionado

    // Manejar notas de crédito (NC-A, NC-B, NC-C)
    let isCreditNote = false;
    let invoiceLetter = invoiceType;
    if (invoiceType.startsWith('NC-')) {
      isCreditNote = true;
      invoiceLetter = invoiceType.split('-')[1]; // Extraer A, B, o C
    }

    // Generar token único para esta factura
    const saleToken = 'invoice_' + Date.now() + '_' + Math.random().toString(36).substr(2, 9);

    const payload = {
      cli: calc.client_id,
      items: calc.items_final,   // Detalle con IVA incluido
      subtotal, iva, total,
      rounding_amount: roundingAdj, // Ajuste de redondeo aplicado
      vat_breakdown: calc.vat_breakdown,  // Desglose de IVA por alícuota
      payment_method: payMethod,
      invoice_type: invoiceLetter, // Letra de factura (A, B, C)
      is_credit_note: isCreditNote, // Indicador de nota de crédito
      sale_token: saleToken  // Agregar token
    };
    
    // Agregar datos de tarjeta si corresponde
    if (payMethod === 'card' && window.cardPaymentData) {
      payload.card_type = window.cardPaymentData.card_type;
      payload.card_brand = window.cardPaymentData.card_brand;
      payload.card_plan_id = window.cardPaymentData.card_plan_id;
      payload.card_auth_code = window.cardPaymentData.card_auth_code;
      
      // Si es crédito con cuotas, recalcular total con multiplicador
      if (window.cardPaymentData.card_type === 'credit' && window.cardPaymentData.card_plan_id) {
        const cardPlanOption = $('#cardPlan').find(':selected');
        const multiplier = parseFloat(cardPlanOption.data('multiplier'));
        console.log('[DEBUG] Multiplicador para cálculo (doInvoiceSale):', multiplier);
        
        let effMultiplier = (!isNaN(multiplier) && multiplier > 0) ? multiplier : 1;
        if (effMultiplier !== 1) {
          payload.subtotal = (subtotal * effMultiplier).toFixed(2);
          payload.iva = (iva * effMultiplier).toFixed(2);
          // El redondeo se aplica después del recargo por tarjeta
          payload.total = (baseTotal * effMultiplier + roundingAdj).toFixed(2);
          console.log('[DEBUG] Totales con recargo - Subtotal:', payload.subtotal, 'IVA:', payload.iva, 'Total:', payload.total);
        } else {
          console.log('[DEBUG] Multiplicador 1 o 0, sin recargo');
        }
      }
      
      // Limpiar datos de tarjeta después de usar
      window.cardPaymentData = null;
    }
    // Vincular orden de pago QR de Mercado Pago si corresponde
    if (payMethod === 'mp' && window.mpQrOrderId) {
      payload.mp_qr_order_id = window.mpQrOrderId;
      window.mpQrOrderId = null;
    }
    ajaxAction('invoice', { action: 'invoice', sale: JSON.stringify(payload), sale_token: saleToken })
      .done(resp => {
        if (resp && resp.error) {
          showToast('error', 'Error al facturar: ' + resp.error);
          return;
        }
        if (resp && resp.id) {
          lastSaleId = resp.id;
          lastSaleIsBudget = false;
          flashSummary();
          showToast('success', 'Factura generada correctamente.');
          showAfipInfo(resp);
          const modalEl = document.getElementById('printTicketModal');
          if (modalEl) {
            const modal = new bootstrap.Modal(modalEl);
            modal.show();
            // Recargar página después de que el modal se cierre
            modalEl.addEventListener('hidden.bs.modal', function () {
              window.location.reload();
            }, { once: true });
          }
          $('#btnClear').trigger('click');
        }
      })
      .fail(jq => {
        showToast('error', 'Error al facturar: ' + (jq.responseJSON ? jq.responseJSON.error : jq.statusText));
      });
  }

  function doCreateBudget() {
    const calc = buildPayload(false);
    // Usar precios finales (con IVA) para que coincidan con los del carrito
    const subtotal = calc.subtotal_con_iva;
    const iva = 0; // El IVA ya viene incluido en el precio del ítem
    let total = subtotal;
    const payMethod = ($('#payMethod').val() || 'cash');
    const budgetNotes = $('#budgetNotes').val() || '';
    // Solo considerar lista de precios si hay un ID seleccionado (no basta con el nombre)
    const priceListId = $('#selectedPriceListId').val() || null;
    const rawPriceListName = $('#selectedPriceListName').text() || '';
    const priceListName = (priceListId && rawPriceListName && rawPriceListName !== '-') ? rawPriceListName : null;
    const discountAmount = calc.discount_amount || 0;
    
    // Si es tarjeta de crédito con plan de cuotas, calcular recargo
    let planInfo = null;
    if (payMethod === 'card' && window.cardPaymentData && window.cardPaymentData.card_type === 'credit' && window.cardPaymentData.card_plan_id) {
      const planSelect = $('#cardPlan option[value="' + window.cardPaymentData.card_plan_id + '"]');
      const installments = parseFloat(planSelect.data('installments'));
      let multiplier = parseFloat(planSelect.data('multiplier'));
      if (isNaN(multiplier) || multiplier <= 0) multiplier = 1;
      if (installments && installments > 0 && multiplier > 1) {
        const newTotal = subtotal * multiplier;
        const surchargeAmount = newTotal - subtotal;
        const installmentAmount = newTotal / installments;
        total = newTotal;
        planInfo = {
          name: planSelect.text().trim(),
          installments: installments,
          multiplier: multiplier,
          surcharge: surchargeAmount,
          total_with_surcharge: newTotal,
          installment_amount: installmentAmount
        };
      }
    }

    // Aplicar ajuste de redondeo al total final
    total = total + roundingAdj;

    // Llenar modal de confirmación
    $('#budgetConfirmClient').text(calc.client_name || 'Cliente no seleccionado');
    $('#budgetConfirmNotes').text(budgetNotes || 'Sin notas');
    
    // Llenar tabla de items
    const tbody = $('#budgetConfirmItems');
    tbody.empty();
    
    calc.items_final.forEach(item => {
      // Mostrar precio original; el descuento se detalla en los totales
      const row = `
        <tr>
          <td>${item.name}</td>
          <td class="text-center">${item.cant}</td>
          <td class="text-end">${fmt(item.price_original)}</td>
          <td class="text-end">${fmt(item.cant * item.price_original)}</td>
        </tr>
      `;
      tbody.append(row);
    });

    // Llenar totales
    $('#budgetConfirmItemsCount').text(calc.items_final.length);
    // Si hay descuento, mostrar subtotal original + descuento + total con descuento
    if (priceListName && discountAmount > 0.01) {
      $('#budgetConfirmSubtotal').text(fmt(calc.subtotal_original));
      $('#budgetConfirmDiscount').text('-' + fmt(discountAmount));
      $('#budgetConfirmSubtotalDiscounted').text(fmt(subtotal));
      $('#budgetDiscountFooterRow').show();
    } else {
      $('#budgetConfirmSubtotal').text(fmt(subtotal));
      $('#budgetDiscountFooterRow').hide();
    }
    $('#budgetConfirmIva').text(fmt(calc.iva_total));
    $('#budgetConfirmTotal').text(fmt(total));

    // Mostrar info de plan de cuotas si hay recargo
    if (planInfo) {
      $('#budgetPlanName').text(planInfo.name);
      $('#budgetPlanSurcharge').text(fmt(planInfo.surcharge) + ' (' + ((planInfo.multiplier - 1) * 100).toFixed(1) + '%)');
      $('#budgetPlanTotal').text(fmt(planInfo.total_with_surcharge));
      $('#budgetPlanInstallments').text(planInfo.installments);
      $('#budgetPlanInstallmentAmount').text(fmt(planInfo.installment_amount));
      $('#budgetPlanInfo').show();
    } else {
      $('#budgetPlanInfo').hide();
    }

    // Mostrar info de lista de precios si hay una aplicada
    if (priceListName) {
      $('#budgetPriceListName').text(priceListName);
      if (discountAmount > 0.01) {
        $('#budgetDiscountAmount').text(fmt(discountAmount));
        $('#budgetDiscountRow').removeAttr('style').show();
      } else {
        $('#budgetDiscountRow').hide();
      }
      $('#budgetPriceListInfo').show();
    } else {
      $('#budgetPriceListInfo').hide();
    }
    
    // Guardar datos para enviar después de confirmar
    const now = new Date();
    const pad = n => String(n).padStart(2, '0');
    const dateStr = now.getFullYear() + '-' + pad(now.getMonth()+1) + '-' + pad(now.getDate()) + ' ' + pad(now.getHours()) + ':' + pad(now.getMinutes()) + ':' + pad(now.getSeconds());
    window.budgetPayload = {
      cli: calc.client_id,
      products: calc.items_final.map(it => ({ id: it.id, cant: it.cant, price: it.price, subtotal: it.subtotal })),
      subtotal, iva, total,
      rounding_amount: roundingAdj,
      payment_method: payMethod,
      is_budget: true,
      budget_notes: budgetNotes,
      date_joined: dateStr,
      subtotal_original: (priceListName && discountAmount > 0.01) ? calc.subtotal_original : 0,
      discount_amount: discountAmount,
      price_list_id: priceListId || null,
      sale_token: 'budget_' + Date.now() + '_' + Math.random().toString(36).substr(2, 9)
    };
    // Incluir datos de tarjeta si hay plan seleccionado
    if (payMethod === 'card' && window.cardPaymentData) {
      window.budgetPayload.card_type = window.cardPaymentData.card_type;
      window.budgetPayload.card_brand = window.cardPaymentData.card_brand;
      window.budgetPayload.card_plan_id = window.cardPaymentData.card_plan_id;
    }
    // Incluir datos de pago combinado si existen
    if (payMethod === 'combined' && window.combinedPaymentData) {
      window.budgetPayload.payment_method_desc = window.combinedPaymentData.description;
      window.budgetPayload.combined_payments = [
        { method: window.combinedPaymentData.first_method, amount: window.combinedPaymentData.first_amount },
        { method: window.combinedPaymentData.second_method, amount: window.combinedPaymentData.second_amount }
      ];
    }
    // Guardar info para WhatsApp
    window.budgetWhatsAppData = {
      client_name: calc.client_name || 'Cliente no seleccionado',
      items: calc.items_final.map(it => ({ name: it.name, cant: it.cant, pvp: it.price_original })),
      subtotal: subtotal,
      total: total,
      planInfo: planInfo,
      notes: budgetNotes,
      payMethod: payMethod,
      combinedPaymentData: (payMethod === 'combined') ? window.combinedPaymentData : null,
      priceListName: priceListName,
      discountAmount: discountAmount
    };
    
    // Mostrar modal
    const modal = new bootstrap.Modal(document.getElementById('budgetConfirmModal'));
    modal.show();
  }

  // Mostrar/ocultar campo de importe recibido según método de pago
  function updateCashPaymentSection() {
    const payMethod = $('#payMethod').val();
    const $cashSection = $('#cashPaymentSection');
    
    if (payMethod === 'cash') {
      $cashSection.show();
      // Calcular vuelto inicial
      calculateChange();
    } else {
      $cashSection.hide();
    }
  }

  // Calcular vuelto
  function calculateChange() {
    const total = parseFloat($('#tTotal').text().replace('$', '').replace(/,/g, '')) || 0;
    const amountReceived = parseFloat($('#amountReceived').val()) || 0;
    const change = amountReceived - total;
    
    $('#changeAmount').text(fmt(change >= 0 ? change : 0));
    
    // Si el importe recibido es menor al total, mostrar en rojo
    if (change < 0) {
      $('#changeAmount').removeClass('text-success').addClass('text-danger');
    } else {
      $('#changeAmount').removeClass('text-danger').addClass('text-success');
    }
  }

  // Event listener para cambio de método de pago
  $('#payMethod').on('change', function() {
    updateCashPaymentSection();
  });

  // Event listener para cambio de importe recibido
  $('#amountReceived').on('input', function() {
    calculateChange();
  });

  // Actualizar vuelto y resumen de cuenta corriente cuando cambian los totales
  const originalRecalc = recalc;
  recalc = function() {
    originalRecalc();
    calculateChange();
    updateEmployeeAccountSummary();
  };

  // Inicializar estado del campo de efectivo
  updateCashPaymentSection();

  // Botón principal: abrir modal para elegir modo de registro
  $('#btnCheckout').on('click', function () {
    // Prevenir doble clic
    if ($(this).prop('disabled')) return;
    
    if (!items.length) { showToast('warning', 'No hay ítems en el carrito.'); return; }
    
    // Verificar si se seleccionó pagos combinados
    const payMethod = $('#payMethod').val();
    console.log('[DEBUG] Método de pago seleccionado:', payMethod);
    
    if (payMethod === 'combined') {
      openCombinedPaymentModal();
      return;
    }
    
    // Si el método de pago es tarjeta, abrir modal de selección de tarjeta
    if (payMethod === 'card') {
      console.log('[DEBUG] Abriendo modal de tarjeta...');
      openCardPaymentModal();
      return;
    }

    // Mercado Pago -> cobro con QR dinamico
    if (payMethod === 'mp') {
      openMpQrModal();
      return;
    }

    const modalEl = document.getElementById('saleModeModal');
    if (!modalEl) {
      // Fallback si por alguna razón no se cargó el modal
      doCreateSale();
      return;
    }
    const modal = new bootstrap.Modal(modalEl);
    modal.show();
  });

  // Funciones para pagos con tarjeta
  function openCardPaymentModal() {
    // Resetear modal
    $('#cardDebit').prop('checked', false);
    $('#cardCredit').prop('checked', true);
    $('#cardBrand').val('visa');
    $('#cardPlan').val('');
    $('#cardAuthCode').val('');
    $('#installmentInfo').hide();
    $('#creditOptions').show();
    $('#cardInfoText').text('Seleccione las opciones de tarjeta para continuar');
    
    // Filtrar planes por marca inicial
    $('#cardBrand').trigger('change');
    
    const modal = new bootstrap.Modal(document.getElementById('cardPaymentModal'));
    modal.show();
  }
  
  // Manejar cambio de tipo de tarjeta
  $(document).on('change', 'input[name="cardType"]', function() {
    const cardType = $(this).val();
    if (cardType === 'debit') {
      $('#creditOptions').hide();
      $('#cardInfoText').text('Pago con tarjeta de débito - sin recargo');
    } else {
      $('#creditOptions').show();
      $('#cardInfoText').text('Seleccione el plan de cuotas para ver el recargo');
    }
  });
  
  // Manejar cambio de marca de tarjeta - filtrar planes por marca
  $(document).on('change', '#cardBrand', function() {
    const brand = $(this).val();
    const $planSelect = $('#cardPlan');
    const $options = $planSelect.find('option');
    
    // Mostrar solo las opciones que coinciden con la marca (o la opción vacía)
    $options.each(function() {
      const optBrand = $(this).data('card-brand');
      if (!optBrand || optBrand === brand) {
        $(this).show().prop('disabled', false);
      } else {
        $(this).hide().prop('disabled', true);
      }
    });
    
    // Resetear selección
    $planSelect.val('');
    $('#installmentInfo').hide();
    
    // Actualizar info
    if ($planSelect.find('option:not(:disabled)').length > 1) {
      $('#cardInfoText').text('Seleccione el plan de cuotas para ver el recargo');
    } else {
      $('#cardInfoText').text('No hay planes disponibles para esta marca');
    }
  });
  
  // Manejar cambio de plan de cuotas
  $(document).on('change', '#cardPlan', function() {
    const selectedOption = $(this).find(':selected');
    const installments = parseFloat(selectedOption.data('installments'));
    let multiplier = parseFloat(selectedOption.data('multiplier'));
    
    if (isNaN(multiplier) || multiplier <= 0) {
      multiplier = 1; // Sin recargo
    }
    
    if (installments && !isNaN(installments) && installments > 0) {
      // Obtener el total base del carrito (sin el ajuste de redondeo)
      const originalTotal = lastBaseTotal || parseFormattedAmount($('#tTotal').text());
      
      const newTotal = originalTotal * multiplier + roundingAdj;
      const installmentAmount = newTotal / installments;
      const surchargeAmount = newTotal - originalTotal;
      const surchargePercent = ((multiplier - 1) * 100).toFixed(1);
      
      $('#cardOriginalTotal').text(fmt(originalTotal));
      if (surchargeAmount > 0.01) {
        $('#cardSurcharge').text(fmt(surchargeAmount) + ' (' + surchargePercent + '%)');
      } else {
        $('#cardSurcharge').text('Sin recargo');
      }
      $('#cardNewTotal').text(fmt(newTotal));
      $('#installmentCount').text(installments);
      $('#installmentAmount').text(fmt(installmentAmount));
      $('#installmentInfo').show();
      // Total a cobrar ajustable: el redondeo se aplica sobre el total CON recargo
      $('#cardFinalTotal').val(newTotal.toFixed(2));
      buildCardRoundingChips(originalTotal * multiplier);
      updateCardFinalDerived();
      if (surchargeAmount > 0.01) {
        $('#cardInfoText').text('Plan seleccionado: ' + installments + ' cuotas con recargo del ' + surchargePercent + '%');
      } else {
        $('#cardInfoText').text('Plan seleccionado: ' + installments + ' cuotas sin recargo');
      }
    } else {
      $('#installmentInfo').hide();
      $('#cardInfoText').text('Seleccione un plan de cuotas');
    }
  });

  // Multiplicador del plan de cuotas seleccionado (1 si no hay / invalido)
  function cardPlanMultiplier() {
    const opt = $('#cardPlan').find(':selected');
    const m = parseFloat(opt.data('multiplier'));
    return (!isNaN(m) && m > 0) ? m : 1;
  }

  // Chips de redondeo sobre el total CON recargo por tarjeta
  function buildCardRoundingChips(surchargedTotal) {
    const chips = [];
    [100, 500, 1000].forEach(step => {
      const down = Math.floor((surchargedTotal - 0.001) / step) * step;
      const up = Math.ceil((surchargedTotal + 0.001) / step) * step;
      if (down < surchargedTotal) chips.push({ label: '↓ ' + fmt(down), val: down, cls: 'btn-outline-danger' });
      if (up > surchargedTotal) chips.push({ label: '↑ ' + fmt(up), val: up, cls: 'btn-outline-success' });
    });
    const $chips = $('#cardRoundingChips').empty();
    chips.forEach(c => {
      $('<button type="button">')
        .addClass('btn btn-sm ' + c.cls)
        .text(c.label)
        .on('click', () => { $('#cardFinalTotal').val(c.val.toFixed(2)); updateCardFinalDerived(); })
        .appendTo($chips);
    });
  }

  // Recalcula cuota e info del ajuste cuando se edita el total a cobrar
  function updateCardFinalDerived() {
    const installments = parseFloat($('#cardPlan').find(':selected').data('installments')) || 0;
    const surchargedBase = lastBaseTotal * cardPlanMultiplier();
    const finalVal = parseFloat($('#cardFinalTotal').val());
    if (installments > 0 && !isNaN(finalVal) && finalVal > 0) {
      $('#installmentAmount').text(fmt(finalVal / installments));
      const diff = Math.round((finalVal - surchargedBase) * 100) / 100;
      if (Math.abs(diff) > 0.005) {
        $('#cardRoundingInfo').text('Ajuste: ' + (diff < 0 ? '-' : '+') + fmt(Math.abs(diff)) +
          (diff < 0 ? ' (a favor del cliente)' : ' (a favor del vendedor)'));
      } else {
        $('#cardRoundingInfo').text('');
      }
    }
  }

  $(document).on('input', '#cardFinalTotal', updateCardFinalDerived);

  // Confirmar pago con tarjeta
  $(document).on('click', '#btnConfirmCardPayment', function() {
    const cardType = $('input[name="cardType"]:checked').val();
    const cardBrand = $('#cardBrand').val();
    const cardPlan = $('#cardPlan').val();
    const cardAuthCode = $('#cardAuthCode').val();
    
    if (!cardType) {
      showToast('warning', 'Debe seleccionar el tipo de tarjeta');
      return;
    }
    
    if (cardType === 'credit' && !cardPlan) {
      showToast('warning', 'Debe seleccionar un plan de cuotas');
      return;
    }

    // Redondeo sobre el total CON recargo: el ajuste apunta al total final que paga el cliente
    if (cardType === 'credit' && cardPlan) {
      const finalVal = parseFloat($('#cardFinalTotal').val());
      if (!isNaN(finalVal) && finalVal > 0) {
        roundingAdj = Math.round((finalVal - lastBaseTotal * cardPlanMultiplier()) * 100) / 100;
        roundingBase = lastBaseTotal;
        recalc();
        calculateChange();
      }
    }

    // Guardar datos de tarjeta en variable global para usar en la venta
    window.cardPaymentData = {
      card_type: cardType,
      card_brand: cardBrand,
      card_plan_id: cardPlan || null,
      card_auth_code: cardAuthCode
    };
    
    // Cerrar modal y continuar con el flujo normal
    bootstrap.Modal.getInstance(document.getElementById('cardPaymentModal')).hide();
    
    // Si estamos en modo presupuesto, ir directo a crear presupuesto
    if (window.posMode === 'budget') {
      doCreateBudget();
      return;
    }
    
    // Abrir modal de modo de venta (ticket vs factura)
    const modalEl = document.getElementById('saleModeModal');
    if (modalEl) {
      const modal = new bootstrap.Modal(modalEl);
      modal.show();
    } else {
      doCreateSale();
    }
  });

  // Funciones para pagos combinados
  function openCombinedPaymentModal() {
    // Establecer valores iniciales
    $('#firstPaymentAmount').val('');
    $('#firstPaymentMethod').val('cash');
    $('#combinedRemaining').text(fmt(0));
    $('#btnCombinedPaymentStep2').prop('disabled', true);
    // Resetear estado del paso 2 y opciones de tarjeta
    $('#secondPaymentMethod').val('cash');
    $('#secondPaymentMethod option').prop('disabled', false).show();
    $('#secondPaymentAmount').val('');
    ['1', '2'].forEach(suffix => {
      $('#combinedCardCredit' + suffix).prop('checked', true);
      $('#combinedCardPlan' + suffix).val('').prop('disabled', false);
      $('#combinedPlanInfo' + suffix).empty();
    });
    $('#cardOptsFirst, #cardOptsSecond').hide();
    $('#combinedPlanTotal').empty();
    $('#combinedCardOptions').hide();
    
    // Calcular totales según el tipo de comprobante seleccionado
    updateCombinedTotals();
    
    const modal = new bootstrap.Modal(document.getElementById('combinedPaymentModal'));
    modal.show();
  }

  // Actualizar totales cuando cambia tipo de comprobante
  $(document).on('change', 'input[name="combinedInvoiceType"]', function() {
    updateCombinedTotals();
  });

  function updateCombinedTotals() {
    const wantsInvoice = $('#combinedInvoice').is(':checked');
    // Usar la misma lógica de buildPayload() para que el total coincida con el resumen
    const calc = buildPayload(wantsInvoice);
    
    $('#combinedSubtotalAmount').text(fmt(calc.subtotal_neto));
    $('#combinedIvaAmount').text(fmt(calc.iva_total));
    $('#combinedTotalAmount').text(fmt(calc.subtotal_con_iva + roundingAdj));
    
    // Actualizar restante
    const firstAmountText = $('#firstPaymentAmount').val();
    const firstAmount = parseFloat(firstAmountText) || 0;
    const totalText = $('#combinedTotalAmount').text();
    const total = parseFormattedAmount(totalText);
    
    // Si el primer monto es mayor que el nuevo total, limpiar el campo
    if (firstAmount > total) {
      $('#firstPaymentAmount').val('');
      $('#combinedRemaining').text(fmt(total));
      $('#btnCombinedPaymentStep2').prop('disabled', true);
    } else {
      const remaining = total - firstAmount;
      
      // Si el restante es negativo, mostrar 0 y deshabilitar el botón
      if (remaining < 0) {
        $('#combinedRemaining').text(fmt(0));
        $('#btnCombinedPaymentStep2').prop('disabled', true);
      } else {
        $('#combinedRemaining').text(fmt(remaining));
        // Habilitar solo si el primer monto es válido
        $('#btnCombinedPaymentStep2').prop('disabled', firstAmount <= 0 || firstAmount >= total);
      }
    }
  }

  // Calcular monto restante en tiempo real
  $(document).on('input', '#firstPaymentAmount', function() {
    const totalText = $('#combinedTotalAmount').text();
    const total = parseFormattedAmount(totalText);
    const firstAmountText = $(this).val();
    const firstAmount = parseFloat(firstAmountText) || 0;
    const remaining = total - firstAmount;
    
    if (firstAmount > 0 && firstAmount < total) {
      $('#combinedRemaining').text(fmt(remaining));
      $('#btnCombinedPaymentStep2').prop('disabled', false);
    } else if (firstAmount >= total) {
      $('#combinedRemaining').text(fmt(0));
      $('#btnCombinedPaymentStep2').prop('disabled', true);
      showToast('warning', 'El primer monto debe ser menor que el total');
    } else {
      $('#combinedRemaining').text(fmt(0));
      $('#btnCombinedPaymentStep2').prop('disabled', true);
    }
  });

  // Continuar al paso 2
  $(document).on('click', '#btnCombinedPaymentStep2', function() {
    const total = parseFormattedAmount($('#combinedTotalAmount').text());
    const firstAmount = parseFloat($('#firstPaymentAmount').val()) || 0;
    const firstMethod = $('#firstPaymentMethod').val();
    
    if (firstAmount <= 0 || firstAmount >= total) {
      showToast('warning', 'Ingrese un monto válido menor que el total');
      return;
    }
    
    const remaining = total - firstAmount;
    
    // Validar que remaining sea un número válido
    if (isNaN(remaining) || remaining < 0) {
      showToast('error', 'Error en el cálculo del monto restante');
      return;
    }
    
    // Llenar datos del paso 2
    const wantsInvoice = $('#combinedInvoice').is(':checked');
    const invoiceType = wantsInvoice ? 'Factura' : 'Ticket';
    $('#firstPaymentSummary').text(`${getPaymentMethodName(firstMethod)}: ${fmt(firstAmount)} (${invoiceType})`);
    
    // Deshabilitar y ocultar el método ya elegido en el segundo select
    // (tarjeta puede repetirse: débito + crédito en la misma venta)
    $('#secondPaymentMethod option').prop('disabled', false).show();
    if (firstMethod !== 'card') {
      $('#secondPaymentMethod option[value="' + firstMethod + '"]').prop('disabled', true).hide();
      // Si el valor actual es el deshabilitado, cambiar al primero disponible
      if ($('#secondPaymentMethod').val() === firstMethod) {
        const firstAvailable = $('#secondPaymentMethod option:not(:disabled)').first().val();
        $('#secondPaymentMethod').val(firstAvailable);
      }
    }
    
    // Establecer el segundo pago con el restante
    const secondPaymentValue = remaining.toFixed(2);
    $('#secondPaymentAmount').val(secondPaymentValue);
    
    // Cerrar modal paso 1 y abrir paso 2
    bootstrap.Modal.getInstance(document.getElementById('combinedPaymentModal')).hide();
    const modal2 = new bootstrap.Modal(document.getElementById('combinedPaymentStep2Modal'));
    modal2.show();
    
    // Establecer el segundo pago después de que el modal se muestre
    setTimeout(() => {
      $('#secondPaymentAmount').val(secondPaymentValue);
      updateCombinedCardOptions();
      updateCombinedPlanPreview();
    }, 100);
  });

  // Volver al paso 1
  $(document).on('click', '#btnCombinedPaymentBack', function() {
    bootstrap.Modal.getInstance(document.getElementById('combinedPaymentStep2Modal')).hide();
    const modal1 = new bootstrap.Modal(document.getElementById('combinedPaymentModal'));
    modal1.show();
  });

  // Permitir edición manual del segundo monto y validar en tiempo real
  $(document).on('input', '#secondPaymentAmount', function() {
    const total = parseFormattedAmount($('#combinedTotalAmount').text());
    const firstAmount = parseFloat($('#firstPaymentAmount').val()) || 0;
    const secondAmount = parseFloat($(this).val()) || 0;
    const remaining = total - firstAmount - secondAmount;
    
    // Mostrar advertencia si el monto no es correcto
    if (secondAmount <= 0) {
      showToast('warning', 'El segundo monto debe ser mayor que 0');
    } else if (Math.abs((firstAmount + secondAmount) - total) > 0.01) {
      showToast('warning', `El restante debería ser ${fmt(remaining)}`);
    }
  });

  // Mostrar opciones de tarjeta/plan por cada parte que sea tarjeta
  function updateCombinedCardOptions() {
    const firstIsCard = $('#firstPaymentMethod').val() === 'card';
    const secondIsCard = $('#secondPaymentMethod').val() === 'card';
    $('#combinedCardOptions').toggle(firstIsCard || secondIsCard);
    $('#cardOptsFirst').toggle(firstIsCard);
    $('#cardOptsSecond').toggle(secondIsCard);
  }
  $(document).on('change', '#firstPaymentMethod, #secondPaymentMethod', function() {
    updateCombinedCardOptions();
    updateCombinedPlanPreview();
  });

  // Débito: sin plan ni recargo. Crédito: plan habilitado (por cada parte tarjeta)
  $(document).on('change', 'input[name="combinedCardType1"], input[name="combinedCardType2"]', function() {
    const $plan = $('#combinedCardPlan' + this.name.slice(-1));
    if ($(this).val() === 'debit') {
      $plan.val('').prop('disabled', true);
    } else {
      $plan.prop('disabled', false);
    }
    updateCombinedPlanPreview();
  });

  // Vista previa del monto a cobrar en tarjeta con interés (por cada parte tarjeta)
  function updateCombinedPlanPreview() {
    const total = parseFormattedAmount($('#combinedTotalAmount').text());
    let totalSurcharge = 0;
    [
      { suffix: '1', method: $('#firstPaymentMethod').val(), amount: parseFloat($('#firstPaymentAmount').val()) || 0 },
      { suffix: '2', method: $('#secondPaymentMethod').val(), amount: parseFloat($('#secondPaymentAmount').val()) || 0 }
    ].forEach(part => {
      const $info = $('#combinedPlanInfo' + part.suffix);
      const opt = $('#combinedCardPlan' + part.suffix).find(':selected');
      const mult = parseFloat(opt.data('multiplier'));
      const cardType = $('input[name="combinedCardType' + part.suffix + '"]:checked').val() || 'credit';
      if (part.method !== 'card' || cardType !== 'credit' || !mult || mult <= 1 || part.amount <= 0) {
        $info.empty();
        return;
      }
      const surcharge = Math.round(part.amount * (mult - 1) * 100) / 100;
      const cardFinal = Math.round(part.amount * mult * 100) / 100;
      totalSurcharge += surcharge;
      $info.html(
        '<div class="alert alert-warning p-2 mb-0">' +
        'A cobrar en esta tarjeta: <strong class="text-dark">' + fmt(cardFinal) + '</strong>' +
        ' <span class="text-muted">(' + fmt(part.amount) + ' + interés ' + fmt(surcharge) + ')</span></div>'
      );
    });
    $('#combinedPlanTotal').html(totalSurcharge > 0
      ? '<div class="alert alert-warning p-2 mb-0">Nuevo total venta: <strong class="fs-5 text-dark">' + fmt(total + totalSurcharge) + '</strong></div>'
      : '');
  }
  $(document).on('change', '#combinedCardPlan1, #combinedCardPlan2', updateCombinedPlanPreview);
  $(document).on('input change', '#firstPaymentAmount, #secondPaymentAmount', updateCombinedPlanPreview);

  // Confirmar pagos combinados
  $(document).on('click', '#btnCombinedPaymentConfirm', function() {
    const total = parseFormattedAmount($('#combinedTotalAmount').text());
    const firstAmount = parseFloat($('#firstPaymentAmount').val()) || 0;
    const firstMethod = $('#firstPaymentMethod').val();
    const secondMethod = $('#secondPaymentMethod').val();
    const secondAmount = parseFloat($('#secondPaymentAmount').val()) || 0;
    const wantsInvoice = $('#combinedInvoice').is(':checked');
    
    if (Math.abs((firstAmount + secondAmount) - total) > 0.01) {
      showToast('error', 'Los montos no suman el total correcto');
      $(this).prop('disabled', false);
      return;
    }
    
    // Plan obligatorio en cada parte que sea tarjeta de crédito
    const partCardType = {};
    const cardParts = [[firstMethod, '1', 'primer'], [secondMethod, '2', 'segundo']];
    for (const [method, suffix, label] of cardParts) {
      if (method !== 'card') continue;
      const cardType = $('input[name="combinedCardType' + suffix + '"]:checked').val() || 'credit';
      partCardType[suffix] = cardType;
      if (cardType === 'credit' && !$('#combinedCardPlan' + suffix).val()) {
        showToast('warning', `El ${label} pago es tarjeta de crédito: seleccione el plan de cuotas`);
        $('#combinedCardPlan' + suffix).focus();
        return;
      }
    }

    // Construir payload de pagos combinados
    const calc = buildPayload(wantsInvoice); // Usar IVA si es factura
    
    // Generar token único para esta venta combinada
    const saleToken = 'combined_' + Date.now() + '_' + Math.random().toString(36).substr(2, 9);
    
    // Usar items con IVA si es factura, sin IVA si es ticket
    const items = wantsInvoice ? calc.items_final : calc.items_net;
    const subtotal = calc.subtotal_neto;
    const iva = calc.iva_total;
    
    // Plan de cuotas sobre cada porcion tarjeta de crédito (el cliente paga el recargo)
    let cardSurcharge = 0;
    const combinedPayments = [
      { method: firstMethod, amount: firstAmount },
      { method: secondMethod, amount: secondAmount }
    ];
    combinedPayments.forEach((p, idx) => {
      if (p.method !== 'card') return;
      const suffix = String(idx + 1);
      const cardType = partCardType[suffix] || 'credit';
      p.card_type = cardType;
      const planOpt = $('#combinedCardPlan' + suffix).find(':selected');
      const multiplier = parseFloat(planOpt.data('multiplier'));
      if (cardType === 'credit' && planOpt.val() && multiplier > 1) {
        p.card_plan_id = parseInt(planOpt.val());
        p.installments = parseFloat(planOpt.data('installments'));
        p.multiplier = multiplier;
        p.surcharge = Math.round(p.amount * (multiplier - 1) * 100) / 100;
        p.amount_final = Math.round(p.amount * multiplier * 100) / 100;
        cardSurcharge += p.surcharge;
      }
    });
    const describePart = p => p.method === 'card'
      ? `Tarjeta ${p.card_type === 'debit' ? 'Débito' : 'Crédito'}`
      : getPaymentMethodName(p.method);
    const paymentDescription = `${describePart(combinedPayments[0])} + ${describePart(combinedPayments[1])}`;

    const payload = {
      items: items,
      subtotal: subtotal,
      iva: iva,
      total: total + cardSurcharge,
      rounding_amount: roundingAdj,
      payment_method: 'combined',
      payment_method_desc: paymentDescription + (cardSurcharge > 0 ? ' (con recargo plan $' + cardSurcharge.toFixed(2) + ')' : ''),
      combined_payments: combinedPayments
    };
    if (cardSurcharge > 0) {
      showToast('info', `Recargo del plan sobre tarjeta: ${fmt(cardSurcharge)} — Nuevo total: ${fmt(total + cardSurcharge)}`);
    }
    
    // Cerrar modal y registrar venta
    bootstrap.Modal.getInstance(document.getElementById('combinedPaymentStep2Modal')).hide();
    
    // Si estamos en modo presupuesto, ir a crear presupuesto
    if (window.posMode === 'budget') {
      window.combinedPaymentData = {
        first_method: firstMethod,
        first_amount: firstAmount,
        second_method: secondMethod,
        second_amount: secondAmount,
        description: paymentDescription
      };
      doCreateBudget();
      return;
    }
    
    if (wantsInvoice) {
      // Generar factura
      ajaxAction('invoice', { action: 'invoice', sale: JSON.stringify(payload), sale_token: saleToken })
        .done(resp => {
          if (resp && resp.error) {
            showToast('error', 'Error al facturar: ' + resp.error);
            $(this).prop('disabled', false);
            return;
          }
          flashSummary();
          if (resp.invoice_url) {
            window.open(resp.invoice_url, '_blank');
          } else {
            showToast('success', 'Factura generada.');
          }
          setTimeout(() => {
            window.location.reload();
          }, 2000);
          $('#btnClear').trigger('click');
        })
        .fail(jq => {
          showToast('error', 'Error al facturar: ' + (jq.responseJSON ? jq.responseJSON.error : jq.statusText));
          $(this).prop('disabled', false);
        });
    } else {
      // Registrar venta normal
      ajaxAction('create_sale', { action: 'create_sale', sale: JSON.stringify(payload), sale_token: saleToken })
        .done(resp => {
          if (resp && resp.error) {
            showToast('error', 'Error al registrar: ' + resp.error);
            $(this).prop('disabled', false);
            return;
          }
          if (resp && resp.id) {
            lastSaleId = resp.id;
            lastSaleIsBudget = false;
            flashSummary();
            showToast('success', 'Venta con pagos combinados registrada correctamente.');
            const modalEl = document.getElementById('printTicketModal');
            if (modalEl) {
              const modal = new bootstrap.Modal(modalEl);
              modal.show();
              // Recargar página después de que el modal se cierre
              modalEl.addEventListener('hidden.bs.modal', function () {
                window.location.reload();
              }, { once: true });
            }
            $('#btnClear').trigger('click');
          }
        })
        .fail(jq => {
          showToast('error', 'Error al registrar: ' + (jq.responseJSON ? jq.responseJSON.error : jq.statusText));
          $(this).prop('disabled', false);
        });
    }
  });

  function getPaymentMethodName(method) {
    const names = {
      'cash': 'Efectivo',
      'card': 'Tarjeta',
      'transfer': 'Transferencia',
      'mp': 'Mercado Pago',
      'check': 'Cheque'
    };
    return names[method] || method;
  }

  // Botones del modal de modo de registro
  $(document).on('click', '#btnModeNoInvoice', function () {
    // Prevenir doble clic
    if ($(this).prop('disabled')) return;
    $(this).prop('disabled', true);
    
    const modal = bootstrap.Modal.getInstance(document.getElementById('saleModeModal'));
    if (modal) modal.hide();
    doCreateSale();
    
    // Rehabilitar después de 5 segundos
    setTimeout(() => {
      $(this).prop('disabled', false);
    }, 5000);
  });

  $(document).on('click', '#btnModeInvoice', function () {
    // Prevenir doble clic
    if ($(this).prop('disabled')) return;
    $(this).prop('disabled', true);
    
    const modal = bootstrap.Modal.getInstance(document.getElementById('saleModeModal'));
    if (modal) modal.hide();
    doInvoiceSale();
    
    // Rehabilitar después de 5 segundos
    setTimeout(() => {
      $(this).prop('disabled', false);
    }, 5000);
  });

  // Botón del modal de impresión de ticket
  $(document).on('click', '#btnPrintTicket', function () {
    const modal = bootstrap.Modal.getInstance(document.getElementById('printTicketModal'));
    if (modal) modal.hide();
    if (lastSaleId) {
      const url = lastSaleIsBudget
        ? '/erp/budget/ticket/' + lastSaleId + '/'
        : '/erp/sale/ticket/' + lastSaleId + '/print/';
      window.open(url, '_blank');
    }
  });

  // Funcionalidad para cuenta corriente
  let clients = [];

  // Cargar clientes al abrir el modal
  $(document).on('show.bs.modal', '#employeeAccountModal', function () {
    loadClients();
    updateEmployeeAccountSummary();
  });

  function loadClients() {
    $.ajax({
      url: window.location.pathname,
      type: 'POST',
      data: {
        action: 'get_clients',
        csrfmiddlewaretoken: csrftoken()
      },
      success: function(response) {
        clients = response;
        const $select = $('#employeeSelect');
        $select.empty().append('<option value="">Seleccione un cliente...</option>');
        clients.forEach(cli => {
          $select.append(`<option value="${cli.id}">${cli.name}</option>`);
        });
      },
      error: function() {
        showToast('error', 'Error al cargar clientes');
      }
    });
  }

  // Alta rápida de cliente/titular desde el modal de cuenta corriente
  $(document).on('click', '#btnToggleNewClient', function () {
    $('#newClientInline').toggle();
    $('#newClientName').trigger('focus');
  });

  $(document).on('click', '#btnSaveNewClient', function () {
    const name = $('#newClientName').val().trim();
    if (!name) {
      showToast('warning', 'Ingrese el nombre del cliente');
      return;
    }
    const btn = $(this).prop('disabled', true);
    $.ajax({
      url: window.location.pathname,
      type: 'POST',
      data: {
        action: 'add_client',
        name: name,
        telefono: $('#newClientPhone').val().trim(),
        csrfmiddlewaretoken: csrftoken()
      },
      success: function (resp) {
        if (resp.error) {
          showToast('error', resp.error);
        } else {
          const $select = $('#employeeSelect');
          $select.append(`<option value="${resp.id}">${resp.name}</option>`);
          $select.val(String(resp.id));
          $('#newClientName').val('');
          $('#newClientPhone').val('');
          $('#newClientInline').hide();
          showToast('success', 'Cliente creado y seleccionado');
        }
      },
      error: function () {
        showToast('error', 'Error al crear el cliente');
      },
      complete: function () {
        btn.prop('disabled', false);
      }
    });
  });

  // Enter en el campo de nombre del nuevo cliente = crear
  $(document).on('keydown', '#newClientName, #newClientPhone', function (e) {
    if (e.key === 'Enter') {
      e.preventDefault();
      $('#btnSaveNewClient').trigger('click');
    }
  });

  function updateEmployeeAccountSummary() {
    const subtotal = items.reduce((sum, it) => sum + (it.subtotal || 0), 0);
    // Para empleados, el IVA es 0
    const iva = 0;
    const total = subtotal + iva;

    $('#empItems').text(items.length);
    $('#empSubtotal').text(fmt(subtotal));
    $('#empIva').text(fmt(iva));
    $('#empTotal').text(fmt(total));
  }

  // La función recalc ya fue modificada para incluir updateEmployeeAccountSummary()

  // Mostrar/ocultar sección de pago combinado en cuenta corriente
  $(document).on('change', '#employeeCombinedPayment', function() {
    const isChecked = $(this).is(':checked');
    $('#employeePaymentSection').toggle(isChecked);
    
    if (isChecked) {
      // Limpiar campos al mostrar
      $('#employeePaymentAmount').val('');
      $('#employeePaymentMethod').val('cash');
    }
  });

  // Botón de cuenta corriente de empleados
  $('#btnEmployeeAccount').on('click', function() {
    if (items.length === 0) {
      showToast('warning', 'Debe agregar productos antes de registrar una cuenta corriente');
      return;
    }
    
    const modal = new bootstrap.Modal(document.getElementById('employeeAccountModal'));
    modal.show();
  });

  // Botón para crear presupuesto (solo para usuarios Servidor Local)
  $('#btnCreateBudget').on('click', function() {
    console.log('[DEBUG] btnCreateBudget click, items.length=', items.length);
    if (items.length === 0) {
      showToast('warning', 'Debe agregar productos antes de crear un presupuesto');
      return;
    }
    
    const payMethod = $('#payMethod').val();
    // Si el método de pago es tarjeta, abrir modal de selección de tarjeta
    if (payMethod === 'card') {
      console.log('[DEBUG] Abriendo modal de tarjeta para presupuesto...');
      openCardPaymentModal();
      return;
    }
    // Si es pago combinado, abrir modal de pago combinado
    if (payMethod === 'combined') {
      openCombinedPaymentModal();
      return;
    }
    
    doCreateBudget();
  });

  // Botón para enviar presupuesto por WhatsApp
  $('#btnBudgetWhatsApp').on('click', function() {
    if (!window.budgetWhatsAppData) {
      showToast('error', 'Error: no hay datos del presupuesto');
      return;
    }
    const d = window.budgetWhatsAppData;
    let text = '*PRESUPUESTO*\n';
    if (window.ACTIVE_COMPANY_NAME) {
      text += '*' + window.ACTIVE_COMPANY_NAME + '*\n';
    }
    text += 'Cliente: ' + d.client_name + '\n';
    text += 'Fecha: ' + new Date().toLocaleDateString() + '\n';
    text += '\n*Detalle:*\n';
    d.items.forEach(function(item) {
      text += '• ' + item.name + ' x' + item.cant + ' - ' + fmt(item.pvp) + '\n';
    });
    text += '\n*Subtotal: ' + fmt(d.subtotal + (d.discountAmount || 0)) + '*\n';
    if (d.priceListName) {
      text += '*Lista: ' + d.priceListName + '*\n';
      if (d.discountAmount && d.discountAmount > 0.01) {
        text += '*Descuento: -' + fmt(d.discountAmount) + '*\n';
      }
    }
    if (d.discountAmount && d.discountAmount > 0.01) {
      text += '*Subtotal c/desc.: ' + fmt(d.subtotal) + '*\n';
    }
    if (d.planInfo) {
      // Limpiar el nombre del plan: quitar el multiplicador (ej: "(1,1400x)")
      const cleanPlanName = d.planInfo.name.replace(/\s*\([\d.,]+x\)\s*/g, '').trim();
      text += '*Plan: ' + cleanPlanName + '*\n';
      text += '*Total: ' + fmt(d.planInfo.total_with_surcharge) + '*\n';
      text += d.planInfo.installments + ' cuotas de ' + fmt(d.planInfo.installment_amount) + '\n';
    } else {
      text += '*Total: ' + fmt(d.total) + '*\n';
    }
    if (d.combinedPaymentData) {
      text += '\nPago combinado: ' + d.combinedPaymentData.description + '\n';
      text += '  - ' + fmt(d.combinedPaymentData.first_amount) + ' (' + d.combinedPaymentData.first_method + ')\n';
      text += '  - ' + fmt(d.combinedPaymentData.second_amount) + ' (' + d.combinedPaymentData.second_method + ')\n';
    }
    if (window.budgetPaymentLink) {
      text += '\nPagalo online con Mercado Pago:\n' + window.budgetPaymentLink + '\n';
    }
    if (d.notes) {
      text += '\nNotas: ' + d.notes + '\n';
    }
    var waText = encodeURIComponent(text);
    // 'whatsapp_web' reutiliza siempre la misma pestaña de WhatsApp Web
    var openWeb = function() {
      window.open('https://web.whatsapp.com/send?text=' + waText, 'whatsapp_web');
    };
    if (localStorage.getItem('pos_wa_prefer') === 'web') {
      // Ya se detectó que no hay app: ir directo a WhatsApp Web
      openWeb();
    } else {
      // Intentar abrir la app (whatsapp://); si no hay app instalada,
      // caer a WhatsApp Web y recordar la preferencia
      var appOpened = false;
      var markAppOpened = function() {
        appOpened = true;
        localStorage.setItem('pos_wa_prefer', 'app');
      };
      document.addEventListener('visibilitychange', markAppOpened);
      window.addEventListener('pagehide', markAppOpened);
      window.addEventListener('blur', markAppOpened);
      setTimeout(function() {
        document.removeEventListener('visibilitychange', markAppOpened);
        window.removeEventListener('pagehide', markAppOpened);
        window.removeEventListener('blur', markAppOpened);
        if (!appOpened) {
          localStorage.setItem('pos_wa_prefer', 'web');
          openWeb();
        }
      }, 1500);
      window.location.href = 'whatsapp://send?text=' + waText;
    }
  });

  // Botón para confirmar creación de presupuesto
  $('#btnConfirmBudget').on('click', function() {
    console.log('[DEBUG] btnConfirmBudget click, budgetPayload=', window.budgetPayload);
    if (!window.budgetPayload) {
      showToast('error', 'Error: no hay datos del presupuesto');
      return;
    }
    
    // Cerrar modal
    const modal = bootstrap.Modal.getInstance(document.getElementById('budgetConfirmModal'));
    modal.hide();
    
    // Enviar datos al backend
    console.log('[DEBUG] Enviando presupuesto al backend...');
    ajaxAction('create_sale', { action: 'create_sale', sale: JSON.stringify(window.budgetPayload), sale_token: window.budgetPayload.sale_token })
      .done(resp => {
        console.log('[DEBUG] Respuesta del backend:', resp);
        if (resp && resp.id) {
          lastSaleId = resp.id;
          lastSaleIsBudget = true;  // Marcar que es presupuesto
          flashSummary();
          showToast('success', 'Presupuesto creado correctamente. ID: ' + resp.id);

          // Limpiar campos
          $('#budgetNotes').val('');
          $('#btnClear').trigger('click');
          window.budgetPayload = null;
          window.budgetPaymentLink = null;

          const finishBudget = function() {
            // Flujo sin link: modal de impresión + recarga
            const modalEl = document.getElementById('printTicketModal');
            if (modalEl) {
              bootstrap.Modal.getOrCreateInstance(modalEl).show();
            }
            setTimeout(() => { window.location.reload(); }, 1000);
          };

          // Intentar generar link de pago MP para el presupuesto
          $.ajax({
            url: '/erp/budget/payment-link/' + resp.id + '/',
            type: 'POST',
            dataType: 'json',
          }).done(d => {
            if (d && d.success && d.url) {
              window.budgetPaymentLink = d.url;
              $('#budgetPayLinkUrl').val(d.url);
              const payModal = bootstrap.Modal.getOrCreateInstance(document.getElementById('budgetPayModal'));
              payModal.show();
            } else {
              finishBudget();
            }
          }).fail(() => finishBudget());
        }
      })
      .fail(jq => {
        console.error('[DEBUG] Error AJAX presupuesto:', jq.responseText, jq.status, jq.statusText);
        showToast('error', 'Error al crear presupuesto: ' + (jq.responseJSON ? jq.responseJSON.error : jq.statusText));
      });
  });

  // Modal post-creacion: link de pago MP del presupuesto
  $('#btnBudgetPayCopy').on('click', function() {
    const url = $('#budgetPayLinkUrl').val();
    if (!url) return;
    if (navigator.clipboard) {
      navigator.clipboard.writeText(url);
    } else {
      $('#budgetPayLinkUrl').select();
      document.execCommand('copy');
    }
    const btn = $(this);
    btn.html('<i class="fas fa-check"></i>');
    setTimeout(() => btn.html('<i class="fas fa-copy"></i>'), 1500);
  });

  $('#btnBudgetPayWA').on('click', function() {
    $('#btnBudgetWhatsApp').trigger('click');
  });

  $('#btnBudgetPayPrint').on('click', function() {
    const payEl = document.getElementById('budgetPayModal');
    $(payEl).data('gotoPrint', true);
    bootstrap.Modal.getInstance(payEl).hide();
    const printEl = document.getElementById('printTicketModal');
    $(printEl).one('hidden.bs.modal', () => window.location.reload());
    bootstrap.Modal.getOrCreateInstance(printEl).show();
  });

  $('#budgetPayModal').on('hidden.bs.modal', function() {
    if (!$(this).data('gotoPrint')) {
      window.location.reload();
    }
  });

  // Botón para agregar nuevo empleado (desactivado, ahora se usan clientes)
  // $('#btnAddEmployee').on('click', function() { ... });

  // Guardar nuevo empleado (desactivado)
  /*
  $('#btnSaveEmployee').on('click', function() {
    const name = $('#newEmployeeName').val().trim();
    const email = $('#newEmployeeEmail').val().trim();

    if (!name) {
      showToast('warning', 'Debe ingresar el nombre del empleado');
      return;
    }

    // Prevenir doble clic
    if ($(this).prop('disabled')) return;
    $(this).prop('disabled', true);

    $.ajax({
      url: window.location.pathname,
      type: 'POST',
      data: {
        action: 'add_employee',
        name: name,
        email: email,
        csrfmiddlewaretoken: csrftoken()
      },
      success: function(response) {
        if (response.error) {
          showToast('error', response.error);
        } else {
          showToast('success', 'Empleado agregado correctamente');
          
          // Cerrar modal de agregar empleado
          const addModal = bootstrap.Modal.getInstance(document.getElementById('addEmployeeModal'));
          if (addModal) addModal.hide();
          
          // Limpiar formulario
          $('#newEmployeeName').val('');
          $('#newEmployeeEmail').val('');
          
          // Recargar lista de empleados
          loadEmployees();
          
          // Seleccionar automáticamente el nuevo empleado
          setTimeout(() => {
            $('#employeeSelect').val(response.id);
          }, 500);
        }
      },
      error: function(jq) {
        showToast('error', 'Error al agregar empleado: ' + (jq.responseJSON ? jq.responseJSON.error : jq.statusText));
      },
      complete: function() {
        $('#btnSaveEmployee').prop('disabled', false);
      }
    });
  });

*/

  // Confirmar peso de producto
  $(document).on('click', '#btnConfirmWeight', function() {
    const weight = parseFloat($('#weightInput').val() || 0);
    
    if (weight <= 0) {
      showToast('error', 'Debe ingresar un peso válido');
      return;
    }
    
    if (pendingWeightProduct) {
      addOrInc(pendingWeightProduct, weight);
      pendingWeightProduct = null;
      
      // Cerrar modal
      const modal = bootstrap.Modal.getInstance(document.getElementById('weightModal'));
      modal.hide();
      
      // Limpiar input
      $('#weightInput').val('');
      
      // Enfocar input principal
      $input.focus();
    }
  });

  // Permitir Enter en el input de peso
  $(document).on('keydown', '#weightInput', function(e) {
    if (e.key === 'Enter') {
      e.preventDefault();
      $('#btnConfirmWeight').click();
    }
  });

  // Confirmar cuenta corriente
  $(document).on('click', '#btnConfirmEmployeeAccount', function() {
    const clientId = $('#employeeSelect').val();
    const notes = $('#employeeNotes').val();
    const isCombinedPayment = $('#employeeCombinedPayment').is(':checked');

    if (!clientId) {
      showToast('warning', 'Debe seleccionar un cliente');
      return;
    }

    if (items.length === 0) {
      showToast('warning', 'Debe agregar productos antes de registrar una cuenta corriente');
      return;
    }

    // Validar pago combinado si está activado
    if (isCombinedPayment) {
      const paymentAmount = parseFloat($('#employeePaymentAmount').val()) || 0;
      const paymentMethod = $('#employeePaymentMethod').val();

      if (paymentAmount <= 0) {
        showToast('warning', 'Debe ingresar un monto de pago válido');
        return;
      }

      const subtotal = items.reduce((sum, it) => sum + (it.subtotal || 0), 0);
      if (paymentAmount > subtotal) {
        showToast('warning', 'El monto de pago no puede ser mayor al total');
        return;
      }
    }

    // Prevenir doble clic
    if ($(this).prop('disabled')) return;
    $(this).prop('disabled', true);

    const subtotal = items.reduce((sum, it) => sum + (it.subtotal || 0), 0);
    // Para clientes en cuenta corriente, el IVA es 0
    const iva = 0;
    const total = subtotal + iva;

    const saleData = {
      client_id: clientId,
      notes: notes,
      items: items.map(it => ({
        id: it.id,
        cant: it.cant,
        price: it.price,
        subtotal: it.subtotal
      })),
      subtotal: subtotal,
      iva: iva,
      total: total
    };

    // Agregar detalles de pago combinado si está activado
    if (isCombinedPayment) {
      const paymentAmount = parseFloat($('#employeePaymentAmount').val()) || 0;
      const paymentMethod = $('#employeePaymentMethod').val();

      saleData.payment_details = {
        method: paymentMethod,
        amount: paymentAmount,
        description: getPaymentMethodName(paymentMethod)
      };
    }

    // Generar token único para esta venta
    const saleToken = 'emp_' + Date.now() + '_' + Math.random().toString(36).substr(2, 9);

    $.ajax({
      url: window.location.pathname,
      type: 'POST',
      data: {
        action: 'create_employee_account_sale',
        sale: JSON.stringify(saleData),
        sale_token: saleToken,
        csrfmiddlewaretoken: csrftoken()
      },
      success: function(response) {
        if (response.error) {
          showToast('error', response.error);
        } else {
          showToast('success', response.message || 'Cuenta corriente registrada correctamente');
          clearItems();
          const modal = bootstrap.Modal.getInstance(document.getElementById('employeeAccountModal'));
          if (modal) modal.hide();
          $('#employeeSelect').val('');
          $('#employeeNotes').val('');
          $('#employeeCombinedPayment').prop('checked', false);
          $('#employeePaymentSection').hide();
          $('#employeePaymentAmount').val('');
          flashSummary();
        }
      },
      error: function(jq) {
        showToast('error', 'Error al registrar cuenta corriente: ' + (jq.responseJSON ? jq.responseJSON.error : jq.statusText));
      },
      complete: function() {
        $('#btnConfirmEmployeeAccount').prop('disabled', false);
      }
    });
  });

  // Atajo de teclado F3 para cuenta corriente
  $(document).on('keydown', function(e) {
    if (e.key === 'F3') {
      e.preventDefault();
      $('#btnEmployeeAccount').click();
    }
  });

  // Anular venta desde el POS sin salir de la pagina
  $(document).on('click', '.btn-anular-venta', function(e) {
    e.preventDefault();
    const saleId = $(this).data('sale-id');
    const saleInfo = $(this).data('sale-info');
    const $btn = $(this);

    if (!confirm('¿Anular la venta?\n\n' + saleInfo)) {
      return;
    }

    const volvio = confirm(
      '¿La mercadería volvió al depósito/heladera?\n\n' +
      'ACEPTAR = SÍ volvió (sigue acá o la voy a recargar como venta nueva) → el stock regresa al inventario\n\n' +
      'CANCELAR = NO volvió (ya se entregó al cliente) → el stock queda descontado'
    );

    $btn.prop('disabled', true).find('i').removeClass('fa-ban').addClass('fa-spinner fa-spin');

    $.ajax({
      url: '/erp/sale/delete/' + saleId + '/',
      type: 'POST',
      data: { csrfmiddlewaretoken: csrftoken(), restore_stock: volvio ? 'yes' : 'no' },
      success: function(resp) {
        if (resp.error) {
          showToast('error', 'Error al anular: ' + resp.error);
          $btn.prop('disabled', false).find('i').removeClass('fa-spinner fa-spin').addClass('fa-ban');
        } else {
          showToast('success', 'Venta anulada correctamente');
          $btn.closest('tr').fadeOut(400, function() { $(this).remove(); });
        }
      },
      error: function(jq) {
        showToast('error', 'Error al anular venta: ' + (jq.responseJSON ? jq.responseJSON.error : jq.statusText));
        $btn.prop('disabled', false).find('i').removeClass('fa-spinner fa-spin').addClass('fa-ban');
      }
    });
  });

  // Exponer función global para ver detalle de venta
  window.viewSaleDetail = function(saleId) {
    ajaxAction('get_sale_detail', { sale_id: saleId })
      .done(function(res) {
        if (res.error) {
          showToast('error', res.error);
          return;
        }
        $('#detailDate').text(res.date);
        $('#detailClient').text(res.client);
        $('#detailPayment').text(res.payment_method);
        $('#detailTotal').text(fmt(res.total));
        $('#detailSubtotal').text(fmt(res.subtotal));
        $('#detailIva').text(fmt(res.iva));
        $('#detailTotalFoot').text(fmt(res.total));
        var body = '';
        res.items.forEach(function(item) {
          body += '<tr><td>' + item.product + '</td>';
          body += '<td class="text-center">' + item.quantity + '</td>';
          body += '<td class="text-end">' + fmt(item.price) + '</td>';
          body += '<td class="text-end">' + fmt(item.subtotal) + '</td></tr>';
        });
        $('#detailItemsBody').html(body);
        var modal = new bootstrap.Modal(document.getElementById('saleDetailModal'));
        modal.show();
      })
      .fail(function() {
        showToast('error', 'No se pudo obtener el detalle de la venta');
      });
  };

  // Inicializar
  recalc();
  $input.focus();

  // === Atajos de teclado: Doble Enter = Confirmar, Esc = Cerrar ===

  // Mapa de modales a su botón primario de confirmación
  const modalConfirmButtons = {
    'genericProductModal': 'btnGenericProductSave',
    'saleModeModal': 'btnModeInvoice',
    'printTicketModal': 'btnPrintTicket',
    'combinedPaymentModal': 'btnCombinedPaymentStep2',
    'combinedPaymentStep2Modal': 'btnCombinedPaymentConfirm',
    'employeeAccountModal': 'btnConfirmEmployeeAccount',
    'addEmployeeModal': 'btnSaveEmployee',
    'cardPaymentModal': 'btnConfirmCardPayment',
  };

  let lastEnterTime = 0;
  const DOUBLE_ENTER_DELAY = 400; // ms entre enters

  $(document).on('keydown', function(e) {
    // === Esc: cerrar modal visible ===
    if (e.key === 'Escape') {
      for (const [modalId, _] of Object.entries(modalConfirmButtons)) {
        const modalEl = document.getElementById(modalId);
        if (modalEl && modalEl.classList.contains('show')) {
          e.preventDefault();
          const modal = bootstrap.Modal.getInstance(modalEl);
          if (modal) modal.hide();
          return;
        }
      }
      return;
    }

    // === Doble Enter: confirmar ===
    if (e.key === 'Enter') {
      const now = Date.now();
      const isDouble = (now - lastEnterTime) < DOUBLE_ENTER_DELAY;
      lastEnterTime = now;

      if (!isDouble) return;

      // Reset para que no se dispare nuevamente
      lastEnterTime = 0;

      // Si hay un modal visible, clickear su botón de confirmación
      for (const [modalId, btnId] of Object.entries(modalConfirmButtons)) {
        const modalEl = document.getElementById(modalId);
        if (modalEl && modalEl.classList.contains('show')) {
          e.preventDefault();
          const btn = document.getElementById(btnId);
          if (btn && !btn.disabled) {
            btn.click();
          }
          return;
        }
      }

      // Si no hay modal visible, clickear el botón principal de venta
      const btnCheckout = document.getElementById('btnCheckout');
      const btnBudget = document.getElementById('btnCreateBudget');
      if (btnCheckout && !btnCheckout.disabled) {
        e.preventDefault();
        btnCheckout.click();
      } else if (btnBudget && !btnBudget.disabled) {
        e.preventDefault();
        btnBudget.click();
      }
    }
  });

  // --- Ajuste de redondeo del total ---
  function updateRoundingPreview() {
    const newTotal = parseFloat($('#roundingNewTotal').val());
    const el = $('#roundingPreview');
    if (isNaN(newTotal) || newTotal <= 0) {
      el.text('');
      return;
    }
    const diff = newTotal - lastBaseTotal;
    if (Math.abs(diff) < 0.005) {
      el.text('Sin ajuste.');
    } else if (diff < 0) {
      el.text('Ajuste: ' + fmt(diff) + ' (a favor del cliente)');
    } else {
      el.text('Ajuste: +' + fmt(diff) + ' (a favor del vendedor)');
    }
  }

  $(document).on('click', '#btnRounding', function () {
    if (!items.length) {
      showToast('info', 'Agregue productos antes de ajustar el total.');
      return;
    }
    $('#roundingBaseTotal').text(fmt(lastBaseTotal));
    $('#roundingNewTotal').val((lastBaseTotal + roundingAdj).toFixed(2));

    // Chips de redondeo a $100, $500 y $1.000 (abajo y arriba)
    const chips = [];
    [100, 500, 1000].forEach(step => {
      const down = Math.floor((lastBaseTotal - 0.001) / step) * step;
      const up = Math.ceil((lastBaseTotal + 0.001) / step) * step;
      if (down < lastBaseTotal) chips.push({ label: '↓ ' + fmt(down), val: down, cls: 'btn-outline-danger' });
      if (up > lastBaseTotal) chips.push({ label: '↑ ' + fmt(up), val: up, cls: 'btn-outline-success' });
    });
    const $chips = $('#roundingChips').empty();
    chips.forEach(c => {
      $('<button type="button">')
        .addClass('btn btn-sm ' + c.cls)
        .text(c.label)
        .on('click', () => { $('#roundingNewTotal').val(c.val.toFixed(2)); updateRoundingPreview(); })
        .appendTo($chips);
    });

    updateRoundingPreview();
    new bootstrap.Modal(document.getElementById('roundingModal')).show();
  });

  $(document).on('input', '#roundingNewTotal', updateRoundingPreview);

  $(document).on('click', '#btnRoundingApply', function () {
    const newTotal = parseFloat($('#roundingNewTotal').val());
    if (isNaN(newTotal) || newTotal <= 0) {
      showToast('error', 'Ingrese un total válido.');
      return;
    }
    roundingBase = lastBaseTotal;
    roundingAdj = Math.round((newTotal - lastBaseTotal) * 100) / 100;
    recalc();
    calculateChange();
    bootstrap.Modal.getInstance(document.getElementById('roundingModal')).hide();
  });

  $(document).on('click', '#btnRoundingClear', function () {
    roundingAdj = 0;
    roundingBase = null;
    recalc();
    calculateChange();
    bootstrap.Modal.getInstance(document.getElementById('roundingModal')).hide();
  });

  // ================== Cobro con QR dinamico de Mercado Pago ==================
  let mpQrPoll = null;
  let mpQrOrderId = null;

  function stopMpQrPolling() {
    if (mpQrPoll) { clearInterval(mpQrPoll); mpQrPoll = null; }
  }

  function openMpQrModal() {
    const total = Math.round((lastBaseTotal + roundingAdj) * 100) / 100;
    $('#mpQrTotal').text(fmt(total));
    $('#mpQrLoading').show();
    $('#mpQrImageWrap').hide();
    $('#mpQrError').hide();
    $('#mpQrStatus').text('');
    mpQrOrderId = null;

    const modal = new bootstrap.Modal(document.getElementById('mpQrModal'));
    modal.show();

    const fd = new FormData();
    fd.append('total', total.toFixed(2));
    fetch('/erp/mp/qr/create/', {
      method: 'POST',
      headers: { 'X-CSRFToken': csrftoken() },
      body: fd,
    })
      .then(r => r.json())
      .then(data => {
        $('#mpQrLoading').hide();
        if (data.error) {
          if (data.not_configured) {
            // MP sin credenciales: registrar el cobro manualmente como siempre
            const inst = bootstrap.Modal.getInstance(document.getElementById('mpQrModal'));
            if (inst) inst.hide();
            showToast('info', 'MP sin credenciales: se registra el cobro manualmente.');
            proceedToSaleMode();
            return;
          }
          $('#mpQrError').text(data.error).show();
          return;
        }
        mpQrOrderId = data.order_id;
        if (data.qr_png) {
          $('#mpQrImage').attr('src', data.qr_png);
          $('#mpQrImageWrap').show();
        }
        $('#mpQrStatus').text('Esperando pago...');
        mpQrPoll = setInterval(() => pollMpQr(modal), 4000);
        // Red de seguridad: autocalcelar cuando expira la orden
        setTimeout(() => { if (mpQrPoll) cancelMpQr(true); }, (data.expires_minutes || 15) * 60000);
      })
      .catch(() => {
        $('#mpQrLoading').hide();
        $('#mpQrError').text('Error de conexion con el servidor').show();
      });
  }

  function pollMpQr(modal) {
    if (!mpQrOrderId) { stopMpQrPolling(); return; }
    fetch('/erp/mp/qr/' + mpQrOrderId + '/status/')
      .then(r => r.json())
      .then(data => {
        if (data.status === 'paid') {
          stopMpQrPolling();
          window.mpQrOrderId = mpQrOrderId;
          $('#mpQrStatus').html('<span class="text-success fw-bold">Pago recibido</span>');
          setTimeout(() => {
            modal.hide();
            showToast('success', 'Pago de Mercado Pago confirmado');
            proceedToSaleMode();
          }, 800);
        } else if (data.status === 'expired' || data.status === 'cancelled') {
          stopMpQrPolling();
          $('#mpQrStatus').text('El QR expiró o fue cancelado. Genere uno nuevo.');
          $('#mpQrImageWrap').hide();
        }
      })
      .catch(() => {});
  }

  function proceedToSaleMode() {
    const modeEl = document.getElementById('saleModeModal');
    if (modeEl) { new bootstrap.Modal(modeEl).show(); } else { doCreateSale(); }
  }

  function cancelMpQr(silent) {
    stopMpQrPolling();
    if (mpQrOrderId) {
      fetch('/erp/mp/qr/' + mpQrOrderId + '/cancel/', {
        method: 'POST',
        headers: { 'X-CSRFToken': csrftoken() },
        body: new FormData(),
      }).catch(() => {});
      mpQrOrderId = null;
    }
    if (!silent) {
      const inst = bootstrap.Modal.getInstance(document.getElementById('mpQrModal'));
      if (inst) inst.hide();
    }
  }

  $(document).on('click', '#btnMpQrCancel', function () { cancelMpQr(false); });
  $(document).on('click', '#btnMpQrManual', function () {
    // Registrar el cobro MP manualmente (sin QR): cancela la orden si existe
    cancelMpQr(true);
    const inst = bootstrap.Modal.getInstance(document.getElementById('mpQrModal'));
    if (inst) inst.hide();
    proceedToSaleMode();
  });
  $('#mpQrModal').on('hidden.bs.modal', stopMpQrPolling);
})();