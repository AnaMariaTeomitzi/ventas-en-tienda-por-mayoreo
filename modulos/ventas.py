import streamlit as st
import pandas as pd
from datetime import datetime
import zoneinfo
import streamlit.components.v1 as components
from .base_datos import (
    obtener_clientes_recurrentes_lista,
    guardar_venta_db,
    obtener_historial_ventas,
    conectar_db,
    guardar_carrito_temporal,
    cargar_carrito_temporal,
    limpiar_carrito_temporal,
)


def _normalizar_columna_ticket(df):
    """Devuelve el nombre real de la columna de folio aunque tenga mayúsculas o espacios distintos."""
    if df is None or df.empty:
        return None
    for col in df.columns:
        c_norm = str(col).strip().lower().replace(" ", "_")
        if c_norm in ("numero_ticket", "folio", "ticket", "no_ticket", "num_ticket"):
            return col
    return None


def _cargar_clientes_y_estadisticas():
    """
    Construye una lista unificada de todos los clientes (recurrentes + historial de ventas + recién agregados)
    con su conteo de visitas (tickets distintos) y total facturado.
    """
    stats = {}  # {nombre_normalizado: {"Cliente": str, "Visitas": int, "Total_Facturado": float, "Tickets": set()}}

    def _asegurar_cliente(nombre_raw):
        nombre = str(nombre_raw).strip()
        if not nombre or nombre.lower() in ("nan", "none"):
            return None
        clave = nombre.lower()
        if clave not in stats:
            stats[clave] = {
                "Cliente": nombre,
                "Visitas": 0,
                "Total_Facturado": 0.0,
                "Tickets": set(),
            }
        return clave

    # 1. Clientes recurrentes existentes
    try:
        for c in obtener_clientes_recurrentes_lista() or []:
            _asegurar_cliente(c)
    except Exception:
        pass

    # 2. Clientes agregados manualmente en esta sesión
    for c in st.session_state.get("clientes_nuevos_sesion", []):
        _asegurar_cliente(c)

    # 3. Calcular visitas (tickets únicos) y facturación desde el historial de ventas
    try:
        df_hist = obtener_historial_ventas()
        if df_hist is not None and not df_hist.empty and "Cliente" in df_hist.columns:
            col_tk = _normalizar_columna_ticket(df_hist)
            for idx, row in df_hist.iterrows():
                clave = _asegurar_cliente(row.get("Cliente", ""))
                if not clave:
                    continue
                total_v = float(pd.to_numeric(row.get("Total_Venta", 0.0), errors="coerce") or 0.0)
                stats[clave]["Total_Facturado"] += total_v
                folio = str(row.get(col_tk, f"row_{idx}")).strip() if col_tk else f"row_{idx}"
                stats[clave]["Tickets"].add(folio)
    except Exception:
        pass

    # 4. Sumar ventas recientes guardadas en la sesión actual (por si la BD tarda en refrescar)
    for tk_folio, tk_obj in st.session_state.get("ventas_sesion_recientes", {}).items():
        clave = _asegurar_cliente(tk_obj.get("cliente", ""))
        if clave and str(tk_folio).strip() not in stats[clave]["Tickets"]:
            stats[clave]["Tickets"].add(str(tk_folio).strip())
            stats[clave]["Total_Facturado"] += float(tk_obj.get("total", 0.0))

    # Construir DataFrame ordenado por facturación
    filas = []
    for data in stats.values():
        visitas = len(data["Tickets"])
        filas.append({
            "Cliente": data["Cliente"],
            "Visitas": visitas,
            "Total_Facturado": float(data["Total_Facturado"]),
            "Tipo": "⭐ Recurrente" if visitas >= 3 else "👤 Cliente",
        })

    if not filas:
        return pd.DataFrame(columns=["Cliente", "Visitas", "Total_Facturado", "Tipo"])

    df_stats = pd.DataFrame(filas)
    df_stats = df_stats.sort_values(by=["Total_Facturado", "Visitas"], ascending=[False, False]).reset_index(drop=True)
    return df_stats


def _guardar_cliente_en_bd_si_existe(nombre_cliente):
    """Intenta registrar un nuevo cliente en la tabla clientes si existe en SQLite/Turso."""
    nombre_limpio = str(nombre_cliente).strip()
    if not nombre_limpio or nombre_limpio.lower() == "público general":
        return

    if "clientes_nuevos_sesion" not in st.session_state:
        st.session_state.clientes_nuevos_sesion = []
    if nombre_limpio not in st.session_state.clientes_nuevos_sesion:
        st.session_state.clientes_nuevos_sesion.append(nombre_limpio)

    try:
        tipo, conn = conectar_db()
        if tipo == "turso":
            conn.execute(
                "INSERT OR IGNORE INTO clientes (Nombre) VALUES (?);",
                (nombre_limpio,)
            )
        else:
            cur = conn.cursor()
            cur.execute(
                "INSERT OR IGNORE INTO clientes (Nombre) VALUES (?);",
                (nombre_limpio,)
            )
            conn.commit()
    except Exception:
        pass


def obtener_siguiente_folio(anio_actual):
    """Determina el próximo consecutivo real revisando BD/CSV y la sesión."""
    consecutivos = []
    prefijo_anio = f"TCK-{anio_actual}-"

    try:
        df_hist = obtener_historial_ventas()
        col_tk = _normalizar_columna_ticket(df_hist)
        if col_tk is not None:
            for t in df_hist[col_tk].dropna().astype(str):
                t_limpio = t.strip().upper()
                if t_limpio.startswith(prefijo_anio):
                    partes = t_limpio.split("-")
                    if len(partes) >= 3 and partes[2].isdigit():
                        consecutivos.append(int(partes[2]))
    except Exception:
        pass

    if not consecutivos:
        try:
            tipo, conn = conectar_db()
            if tipo == "turso":
                rs = conn.execute(
                    "SELECT Numero_Ticket FROM registro_ventas WHERE Numero_Ticket LIKE ?;",
                    (f"{prefijo_anio}%",)
                )
                for row in rs.rows:
                    t_limpio = str(row[0]).strip().upper()
                    partes = t_limpio.split("-")
                    if len(partes) >= 3 and partes[2].isdigit():
                        consecutivos.append(int(partes[2]))
            else:
                cur = conn.cursor()
                cur.execute(
                    "SELECT Numero_Ticket FROM registro_ventas WHERE Numero_Ticket LIKE ?;",
                    (f"{prefijo_anio}%",)
                )
                for row in cur.fetchall():
                    t_limpio = str(row[0]).strip().upper()
                    partes = t_limpio.split("-")
                    if len(partes) >= 3 and partes[2].isdigit():
                        consecutivos.append(int(partes[2]))
        except Exception:
            pass

    for tk_mem in st.session_state.get("ventas_sesion_recientes", {}).keys():
        t_limpio = str(tk_mem).strip().upper()
        if t_limpio.startswith(prefijo_anio):
            partes = t_limpio.split("-")
            if len(partes) >= 3 and partes[2].isdigit():
                consecutivos.append(int(partes[2]))

    return (max(consecutivos) + 1) if consecutivos else 1


def construir_ticket_desde_historial(folio_buscar):
    """Busca un folio primero en sesión reciente y luego en la BD/CSV."""
    folio_limpio = str(folio_buscar).strip()
    if not folio_limpio:
        return None

    recientes = st.session_state.get("ventas_sesion_recientes", {})
    for k, v in recientes.items():
        if str(k).strip().lower() == folio_limpio.lower():
            copia = dict(v)
            copia["es_reimpresion"] = True
            return copia

    df_hist = obtener_historial_ventas()
    col_tk = _normalizar_columna_ticket(df_hist)
    df_tck = pd.DataFrame()

    if col_tk is not None:
        df_tck = df_hist[df_hist[col_tk].astype(str).str.strip().str.lower() == folio_limpio.lower()].copy()

    if df_tck.empty:
        try:
            tipo, conn = conectar_db()
            if tipo == "turso":
                rs = conn.execute(
                    "SELECT * FROM registro_ventas WHERE TRIM(LOWER(Numero_Ticket)) = TRIM(LOWER(?));",
                    (folio_limpio,)
                )
                if rs.rows:
                    cols = rs.columns if hasattr(rs, "columns") else []
                    df_tck = pd.DataFrame(rs.rows, columns=cols)
            else:
                df_tck = pd.read_sql(
                    "SELECT * FROM registro_ventas WHERE TRIM(LOWER(Numero_Ticket)) = TRIM(LOWER(?));",
                    conn,
                    params=(folio_limpio,)
                )
        except Exception:
            pass

    if df_tck.empty:
        return None

    primera = df_tck.iloc[0]
    items_reconstruidos = []
    total_calculado = 0.0

    for _, row in df_tck.iterrows():
        cant = float(pd.to_numeric(row.get("Cantidad", 1), errors="coerce") or 1)
        tot_linea = float(pd.to_numeric(row.get("Total_Venta", 0.0), errors="coerce") or 0.0)
        p_unit_raw = pd.to_numeric(row.get("Precio_Unitario", None), errors="coerce")
        if pd.isna(p_unit_raw) or float(p_unit_raw) == 0.0:
            p_unit = (tot_linea / cant) if cant > 0 else tot_linea
        else:
            p_unit = float(p_unit_raw)

        total_calculado += tot_linea
        items_reconstruidos.append({
            "SKU": str(row.get("SKU", "")),
            "Producto": str(row.get("Producto", "Artículo")),
            "Precio_Unitario": float(p_unit),
            "Cantidad": float(cant),
            "Total_Venta": float(tot_linea),
        })

    monto_rec = pd.to_numeric(primera.get("Monto_Recibido", total_calculado), errors="coerce")
    if pd.isna(monto_rec):
        monto_rec = total_calculado

    cambio_val = pd.to_numeric(primera.get("Cambio", 0.0), errors="coerce")
    if pd.isna(cambio_val):
        cambio_val = 0.0

    return {
        "tipo_operacion": str(primera.get("Tipo_Operacion", "🛒 Venta Confirmada")),
        "numero_ticket": str(primera.get("Numero_Ticket", folio_limpio)),
        "cliente": str(primera.get("Cliente", "Público General")),
        "sucursal": str(primera.get("Sucursal", "Textiles Anita María")),
        "atendido_por": str(primera.get("Atendido_Por", "Mostrador")),
        "fecha": str(primera.get("Fecha_Hora", primera.get("Fecha", ""))),
        "items": items_reconstruidos,
        "total": float(total_calculado),
        "metodo_pago": str(primera.get("Metodo_Pago", "N/A")),
        "monto_recibido": float(monto_rec),
        "cambio": float(cambio_val),
        "referencia": str(primera.get("Referencia", "")),
        "es_reimpresion": True,
    }


def renderizar_ticket_bluetooth_mtp2(t, usuario_fallback="Mostrador", key_suffix="principal"):
    """Renderiza vista previa del ticket con piezas/unitario y botón de impresión Bluetooth MTP-2."""
    lineas_js = ""
    items_html_list = []
    total_piezas = 0.0

    for itm in t["items"]:
        prod_raw = str(itm.get("Producto", "Artículo"))
        prod_clean = prod_raw.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ").replace("\r", "")

        cant = float(itm.get("Cantidad", 1))
        tot_venta = float(itm.get("Total_Venta", 0.0))
        p_unit = float(itm.get("Precio_Unitario", (tot_venta / cant) if cant > 0 else tot_venta))

        total_piezas += cant
        cant_fmt = f"{int(cant)}" if cant.is_integer() else f"{cant:.2f}"

        lineas_js += f'escpos += "{prod_clean}\\n";\n'
        lineas_js += f'escpos += "  {cant_fmt} x ${p_unit:,.2f} = ${tot_venta:,.2f}\\n";\n'

        items_html_list.append(
            f"{prod_raw}<br>&nbsp;&nbsp;Cant: {cant_fmt} x ${p_unit:,.2f} | Total: <b>${tot_venta:,.2f}</b>"
        )

    piezas_fmt = f"{int(total_piezas)}" if total_piezas.is_integer() else f"{total_piezas:.2f}"

    def _limpiar_js(val):
        return str(val).replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ").replace("\r", "")

    sucursal_str = _limpiar_js(t.get("sucursal", "Textiles Anita María"))
    atendido_str = _limpiar_js(t.get("atendido_por", usuario_fallback))
    fecha_str = _limpiar_js(t.get("fecha", ""))
    cliente_str = _limpiar_js(t.get("cliente", "Público General"))
    num_ticket_str = _limpiar_js(t.get("numero_ticket", "")).strip()
    total_str = f"${float(t.get('total', 0.0)):,.2f}"
    tipo_op_str = _limpiar_js(t.get("tipo_operacion", "VENTA"))
    metodo_pago_str = _limpiar_js(t.get("metodo_pago", "N/A"))
    monto_recibido_val = float(t.get("monto_recibido", t.get("total", 0.0)))
    cambio_val = float(t.get("cambio", 0.0))
    es_reimpresion = bool(t.get("es_reimpresion", False))

    banner_reimp_html = (
        "<div style='text-align: center; font-size: 11px; font-weight: bold; color: #b71c1c;'>*** REIMPRESIÓN ***</div>"
        if es_reimpresion else ""
    )
    banner_reimp_escpos = 'escpos += "*** REIMPRESION ***\\n";\n' if es_reimpresion else ""

    pago_info_html = ""
    pago_info_escpos = ""
    if "Venta" in tipo_op_str or "VENTA" in tipo_op_str.upper():
        pago_info_html += f"Método: {metodo_pago_str}<br>"
        pago_info_escpos += f'escpos += "Metodo: {metodo_pago_str}\\n";\n'
        if "Efectivo" in metodo_pago_str:
            pago_info_html += f"Recibido: ${monto_recibido_val:,.2f}<br>Cambio: ${cambio_val:,.2f}<br>"
            pago_info_escpos += f'escpos += "Recibido: ${monto_recibido_val:,.2f}\\n";\n'
            pago_info_escpos += f'escpos += "Cambio: ${cambio_val:,.2f}\\n";\n'

    ticket_linea_html = (
        f"<div style='text-align: center; font-size: 12px; font-weight: bold; margin: 4px 0;'>Folio: {num_ticket_str}</div>"
        if num_ticket_str else ""
    )
    ticket_linea_escpos = f'escpos += "Folio: {num_ticket_str}\\n";\n' if num_ticket_str else ""

    items_html = "<br>".join(items_html_list)
    fn_name = f"imprimirVentaMTP2_{key_suffix}"
    status_id = f"estado_vta_mtp_{key_suffix}"

    bluetooth_vta_html = f"""
    <div style="background: #f9f9f9; padding: 15px; border-radius: 8px; border: 1px solid #ddd; max-width: 340px; margin: 0 auto; font-family: 'Courier New', monospace;">
        <div style="text-align: center; font-weight: bold; font-size: 14px;">TEXTILES CONCEPCION</div>
        <div style="text-align: center; font-size: 11px; font-weight: bold;">*** {tipo_op_str.upper()} ***</div>
        {banner_reimp_html}
        {ticket_linea_html}
        <div style="border-top: 1px dashed #000; margin: 6px 0;"></div>
        <div style="text-align: center; font-size: 11px;">Sucursal: {sucursal_str}</div>
        <div style="text-align: center; font-size: 11px;">Atendió: {atendido_str}</div>
        <div style="text-align: center; font-size: 11px;">{fecha_str}</div>
        <div style="border-top: 1px dashed #000; margin: 6px 0;"></div>
        <div style="font-size: 11px;">Cliente: {cliente_str}</div>
        <div style="border-top: 1px dashed #000; margin: 6px 0;"></div>
        <div style="font-size: 11px;">{items_html}</div>
        <div style="border-top: 1px dashed #000; margin: 6px 0;"></div>
        <div style="font-size: 11px; font-weight: bold;">Total de piezas: {piezas_fmt}</div>
        <div style="font-size: 11px;">{pago_info_html}</div>
        <div style="border-top: 1px dashed #000; margin: 6px 0;"></div>
        <div style="text-align: right; font-weight: bold; font-size: 13px;">TOTAL: {total_str}</div>
        <div style="border-top: 1px dashed #000; margin: 6px 0;"></div>
        <div style="text-align: center; font-size: 11px; margin: 8px 0;">
            <b>Tel: 246 757 61 27</b><br>
            Horario: 11:00 am a 7:00 pm
        </div>
        <div style="text-align: center; margin: 10px 0;">
            <p style="font-size: 10px; margin-bottom: 4px;">Escanea para visitar nuestra web:</p>
            <img src="https://api.qrserver.com/v1/create-qr-code/?size=120x120&data=https://textilanitmari.com" alt="QR Web" style="width: 100px; height: 100px;" />
            <p style="font-size: 10px; font-weight: bold; margin-top: 4px;">www.textilanitmari.com</p>
        </div>
        <div style="text-align: center; font-size: 10px;">¡Gracias por su preferencia!</div>
        <br>
        <div style="text-align: center;">
            <button onclick="{fn_name}()" style="padding: 14px 18px; font-size: 15px; font-weight: bold; background: #2e7d32; color: white; border: none; border-radius: 8px; cursor: pointer; width: 100%;">
                🖨️ Imprimir Ticket en MTP-2
            </button>
            <p id="{status_id}" style="margin-top: 8px; font-size: 13px; font-weight: bold; color: #333;"></p>
        </div>
    </div>

    <script>
    async function {fn_name}() {{
        const estado = document.getElementById("{status_id}");
        try {{
            estado.innerText = "Conectando a impresora MTP-2...";
            const device = await navigator.bluetooth.requestDevice({{
                acceptAllDevices: true,
                optionalServices: [
                    '0000ff00-0000-1000-8000-00805f9b34fb', 
                    '00001101-0000-1000-8000-00805f9b34fb',
                    '49535343-fe7d-4ae5-8fa9-9fafd205e455'
                ]
            }});
            const server = await device.gatt.connect();
            const services = await server.getPrimaryServices();
            let writeCharacteristic = null;
            for (const service of services) {{
                const characteristics = await service.getCharacteristics();
                for (const char of characteristics) {{
                    if (char.properties.write || char.properties.writeWithoutResponse) {{
                        writeCharacteristic = char;
                        break;
                    }}
                }}
                if (writeCharacteristic) break;
            }}
            if (!writeCharacteristic) {{
                throw new Error("No se encontró canal de escritura en la MTP-2.");
            }}
            estado.innerText = "Enviando ticket a MTP-2...";
            let escpos = "\\x1B\\x40";
            escpos += "\\x1B\\x61\\x01";
            escpos += "TEXTILES CONCEPCION\\n";
            escpos += "*** {tipo_op_str.upper()} ***\\n";
            {banner_reimp_escpos}
            {ticket_linea_escpos}
            escpos += "--------------------------------\\n";
            escpos += "Sucursal: {sucursal_str}\\n";
            escpos += "Atendio: {atendido_str}\\n";
            escpos += "{fecha_str}\\n";
            escpos += "--------------------------------\\n";
            escpos += "\\x1B\\x61\\x00";
            escpos += "Cliente: {cliente_str}\\n";
            escpos += "--------------------------------\\n";
            {lineas_js}
            escpos += "--------------------------------\\n";
            escpos += "Total de piezas: {piezas_fmt}\\n";
            {pago_info_escpos}
            escpos += "--------------------------------\\n";
            escpos += "\\x1B\\x61\\x02";
            escpos += "TOTAL: {total_str}\\n\\n";
            escpos += "\\x1B\\x61\\x01";
            escpos += "Tel: 246 757 61 27\\n";
            escpos += "Horario: 11:00 am a 7:00 pm\\n";
            escpos += "Visita nuestra web:\\n";
            escpos += "textilanitmari.com\\n";
            escpos += "¡Gracias por su preferencia!\\n\\n\\n";

            const encoder = new TextEncoder();
            const data = encoder.encode(escpos);
            const chunkSize = 100;
            for (let i = 0; i < data.length; i += chunkSize) {{
                const chunk = data.slice(i, i + chunkSize);
                if (writeCharacteristic.properties.writeWithoutResponse) {{
                    await writeCharacteristic.writeValueWithoutResponse(chunk);
                }} else {{
                    await writeCharacteristic.writeValue(chunk);
                }}
                await new Promise(resolve => setTimeout(resolve, 30));
            }}
            estado.innerText = "✅ ¡Ticket impreso con éxito en MTP-2!";
        }} catch (error) {{
            estado.innerText = "❌ Error: " + error.message;
        }}
    }}
    </script>
    """
    components.html(bluetooth_vta_html, height=650)


def _inicializar_agotados(df_catalogo):
    if "skus_agotados" not in st.session_state:
        agotados_iniciales = set()
        if df_catalogo is not None and not df_catalogo.empty and "SKU" in df_catalogo.columns:
            if "Agotado" in df_catalogo.columns:
                mask_agot = df_catalogo["Agotado"].astype(str).str.lower().isin(["true", "1", "si", "sí", "agotado"])
                agotados_iniciales = set(df_catalogo.loc[mask_agot, "SKU"].astype(str).str.strip())
        st.session_state.skus_agotados = agotados_iniciales


def _es_articulo_agotado(sku, info_producto=None):
    sku_limpio = str(sku).strip()
    if sku_limpio in st.session_state.get("skus_agotados", set()):
        return True
    if info_producto is not None and "Stock" in info_producto.index:
        try:
            if float(info_producto["Stock"]) <= 0:
                return True
        except Exception:
            pass
    return False


@st.dialog("⚙️ Panel de Catálogo: Artículos Agotados", width="large")
def _modal_gestionar_agotados(df_catalogo):
    st.caption(f"Artículos actualmente marcados como agotados: **{len(st.session_state.skus_agotados)}**")
    filtro_modal = st.text_input("🔍 Filtrar por SKU o nombre:", placeholder="Ej. Cobertor, Sábana...", key="filtro_modal_agotados")
    if df_catalogo is None or df_catalogo.empty:
        st.info("No hay artículos en el catálogo para mostrar.")
        return

    if filtro_modal.strip() != "":
        mask_m = (
            df_catalogo["Producto"].astype(str).str.contains(filtro_modal, case=False, na=False)
            | df_catalogo["SKU"].astype(str).str.contains(filtro_modal, case=False, na=False)
        )
        df_vista = df_catalogo.loc[mask_m].head(40)
    else:
        df_vista = df_catalogo.head(40)

    with st.form("form_modal_agotados"):
        seleccion_temporal = {}
        for idx_row, fila in df_vista.iterrows():
            sku_item = str(fila["SKU"]).strip()
            prod_item = str(fila["Producto"]).strip()
            esta_agotado_actual = sku_item in st.session_state.skus_agotados
            c1, c2 = st.columns([4, 1.2])
            with c1:
                st.write(f"**{sku_item}** — {prod_item} · {'🔴 AGOTADO' if esta_agotado_actual else '🟢 Disponible'}")
            with c2:
                seleccion_temporal[sku_item] = st.checkbox("Agotado", value=esta_agotado_actual, key=f"modal_chk_{sku_item}_{idx_row}")
        if st.form_submit_button("💾 Guardar cambios de agotados", type="primary", use_container_width=True):
            for sku_k, marcado_v in seleccion_temporal.items():
                if marcado_v:
                    st.session_state.skus_agotados.add(sku_k)
                else:
                    st.session_state.skus_agotados.discard(sku_k)
            st.rerun()


def mostrar(df_catalogo, monto_mayoreo_1, monto_mayoreo_2, monto_especial, sucursal_activa="Textiles Anita María"):
    # --- CSS RESPONSIVO ---
    st.markdown("""
    <style>
    .tarjeta-carrito-item {
        background: #f8f9fa;
        border: 1px solid #dee2e6;
        border-left: 5px solid #2e7d32;
        border-radius: 10px;
        padding: 10px 14px;
        margin-top: 6px;
        margin-bottom: 4px;
    }
    .barra-resumen-movil {
        background: linear-gradient(135deg, #1b5e20, #2e7d32);
        color: white;
        padding: 12px 16px;
        border-radius: 10px;
        margin: 10px 0;
        display: flex;
        justify-content: space-between;
        align-items: center;
    }
    @media (max-width: 768px) {
        .block-container { padding: 1rem 0.75rem !important; }
        html, body, [class*="css"] { font-size: 16px !important; }
        .stButton > button { min-height: 48px !important; font-size: 16px !important; font-weight: 600 !important; border-radius: 10px !important; }
        input, select, textarea, [data-baseweb="select"] { font-size: 16px !important; min-height: 44px !important; }
    }
    </style>
    """, unsafe_allow_html=True)

    st.title("🛒 Control de Ventas")
    _inicializar_agotados(df_catalogo)

    if "ventas_en_espera" not in st.session_state:
        st.session_state.ventas_en_espera = []
    if "ventas_sesion_recientes" not in st.session_state:
        st.session_state.ventas_sesion_recientes = {}
    if "carrito" not in st.session_state:
        st.session_state.carrito = []
    if "cliente_activo_nombre" not in st.session_state:
        st.session_state.cliente_activo_nombre = "Público General"

    usuario_actual = st.session_state.get("username", st.session_state.get("usuario", "Mostrador"))

    # --- RESTAURAR CARRITO TEMPORAL DESDE BD (SI EL CELULAR RECARGÓ) ---
    if "carrito_restaurado_bd" not in st.session_state:
        st.session_state.carrito_restaurado_bd = True
        if not st.session_state.carrito:
            cli_rec, car_rec = cargar_carrito_temporal(usuario_actual)
            if car_rec:
                st.session_state.carrito = car_rec
                if cli_rec:
                    st.session_state.cliente_activo_nombre = cli_rec
                st.toast("🛒 Se recuperó tu carrito en curso.")

    zona_mx = zoneinfo.ZoneInfo("America/Mexico_City")
    ahora_actual = datetime.now(zona_mx)
    anio_actual = ahora_actual.year
    horario_real_permitido = 8 <= ahora_actual.hour < 19

    # --- VALIDACIÓN DE PERMISO PARA MODO PRUEBA (SOLO ANA MARÍA) ---
    usuarios_autorizados_prueba = {"ana maria", "ana maría", "anamaria", "anita"}
    es_ana_maria = str(usuario_actual).strip().lower() in usuarios_autorizados_prueba

    # --- FOLIO SIEMPRE AUTOMÁTICO (CONSULTA BD + CSV + SESIÓN) ---
    folio_calculado = f"TCK-{anio_actual}-{obtener_siguiente_folio(anio_actual)}"
    st.session_state.numero_ticket_auto = folio_calculado
    numero_ticket = folio_calculado

    # --- OPCIONES AVANZADAS (MODO PRUEBA SOLO ANA MARÍA / MAYOREO MANUAL / AGOTADOS) ---
    with st.expander("⚙️ Opciones avanzadas (Mayoreo manual / Agotados)", expanded=False):
        if es_ana_maria:
            modo_prueba_horario = st.toggle(
                "🧪 Modo prueba (permitir ventas fuera de horario)",
                value=False,
                help="Visible y habilitado exclusivamente para Ana María."
            )
        else:
            modo_prueba_horario = False

        col_adv1, col_adv2 = st.columns(2)
        with col_adv1:
            permitir_manual = st.toggle("🔓 Forzar Nivel de Mayoreo Manual", value=False)
            if permitir_manual:
                nivel_manual_elegido = st.selectbox(
                    "Nivel de Precio Manual Global:",
                    ["Menudeo (Precio 1)", "Mayoreo Nivel 1 (Precio 2)", "Mayoreo Nivel 2 (Precio 3)", "Especial / Distribuidor (Precio 4)"]
                )
            else:
                nivel_manual_elegido = None
        with col_adv2:
            if st.button(f"🚫 Gestionar Agotados ({len(st.session_state.skus_agotados)})", use_container_width=True):
                _modal_gestionar_agotados(df_catalogo)

        st.caption(f"🔢 Próximo folio automático (no editable): **{numero_ticket}**")

    horario_permitido = horario_real_permitido or (modo_prueba_horario and es_ana_maria)
    if not horario_real_permitido and not (modo_prueba_horario and es_ana_maria):
        if es_ana_maria:
            st.warning(f"⏰ **Horario de ventas cerrado** (8:00 AM a 7:00 PM). Hora actual: **{ahora_actual.strftime('%I:%M %p')}**. Activa **🧪 Modo prueba** en *Opciones avanzadas* si deseas probar.")
        else:
            st.warning(f"⏰ **Horario de ventas cerrado.** El registro de ventas solo está disponible de **8:00 AM a 7:00 PM**. (Hora actual: {ahora_actual.strftime('%I:%M %p')})")

    # --- PANEL DE VENTAS EN ESPERA ---
    if st.session_state.ventas_en_espera:
        st.markdown("### ⏸️ Ventas Guardadas en Espera")
        for idx_esp, v_esp in enumerate(st.session_state.ventas_en_espera):
            c_e1, c_e2, c_e3 = st.columns([3, 1.5, 1])
            with c_e1:
                st.info(f"**{v_esp['cliente']}** · {v_esp['piezas']} pza(s) · **${v_esp['total_est']:,.2f}** · _{v_esp['hora']}_")
            with c_e2:
                if st.button("▶️ Retomar", key=f"retomar_esp_{idx_esp}", use_container_width=True):
                    if st.session_state.carrito:
                        st.session_state.ventas_en_espera.append({
                            "cliente": st.session_state.cliente_activo_nombre,
                            "carrito": list(st.session_state.carrito),
                            "piezas": sum(int(i["Cantidad"]) for i in st.session_state.carrito),
                            "total_est": sum(float(i["Cantidad"]) * float(i["Precio_Menudeo"]) for i in st.session_state.carrito),
                            "hora": datetime.now(zona_mx).strftime("%I:%M %p"),
                        })
                    st.session_state.carrito = list(v_esp["carrito"])
                    st.session_state.cliente_activo_nombre = v_esp["cliente"]
                    st.session_state.ventas_en_espera.pop(idx_esp)
                    guardar_carrito_temporal(usuario_actual, st.session_state.cliente_activo_nombre, st.session_state.carrito)
                    st.rerun()
            with c_e3:
                if st.button("🗑️", key=f"borrar_esp_{idx_esp}", use_container_width=True):
                    st.session_state.ventas_en_espera.pop(idx_esp)
                    st.rerun()
        st.markdown("---")

    # --- PASO 1: BUSCADOR RÁPIDO DE CLIENTES ---
    df_clientes_stats = _cargar_clientes_y_estadisticas()

    st.markdown("### 1️⃣ Cliente")
    col_cli_busq, col_cli_gen = st.columns([3, 1.2])
    with col_cli_busq:
        texto_buscar_cli = st.text_input(
            "Buscar o escribir nuevo cliente:",
            placeholder="Escribe 2+ letras para buscar o el nombre completo...",
            key="buscador_rapido_cliente",
        )
    with col_cli_gen:
        st.write("")
        if st.button("👤 Público Gral.", use_container_width=True):
            st.session_state.cliente_activo_nombre = "Público General"
            guardar_carrito_temporal(usuario_actual, "Público General", st.session_state.carrito)
            st.rerun()

    if texto_buscar_cli.strip():
        q_cli = texto_buscar_cli.strip()
        coincidencias = df_clientes_stats[
            df_clientes_stats["Cliente"].str.contains(q_cli, case=False, na=False)
        ] if not df_clientes_stats.empty else pd.DataFrame()

        if not coincidencias.empty:
            st.caption("Toca un cliente para seleccionarlo:")
            cols_sug = st.columns(min(3, len(coincidencias.head(3))))
            for i_s, (_, row_s) in enumerate(coincidencias.head(3).iterrows()):
                nom_s = row_s["Cliente"]
                vis_s = int(row_s["Visitas"])
                if cols_sug[i_s].button(f"{nom_s} ({vis_s} vis.)", key=f"sug_cli_{i_s}_{nom_s}", use_container_width=True):
                    st.session_state.cliente_activo_nombre = nom_s
                    guardar_carrito_temporal(usuario_actual, nom_s, st.session_state.carrito)
                    st.rerun()

        existe_exacto = (
            not df_clientes_stats.empty
            and (df_clientes_stats["Cliente"].str.lower() == q_cli.lower()).any()
        )
        if not existe_exacto:
            if st.button(f"➕ Agregar '{q_cli}' a la lista de clientes", type="primary", use_container_width=True):
                _guardar_cliente_en_bd_si_existe(q_cli)
                st.session_state.cliente_activo_nombre = q_cli
                guardar_carrito_temporal(usuario_actual, q_cli, st.session_state.carrito)
                st.toast(f"✅ Cliente '{q_cli}' agregado a tu lista.")
                st.rerun()

    cliente = st.session_state.cliente_activo_nombre
    visitas_cli_actual = 0
    total_compras_historico_cliente = 0.0
    if not df_clientes_stats.empty and cliente.strip().lower() != "público general":
        fila_c = df_clientes_stats[df_clientes_stats["Cliente"].str.lower() == cliente.strip().lower()]
        if not fila_c.empty:
            visitas_cli_actual = int(fila_c.iloc[0]["Visitas"])
            total_compras_historico_cliente = float(fila_c.iloc[0]["Total_Facturado"])

    es_cliente_recurrente_preferente = (visitas_cli_actual >= 3) and (cliente.strip().lower() != "público general")

    if cliente.strip().lower() == "público general":
        st.info("Cliente activo: **Público General**")
    elif es_cliente_recurrente_preferente:
        st.success(f"⭐ **{cliente}** · **{visitas_cli_actual} visitas** · (Mayoreo 1 garantizado)")
    else:
        st.info(f"👤 **{cliente}** · **{visitas_cli_actual} visita(s)**")

    # Ranking de visitas (solo Top 5, sin "Público General" y sin mostrar monto facturado)
    df_top5 = df_clientes_stats[
        df_clientes_stats["Cliente"].astype(str).str.strip().str.lower() != "público general"
    ].head(5)

    with st.expander(f"🏆 Top 5 Clientes — Visitas ({len(df_top5)})", expanded=False):
        if not df_top5.empty:
            st.dataframe(
                df_top5[["Cliente", "Visitas", "Tipo"]],
                use_container_width=True,
                hide_index=True,
            )
        else:
            st.caption("Aún no hay clientes registrados.")

    def obtener_nivel_por_monto(monto, es_recurrente):
        if monto >= monto_especial:
            return "Especial / Distribuidor (Precio 4)"
        elif monto >= monto_mayoreo_2:
            return "Mayoreo Nivel 2 (Precio 3)"
        elif monto >= monto_mayoreo_1 or es_recurrente:
            return "Mayoreo Nivel 1 (Precio 2)"
        else:
            return "Menudeo (Precio 1)"

    # --- PASO 2: BÚSQUEDA Y AGREGAR ---
    st.markdown("### 2️⃣ Agregar Productos")
    busqueda_texto = st.text_input("🔍 Buscar producto (nombre o SKU):", placeholder="Ej. Cobertor, Sábanas...")

    if busqueda_texto.strip() != "":
        mask = df_catalogo["Producto"].astype(str).str.contains(busqueda_texto, case=False, na=False) | \
               df_catalogo["SKU"].astype(str).str.contains(busqueda_texto, case=False, na=False)
        df_filtrado = df_catalogo.loc[mask]
    else:
        df_filtrado = df_catalogo

    col1, col2 = st.columns([3, 1])
    sku, info_producto, articulo_seleccionado_agotado = None, None, False

    with col1:
        if not df_filtrado.empty:
            opciones_productos = [
                f"{'⛔ [AGOTADO] ' if _es_articulo_agotado(r['SKU'], r) else ''}{str(r['SKU']).strip()} - {str(r['Producto']).strip()} (${float(r.get('Precio_Menudeo', 0.0)):,.0f})"
                for _, r in df_filtrado.iterrows()
            ]
            producto_seleccionado = st.selectbox("Selecciona el producto:", opciones_productos)
            sku = producto_seleccionado.replace("⛔ [AGOTADO] ", "", 1).split(" - ")[0].strip()
            info_producto = df_catalogo[df_catalogo["SKU"].astype(str).str.strip() == sku].iloc[0]
            articulo_seleccionado_agotado = _es_articulo_agotado(sku, info_producto)
        else:
            st.warning("No se encontraron productos.")

    with col2:
        cantidad = st.number_input("Piezas", min_value=1, value=1, step=1)

    permitir_agregar_agotado = True
    if sku is not None and not df_filtrado.empty and articulo_seleccionado_agotado:
        st.error(f"⛔ **ARTÍCULO AGOTADO:** **{info_producto['Producto']}** (SKU: `{sku}`).")
        permitir_agregar_agotado = st.checkbox("Agregar de todas formas", value=False, key=f"confirmar_agotado_{sku}")

    if sku is not None and not df_filtrado.empty:
        if st.button("➕ Agregar al Carrito", type="primary", use_container_width=True, disabled=not permitir_agregar_agotado):
            ya_existe = False
            for item_existente in st.session_state.carrito:
                if str(item_existente["SKU"]).strip() == sku:
                    item_existente["Cantidad"] += cantidad
                    ya_existe = True
                    break
            if not ya_existe:
                st.session_state.carrito.append({
                    "SKU": sku,
                    "Producto": info_producto["Producto"],
                    "Precio_Menudeo": float(info_producto.get("Precio_Menudeo", 0.0)),
                    "Precio_Mayoreo_1": float(info_producto.get("Precio_Mayoreo_1", 0.0)),
                    "Precio_Mayoreo_2": float(info_producto.get("Precio_Mayoreo_2", 0.0)),
                    "Precio_Especial": float(info_producto.get("Precio_Especial", 0.0)),
                    "Costo_Unitario": float(info_producto.get("Costo", 0.0)),
                    "Cantidad": cantidad
                })
            guardar_carrito_temporal(usuario_actual, cliente, st.session_state.carrito)
            st.toast(f"✅ Agregado: {info_producto['Producto']}")
            st.rerun()

    # --- PASO 3: CARRITO EN TARJETAS ---
    if len(st.session_state.carrito) > 0:
        st.markdown("---")
        st.markdown("### 3️⃣ Resumen del Ticket Actual")

        monto_bruto_total = sum(item["Cantidad"] * item["Precio_Menudeo"] for item in st.session_state.carrito)
        monto_evaluar_global = max(total_compras_historico_cliente, monto_bruto_total)
        nivel_global_alcanzado = nivel_manual_elegido if (permitir_manual and nivel_manual_elegido) else obtener_nivel_por_monto(monto_evaluar_global, es_cliente_recurrente_preferente)

        total_general = 0.0
        total_piezas_carrito = 0
        indices_a_eliminar = []

        for idx, item in enumerate(st.session_state.carrito):
            if nivel_global_alcanzado == "Especial / Distribuidor (Precio 4)":
                precio_unitario = float(item["Precio_Especial"])
            elif nivel_global_alcanzado == "Mayoreo Nivel 2 (Precio 3)":
                precio_unitario = float(item["Precio_Mayoreo_2"])
            elif nivel_global_alcanzado == "Mayoreo Nivel 1 (Precio 2)":
                precio_unitario = float(item["Precio_Mayoreo_1"])
            else:
                precio_unitario = float(item["Precio_Menudeo"])

            total_linea = precio_unitario * item["Cantidad"]
            total_general += total_linea
            total_piezas_carrito += int(item["Cantidad"])

            st.markdown(
                f"""
                <div class="tarjeta-carrito-item">
                    <div style="display:flex; justify-content:space-between; align-items:flex-start;">
                        <span style="font-weight:bold; font-size:15px;">{item['Producto']}</span>
                        <span style="font-weight:bold; font-size:16px; color:#1b5e20;">${total_linea:,.2f}</span>
                    </div>
                    <div style="font-size:13px; color:#555; margin-top:4px;">
                        SKU: <b>{item['SKU']}</b> · ${precio_unitario:,.2f} c/u · <b>{int(item['Cantidad'])} pza(s)</b>
                    </div>
                </div>
                """,
                unsafe_allow_html=True
            )

            c_menos, c_mas, c_del = st.columns(3)
            if c_menos.button("➖ 1", key=f"menos_{idx}", use_container_width=True):
                if st.session_state.carrito[idx]["Cantidad"] > 1:
                    st.session_state.carrito[idx]["Cantidad"] -= 1
                else:
                    indices_a_eliminar.append(idx)
                guardar_carrito_temporal(usuario_actual, cliente, st.session_state.carrito)
                st.rerun()
            if c_mas.button("➕ 1", key=f"mas_{idx}", use_container_width=True):
                st.session_state.carrito[idx]["Cantidad"] += 1
                guardar_carrito_temporal(usuario_actual, cliente, st.session_state.carrito)
                st.rerun()
            if c_del.button("🗑️ Quitar", key=f"del_{idx}", use_container_width=True):
                indices_a_eliminar.append(idx)

        if indices_a_eliminar:
            for i in sorted(set(indices_a_eliminar), reverse=True):
                st.session_state.carrito.pop(i)
            guardar_carrito_temporal(usuario_actual, cliente, st.session_state.carrito)
            st.rerun()

        st.markdown(
            f"""
            <div class="barra-resumen-movil">
                <div><div style="font-size:12px;">Piezas</div><div style="font-size:18px; font-weight:bold;">📦 {total_piezas_carrito}</div></div>
                <div style="text-align:right;"><div style="font-size:12px;">Total · {numero_ticket}</div><div style="font-size:21px; font-weight:bold;">${total_general:,.2f} MXN</div></div>
            </div>
            """,
            unsafe_allow_html=True
        )

        # --- COBRO ---
        tipo_operacion = st.radio("Operación:", ["🛒 Venta Confirmada", "📄 Presupuesto / Cotización"], horizontal=True)
        metodo_pago, monto_recibido, cambio, referencia_pago = "N/A", total_general, 0.0, ""

        if tipo_operacion == "🛒 Venta Confirmada":
            col_m, col_d = st.columns([1, 1.2])
            with col_m:
                metodo_pago = st.selectbox("Método de Pago:", ["Efectivo 💵", "Transferencia / Mercado Pago 📱", "Tarjeta (Débito/Crédito) 💳"])
            with col_d:
                if metodo_pago == "Efectivo 💵":
                    b1, b2, b3, b4 = st.columns(4)
                    if b1.button("Exacto", key="b_ex", use_container_width=True):
                        st.session_state["input_monto_recibido_ef"] = float(total_general)
                    if b2.button("$200", key="b_200", use_container_width=True):
                        st.session_state["input_monto_recibido_ef"] = 200.0
                    if b3.button("$500", key="b_500", use_container_width=True):
                        st.session_state["input_monto_recibido_ef"] = 500.0
                    if b4.button("$1000", key="b_1000", use_container_width=True):
                        st.session_state["input_monto_recibido_ef"] = 1000.0

                    if "input_monto_recibido_ef" not in st.session_state or st.session_state["input_monto_recibido_ef"] == 0.0:
                        st.session_state["input_monto_recibido_ef"] = float(total_general)

                    monto_recibido = st.number_input("Monto Recibido ($):", min_value=0.0, step=10.0, format="%.2f", key="input_monto_recibido_ef")
                    cambio = monto_recibido - total_general
                    if monto_recibido >= total_general:
                        st.metric("Cambio a Entregar", f"${cambio:,.2f} MXN")
                    else:
                        st.warning(f"⚠️ Faltan: **${total_general - monto_recibido:,.2f} MXN**")
                elif metodo_pago == "Transferencia / Mercado Pago 📱":
                    referencia_pago = st.text_input("Folio / Rastreo (Opcional):")
                elif metodo_pago == "Tarjeta (Débito/Crédito) 💳":
                    referencia_pago = st.text_input("Autorización / Voucher (Opcional):")

        # --- BOTONES: VACIAR | GUARDAR EN ESPERA | CONFIRMAR ---
        col_acc1, col_acc2, col_acc3 = st.columns(3)
        with col_acc1:
            if st.button("🗑️ Vaciar", use_container_width=True):
                st.session_state.carrito = []
                st.session_state.pop("input_monto_recibido_ef", None)
                limpiar_carrito_temporal(usuario_actual)
                st.rerun()

        with col_acc2:
            if st.button("⏸️ Guardar en Espera", use_container_width=True):
                st.session_state.ventas_en_espera.append({
                    "cliente": cliente.strip(),
                    "carrito": list(st.session_state.carrito),
                    "piezas": total_piezas_carrito,
                    "total_est": total_general,
                    "hora": datetime.now(zona_mx).strftime("%I:%M %p"),
                })
                st.session_state.carrito = []
                st.session_state.pop("input_monto_recibido_ef", None)
                limpiar_carrito_temporal(usuario_actual)
                st.toast(f"⏸️ Venta de '{cliente.strip()}' guardada en espera.")
                st.rerun()

        with col_acc3:
            pago_valido = not (tipo_operacion == "🛒 Venta Confirmada" and metodo_pago == "Efectivo 💵" and monto_recibido < total_general)
            boton_habilitado = pago_valido and (horario_permitido or tipo_operacion == "📄 Presupuesto / Cotización")
            if st.button("✅ Confirmar Venta" if tipo_operacion == "🛒 Venta Confirmada" else "📄 Generar Presupuesto", type="primary", use_container_width=True, disabled=not boton_habilitado):
                ahora = datetime.now(zona_mx)
                items_finales = []
                for item in st.session_state.carrito:
                    if nivel_global_alcanzado == "Especial / Distribuidor (Precio 4)":
                        p_unit = float(item["Precio_Especial"])
                    elif nivel_global_alcanzado == "Mayoreo Nivel 2 (Precio 3)":
                        p_unit = float(item["Precio_Mayoreo_2"])
                    elif nivel_global_alcanzado == "Mayoreo Nivel 1 (Precio 2)":
                        p_unit = float(item["Precio_Mayoreo_1"])
                    else:
                        p_unit = float(item["Precio_Menudeo"])

                    t_linea = p_unit * item["Cantidad"]
                    c_total = item["Costo_Unitario"] * item["Cantidad"]
                    items_finales.append({
                        "Fecha": ahora.strftime("%Y-%m-%d"),
                        "Sucursal": sucursal_activa,
                        "Cliente": cliente.strip(),
                        "Numero_Ticket": numero_ticket.strip(),
                        "SKU": str(item["SKU"]),
                        "Producto": str(item["Producto"]),
                        "Nivel_Precio": str(nivel_global_alcanzado),
                        "Precio_Unitario": float(p_unit),
                        "Costo_Unitario": float(item["Costo_Unitario"]),
                        "Cantidad": float(item["Cantidad"]),
                        "Total_Venta": float(t_linea),
                        "Costo_Total": float(c_total),
                        "Ganancia": float(t_linea - c_total),
                        "Fecha_Hora": ahora.strftime("%Y-%m-%d %H:%M:%S"),
                        "Tipo_Operacion": tipo_operacion,
                        "Metodo_Pago": metodo_pago,
                        "Monto_Recibido": float(monto_recibido),
                        "Cambio": float(cambio),
                        "Referencia": referencia_pago,
                        "Atendido_Por": usuario_actual
                    })

                df_final_venta = pd.DataFrame(items_finales)
                exito = guardar_venta_db(df_final_venta) if tipo_operacion == "🛒 Venta Confirmada" else True

                if exito:
                    _guardar_cliente_en_bd_si_existe(cliente.strip())

                    ticket_obj = {
                        "tipo_operacion": tipo_operacion,
                        "numero_ticket": numero_ticket.strip(),
                        "cliente": cliente.strip(),
                        "sucursal": sucursal_activa,
                        "atendido_por": usuario_actual,
                        "fecha": ahora.strftime("%Y-%m-%d %H:%M:%S"),
                        "timestamp_cierre": ahora.timestamp(),
                        "items": items_finales,
                        "total": total_general,
                        "metodo_pago": metodo_pago,
                        "monto_recibido": monto_recibido,
                        "cambio": cambio,
                        "referencia": referencia_pago,
                        "es_reimpresion": False,
                    }
                    st.session_state.ultimo_ticket = ticket_obj
                    st.session_state.ventas_sesion_recientes[numero_ticket.strip()] = ticket_obj
                    st.session_state.numero_ticket_auto = f"TCK-{anio_actual}-{obtener_siguiente_folio(anio_actual)}"
                    st.session_state.carrito = []
                    st.session_state.pop("input_monto_recibido_ef", None)
                    limpiar_carrito_temporal(usuario_actual)
                    st.rerun()
                else:
                    st.error("Hubo un error al guardar la venta en la base de datos.")
    else:
        st.info("El carrito está vacío. Busca y agrega productos arriba.")

    # --- REIMPRESIÓN / BÚSQUEDA DE TICKET POR FOLIO ---
    st.markdown("---")
    with st.expander("🔁 Buscar y Reimprimir Ticket por Folio"):
        col_r1, col_r2 = st.columns([2.5, 1.5])
        with col_r1:
            folio_input = st.text_input("Escribe el Folio exacto (ej. TCK-2026-1):", key="buscar_folio_reimp")
        with col_r2:
            st.write("")
            if st.button("🔍 Buscar Ticket", use_container_width=True, key="btn_buscar_tk_reimp"):
                tk_enc = construir_ticket_desde_historial(folio_input)
                if tk_enc:
                    st.session_state.ultimo_ticket = tk_enc
                    st.rerun()
                else:
                    st.error(f"No se encontró el folio '{folio_input}'.")

    # --- VISUALIZADOR DE TICKET + CAMBIO RÁPIDO (15 MIN) VS DEVOLUCIÓN ---
    if "ultimo_ticket" in st.session_state and st.session_state.ultimo_ticket:
        t = st.session_state.ultimo_ticket
        st.markdown("---")
        st.markdown(f"### 🖨️ Ticket: {t.get('numero_ticket', '')} - Impresión Bluetooth MTP-2")

        ts_cierre = t.get("timestamp_cierre")
        if ts_cierre:
            minutos_pasados = (datetime.now(zona_mx).timestamp() - ts_cierre) / 60.0
            if minutos_pasados <= 15:
                restante = int(max(1, 15 - minutos_pasados))
                with st.expander(f"✏️ Cambio de último minuto (quedan {restante} min antes de requerir devolución)"):
                    st.caption("El cliente puede regresar un artículo dentro de los 15 minutos posteriores a la compra.")
                    for i_t, itm_t in enumerate(t["items"]):
                        ct1, ct2 = st.columns([3.5, 1.5])
                        ct1.write(f"**{itm_t['Producto']}** · {int(itm_t['Cantidad'])} pza(s) · ${itm_t['Total_Venta']:,.2f}")
                        if ct2.button("↩️ Quitar y reponer", key=f"cambio_rap_{i_t}", use_container_width=True):
                            t["items"].pop(i_t)
                            t["total"] = sum(float(x["Total_Venta"]) for x in t["items"])
                            t["cambio"] = max(0.0, float(t.get("monto_recibido", t["total"])) - t["total"])
                            st.session_state.ultimo_ticket = t
                            st.session_state.ventas_sesion_recientes[t["numero_ticket"]] = t
                            st.toast("✅ Ticket actualizado. Recuerda reimprimir.")
                            st.rerun()
            else:
                st.info("ℹ️ Han pasado más de 15 minutos: cualquier ajuste debe registrarse como **Devolución**.")

        renderizar_ticket_bluetooth_mtp2(t, usuario_fallback=usuario_actual, key_suffix="ventas")

        if st.button("✖️ Cerrar Vista y Nuevo Ticket", use_container_width=True):
            del st.session_state.ultimo_ticket
            st.rerun()
