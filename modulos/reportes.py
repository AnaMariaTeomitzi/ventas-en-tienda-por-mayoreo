import streamlit as st
import pandas as pd
import plotly.express as px
import streamlit.components.v1 as components
from datetime import datetime
import os
import unicodedata
from .base_datos import (
    COMPRAS_FILE,
    obtener_historial_ventas,
    registrar_entrega_dinero,
    obtener_entregas_dinero,
    actualizar_estado_entrega_dinero,
)


def _normalizar_texto(texto):
    if pd.isna(texto):
        return ""
    s = str(texto).strip().lower()
    s = "".join(
        c for c in unicodedata.normalize("NFD", s)
        if unicodedata.category(c) != "Mn"
    )
    return " ".join(s.split())


def mostrar(df_catalogo, acceso_propietaria):
    if not acceso_propietaria:
        st.error("⛔ Acceso denegado. Esta sección requiere la contraseña de Propietaria.")
    else:
        st.title("📊 Reportes de Ventas, Ganancias y Control de Deudas")

        usuario_actual = st.session_state.get("usuario", st.session_state.get("username", ""))
        usuarios_autorizados_entrega = {"ana maria", "ana maría", "anamaria", "anita"}
        es_ana_maria = str(usuario_actual).strip().lower() in usuarios_autorizados_entrega

        tab_ventas, tab_rendimiento, tab_deudas_prov, tab_inventario, tab_comparativa = st.tabs([
            "📈 Reporte de Ventas y Ganancias",
            "🏆 Rendimiento de Productos",
            "📑 Cuentas por Pagar (Proveedores)",
            "📦 Estado del Inventario",
            "📅 Comparativa Anual (Excel vs Sistema)"
        ])

        with tab_ventas:
            st.markdown("### 📈 Historial General de Ventas")
            try:
                # OBTENEMOS EL HISTORIAL DIRECTAMENTE DESDE LA BASE DE DATOS
                df_v = obtener_historial_ventas()

                if df_v is not None and not df_v.empty:
                    # Asegurar que existan las columnas Numero_Ticket y Atendido_Por
                    if "Numero_Ticket" not in df_v.columns:
                        df_v["Numero_Ticket"] = "Sin registro"
                    else:
                        df_v["Numero_Ticket"] = df_v["Numero_Ticket"].fillna("Sin registro").replace("", "Sin registro")

                    if "Atendido_Por" not in df_v.columns:
                        df_v["Atendido_Por"] = "Sin registro"
                    else:
                        df_v["Atendido_Por"] = df_v["Atendido_Por"].fillna("Sin registro").replace("", "Sin registro")

                    # --- FILTROS: FECHAS, EMPLEADO Y SUCURSAL (NORMALIZADOS) ---
                    st.markdown("#### 📅 Filtrar Ventas")
                    col_f1, col_f2, col_f3, col_f4 = st.columns(4)

                    if "Fecha" in df_v.columns:
                        df_v["Fecha_dt"] = pd.to_datetime(df_v["Fecha"], errors="coerce")
                        min_fecha = df_v["Fecha_dt"].min().date() if not df_v["Fecha_dt"].isna().all() else datetime.now().date()
                        max_fecha = df_v["Fecha_dt"].max().date() if not df_v["Fecha_dt"].isna().all() else datetime.now().date()

                        with col_f1:
                            fecha_inicio = st.date_input("Fecha de Inicio", value=min_fecha, format="YYYY-MM-DD")
                        with col_f2:
                            fecha_fin = st.date_input("Fecha de Fin", value=max_fecha, format="YYYY-MM-DD")

                        mask = (
                            (df_v["Fecha_dt"].dt.date >= fecha_inicio)
                            & (df_v["Fecha_dt"].dt.date <= fecha_fin)
                        ) | (df_v["Fecha_dt"].isna())
                    else:
                        fecha_inicio = datetime.now().date()
                        fecha_fin = datetime.now().date()
                        mask = pd.Series(True, index=df_v.index)

                    # Filtro normalizado por Persona (Atendido_Por)
                    vendedor_sel = "Todos"
                    with col_f3:
                        df_v["_vend_norm"] = df_v["Atendido_Por"].apply(_normalizar_texto)
                        mapa_vend = {}
                        for val in df_v["Atendido_Por"].dropna().astype(str).str.strip().unique().tolist():
                            clave = _normalizar_texto(val)
                            if clave and clave not in mapa_vend:
                                mapa_vend[clave] = val
                        lista_vendedores = ["Todos"] + sorted(mapa_vend.values())
                        vendedor_sel = st.selectbox("Atendido por:", lista_vendedores)
                        if vendedor_sel != "Todos":
                            mask = mask & (df_v["_vend_norm"] == _normalizar_texto(vendedor_sel))

                    # Filtro normalizado por Sucursal
                    suc_sel = "Todas"
                    with col_f4:
                        if "Sucursal" in df_v.columns:
                            df_v["_suc_norm"] = df_v["Sucursal"].apply(_normalizar_texto)
                            mapa_suc = {}
                            for val in df_v["Sucursal"].dropna().astype(str).str.strip().unique().tolist():
                                clave = _normalizar_texto(val)
                                if clave and clave not in mapa_suc:
                                    mapa_suc[clave] = val
                            lista_suc = ["Todas"] + sorted(mapa_suc.values())
                            suc_sel = st.selectbox("Sucursal:", lista_suc)
                            if suc_sel != "Todas":
                                mask = mask & (df_v["_suc_norm"] == _normalizar_texto(suc_sel))

                    df_v_filtrado = df_v.loc[mask].copy()
                    df_v_filtrado = df_v_filtrado.drop(columns=["Fecha_dt", "_vend_norm", "_suc_norm"], errors="ignore")

                    # Ordenar columnas para que Folio y Atendido_Por sean visibles al inicio
                    cols_prioritarias = [
                        "Fecha_Hora", "Numero_Ticket", "Atendido_Por", "Sucursal",
                        "Cliente", "Producto", "Cantidad", "Precio_Unitario",
                        "Total_Venta", "Ganancia", "Metodo_Pago"
                    ]
                    cols_ordenadas = [c for c in cols_prioritarias if c in df_v_filtrado.columns] + [
                        c for c in df_v_filtrado.columns if c not in cols_prioritarias
                    ]
                    df_v_filtrado = df_v_filtrado[cols_ordenadas]

                    if not df_v_filtrado.empty:
                        total_ingresos = pd.to_numeric(df_v_filtrado["Total_Venta"], errors="coerce").sum()
                        total_costos_v = pd.to_numeric(df_v_filtrado["Costo_Total"], errors="coerce").sum()
                        total_ganancias = pd.to_numeric(df_v_filtrado["Ganancia"], errors="coerce").sum()

                        col_m1, col_m2, col_m3 = st.columns(3)
                        col_m1.metric("💵 Ingresos Totales", f"${total_ingresos:,.2f} MXN")
                        col_m2.metric("📉 Costo Total de Ventas", f"${total_costos_v:,.2f} MXN")
                        col_m3.metric("⭐ Ganancia Neta", f"${total_ganancias:,.2f} MXN")

                        # --- FONDO NAVIDEÑO GLOBAL (10% DE LA GANANCIA DE TODOS LOS CLIENTES) ---
                        porcentaje_navideno = 0.10
                        fondo_navideno_periodo = max(0.0, float(total_ganancias)) * porcentaje_navideno
                        ganancia_historica_total = pd.to_numeric(df_v["Ganancia"], errors="coerce").fillna(0.0).sum()
                        fondo_navideno_historico = max(0.0, float(ganancia_historica_total)) * porcentaje_navideno

                        st.markdown("---")
                        st.markdown("### 🎄 Fondo Navideño (Todos los Clientes)")
                        col_fn1, col_fn2 = st.columns(2)
                        col_fn1.metric(
                            "🎄 Fondo Navideño del Periodo Filtrado (10%)",
                            f"${fondo_navideno_periodo:,.2f} MXN",
                            help="10% de la ganancia neta acumulada de todos los clientes en el rango de fechas seleccionado."
                        )
                        col_fn2.metric(
                            "🌟 Fondo Navideño Histórico Total (10%)",
                            f"${fondo_navideno_historico:,.2f} MXN",
                            help="10% de la ganancia neta de todas las ventas registradas en el sistema."
                        )

                        # --- RESUMEN RÁPIDO POR SUCURSAL Y POR PERSONA ---
                        st.markdown("---")
                        st.markdown("### 👥 Resumen por Sucursal y por Persona")
                        df_res_ps = df_v_filtrado.copy()
                        df_res_ps["Costo_num"] = pd.to_numeric(df_res_ps.get("Costo_Total", 0), errors="coerce").fillna(0.0)
                        df_res_ps["Venta_num"] = pd.to_numeric(df_res_ps.get("Total_Venta", 0), errors="coerce").fillna(0.0)
                        df_res_ps["Gan_num"] = pd.to_numeric(df_res_ps.get("Ganancia", 0), errors="coerce").fillna(0.0)

                        cr1, cr2 = st.columns(2)
                        with cr1:
                            st.caption("Por Sucursal")
                            df_por_suc = df_res_ps.groupby("Sucursal", as_index=False).agg(
                                Costo_Total=("Costo_num", "sum"),
                                Venta_Total=("Venta_num", "sum"),
                                Ganancia=("Gan_num", "sum"),
                            ).sort_values(by="Venta_Total", ascending=False)
                            st.dataframe(df_por_suc, use_container_width=True, hide_index=True)

                        with cr2:
                            st.caption("Por Persona (Atendido por)")
                            df_por_per = df_res_ps.groupby("Atendido_Por", as_index=False).agg(
                                Costo_Total=("Costo_num", "sum"),
                                Venta_Total=("Venta_num", "sum"),
                                Ganancia=("Gan_num", "sum"),
                            ).sort_values(by="Venta_Total", ascending=False)
                            st.dataframe(df_por_per, use_container_width=True, hide_index=True)

                        # --- CONTROL DE ENTREGA DE DINERO / PAGO DE PRODUCTOS (SOLO ANA MARÍA) ---
                        if es_ana_maria:
                            st.markdown("---")
                            st.markdown("### 💰 Control de Entrega de Dinero (Pago de Productos)")
                            st.caption(f"Periodo consultado: **{fecha_inicio}** al **{fecha_fin}** · Sucursal: **{suc_sel}** · Atendido por: **{vendedor_sel}**")

                            df_entregas = obtener_entregas_dinero()
                            ya_entregado = False
                            if not df_entregas.empty:
                                mask_ent = (
                                    (df_entregas["Fecha_Inicio"].astype(str) == str(fecha_inicio))
                                    & (df_entregas["Fecha_Fin"].astype(str) == str(fecha_fin))
                                    & (df_entregas["Sucursal"].astype(str) == str(suc_sel))
                                )
                                reg_exacto = df_entregas.loc[mask_ent]
                                if not reg_exacto.empty:
                                    ultimo_est = str(reg_exacto.iloc[0]["Estado"])
                                    ultimo_monto = float(reg_exacto.iloc[0]["Monto_Entregado"] or 0.0)
                                    ultima_fecha = str(reg_exacto.iloc[0]["Fecha_Registro"])
                                    ultimo_id = int(reg_exacto.iloc[0]["id"])
                                    if "Entregado" in ultimo_est:
                                        ya_entregado = True
                                        st.success(f"✅ **Dinero entregado** para este periodo: **${ultimo_monto:,.2f} MXN** · Registrado el {ultima_fecha}")
                                    else:
                                        st.warning(f"⏳ Estado actual del periodo: **{ultimo_est}** · Monto registrado: **${ultimo_monto:,.2f} MXN**")
                                        if st.button("✅ Marcar este registro como Entregado", key=f"btn_entregar_actual_{ultimo_id}", type="primary"):
                                            if actualizar_estado_entrega_dinero(ultimo_id, "✅ Entregado"):
                                                st.success("¡Estatus actualizado a Entregado en el mismo renglón!")
                                                st.rerun()

                            if not ya_entregado:
                                with st.expander("📝 Registrar nueva entrega de dinero / estado de este periodo", expanded=False):
                                    tipo_monto_ent = st.radio(
                                        "¿Qué monto vas a entregar?",
                                        [
                                            f"💵 Venta Total (${total_ingresos:,.2f})",
                                            f"📉 Costo Total (${total_costos_v:,.2f})",
                                            "✏️ Otro monto manual",
                                        ],
                                        horizontal=True,
                                        key="radio_tipo_monto_entrega"
                                    )

                                    if "Costo Total" in tipo_monto_ent:
                                        monto_sugerido = float(total_costos_v)
                                        nota_def = f"Entrega de Costo Total ({suc_sel} / {vendedor_sel}) del {fecha_inicio} al {fecha_fin}"
                                    elif "Venta Total" in tipo_monto_ent:
                                        monto_sugerido = float(total_ingresos)
                                        nota_def = f"Entrega de Venta Total ({suc_sel} / {vendedor_sel}) del {fecha_inicio} al {fecha_fin}"
                                    else:
                                        monto_sugerido = float(total_ingresos)
                                        nota_def = f"Entrega manual ({suc_sel} / {vendedor_sel}) del {fecha_inicio} al {fecha_fin}"

                                    ce1, ce2 = st.columns(2)
                                    with ce1:
                                        estado_entrega = st.selectbox(
                                            "Estado del pago de productos:",
                                            ["✅ Entregado", "⏳ Pendiente de entrega", "⚠️ Entrega parcial"],
                                            key="sel_estado_entrega_dinero"
                                        )
                                    with ce2:
                                        monto_ent = st.number_input(
                                            "Monto a entregar ($):",
                                            min_value=0.0,
                                            value=monto_sugerido,
                                            step=50.0,
                                            format="%.2f",
                                            key=f"num_monto_entregado_{tipo_monto_ent[:10]}"
                                        )
                                    notas_entrega = st.text_input(
                                        "Notas (opcional):",
                                        value=nota_def,
                                        key="txt_notas_entrega"
                                    )
                                    if st.button("💾 Guardar estado de entrega", type="primary", use_container_width=True):
                                        if registrar_entrega_dinero(
                                            fecha_inicio=fecha_inicio,
                                            fecha_fin=fecha_fin,
                                            sucursal=suc_sel,
                                            total_periodo=total_ingresos,
                                            monto_entregado=monto_ent,
                                            estado=estado_entrega,
                                            notas=notas_entrega,
                                            registrado_por=usuario_actual,
                                        ):
                                            st.success("¡Estado de entrega guardado correctamente!")
                                            st.rerun()

                            # --- IMPRIMIR CONCEPTOS DEL PERIODO (COSTO TOTAL / VENTA TOTAL) ---
                            with st.expander("🖨️ Imprimir conceptos que corresponden a este total", expanded=False):
                                df_conceptos = df_v_filtrado.copy()
                                df_conceptos["Cantidad_num"] = pd.to_numeric(df_conceptos.get("Cantidad", 0), errors="coerce").fillna(0.0)
                                df_conceptos["Costo_num"] = pd.to_numeric(df_conceptos.get("Costo_Total", 0), errors="coerce").fillna(0.0)
                                df_conceptos["Venta_num"] = pd.to_numeric(df_conceptos.get("Total_Venta", 0), errors="coerce").fillna(0.0)

                                df_resumen_conc = df_conceptos.groupby("Producto", as_index=False).agg(
                                    Cantidad=("Cantidad_num", "sum"),
                                    Costo_Total=("Costo_num", "sum"),
                                    Venta_Total=("Venta_num", "sum"),
                                ).sort_values(by="Producto")

                                modo_imp = st.radio(
                                    "Mostrar en el comprobante:",
                                    ["Costo Total y Venta Total", "Solo Costo Total", "Solo Venta Total"],
                                    horizontal=True,
                                    key="radio_modo_impresion_entrega"
                                )

                                filas_html = ""
                                for _, r_c in df_resumen_conc.iterrows():
                                    cant_c = float(r_c["Cantidad"])
                                    cant_txt = f"{int(cant_c)}" if cant_c.is_integer() else f"{cant_c:.2f}"
                                    prod_txt = str(r_c["Producto"])
                                    costo_txt = f"${float(r_c['Costo_Total']):,.2f}"
                                    venta_txt = f"${float(r_c['Venta_Total']):,.2f}"

                                    if modo_imp == "Solo Costo Total":
                                        cols_val = f"<td style='text-align:right;'>{costo_txt}</td>"
                                    elif modo_imp == "Solo Venta Total":
                                        cols_val = f"<td style='text-align:right;'>{venta_txt}</td>"
                                    else:
                                        cols_val = f"<td style='text-align:right;'>{costo_txt}</td><td style='text-align:right;'>{venta_txt}</td>"

                                    filas_html += f"<tr><td>{prod_txt}</td><td style='text-align:center;'>{cant_txt}</td>{cols_val}</tr>"

                                if modo_imp == "Solo Costo Total":
                                    th_vals = "<th style='text-align:right;'>Costo</th>"
                                    resumen_tot_html = f"<b>COSTO TOTAL: ${total_costos_v:,.2f} MXN</b>"
                                elif modo_imp == "Solo Venta Total":
                                    th_vals = "<th style='text-align:right;'>Venta</th>"
                                    resumen_tot_html = f"<b>VENTA TOTAL: ${total_ingresos:,.2f} MXN</b>"
                                else:
                                    th_vals = "<th style='text-align:right;'>Costo</th><th style='text-align:right;'>Venta</th>"
                                    resumen_tot_html = f"<b>COSTO TOTAL: ${total_costos_v:,.2f} MXN</b><br><b>VENTA TOTAL: ${total_ingresos:,.2f} MXN</b>"

                                html_impresion = f"""
                                <div id="area_impresion_entrega" style="font-family: 'Courier New', monospace; background: #fff; padding: 14px; border: 1px solid #ddd; border-radius: 8px;">
                                    <div style="text-align:center; font-weight:bold; font-size:14px;">TEXTILES CONCEPCION</div>
                                    <div style="text-align:center; font-size:11px;">RELACIÓN DE CONCEPTOS - ENTREGA DE DINERO</div>
                                    <div style="text-align:center; font-size:11px;">Periodo: {fecha_inicio} al {fecha_fin} | Sucursal: {suc_sel} | Atendido por: {vendedor_sel}</div>
                                    <hr style="border-top: 1px dashed #000;">
                                    <table style="width:100%; border-collapse:collapse; font-size:11px;">
                                        <thead>
                                            <tr style="border-bottom: 1px solid #000;">
                                                <th style="text-align:left;">Concepto</th>
                                                <th style="text-align:center;">Cant.</th>
                                                {th_vals}
                                            </tr>
                                        </thead>
                                        <tbody>
                                            {filas_html}
                                        </tbody>
                                    </table>
                                    <hr style="border-top: 1px dashed #000;">
                                    <div style="text-align:right; font-size:12px;">
                                        {resumen_tot_html}
                                    </div>
                                    <br>
                                    <div style="text-align:center;">
                                        <button onclick="window.print()" style="padding:10px 18px; background:#1976d2; color:#fff; border:none; border-radius:6px; font-weight:bold; cursor:pointer;">
                                            🖨️ Imprimir / Guardar PDF
                                        </button>
                                    </div>
                                </div>
                                """
                                components.html(html_impresion, height=min(550, 190 + len(df_resumen_conc) * 26), scrolling=True)

                            # --- HISTORIAL CON OPCIÓN DE CAMBIAR ESTATUS EN EL MISMO RENGLÓN ---
                            if not df_entregas.empty:
                                with st.expander("📋 Historial de entregas y cambiar estatus (Pendiente → Entregado)", expanded=False):
                                    cols_ent = [
                                        c for c in [
                                            "id", "Fecha_Registro", "Fecha_Inicio", "Fecha_Fin",
                                            "Sucursal", "Total_Periodo", "Monto_Entregado",
                                            "Estado", "Notas"
                                        ] if c in df_entregas.columns
                                    ]
                                    st.dataframe(df_entregas[cols_ent], use_container_width=True, hide_index=True)

                                    pendientes = df_entregas[~df_entregas["Estado"].astype(str).str.contains("Entregado", na=False)]
                                    if not pendientes.empty and "id" in pendientes.columns:
                                        st.markdown("##### 🔄 Cambiar estatus de un registro existente")
                                        opciones_upd = {
                                            f"ID {int(r['id'])} | {r['Fecha_Inicio']} al {r['Fecha_Fin']} | {r['Sucursal']} | ${float(r['Monto_Entregado'] or 0):,.2f} ({r['Estado']})": int(r["id"])
                                            for _, r in pendientes.iterrows()
                                        }
                                        sel_label = st.selectbox(
                                            "Selecciona el renglón a actualizar:",
                                            list(opciones_upd.keys()),
                                            key="sel_upd_entrega"
                                        )
                                        cu1, cu2 = st.columns([2, 1])
                                        with cu1:
                                            nuevo_est_sel = st.selectbox(
                                                "Nuevo estatus:",
                                                ["✅ Entregado", "⚠️ Entrega parcial", "⏳ Pendiente de entrega"],
                                                key="sel_nuevo_est_entrega"
                                            )
                                        with cu2:
                                            st.write("")
                                            st.write("")
                                            if st.button("✅ Actualizar estatus", type="primary", use_container_width=True, key="btn_upd_estatus_entrega"):
                                                if actualizar_estado_entrega_dinero(opciones_upd[sel_label], nuevo_est_sel):
                                                    st.success("¡Estatus actualizado en el mismo renglón!")
                                                    st.rerun()

                        st.markdown("---")
                        st.dataframe(df_v_filtrado, use_container_width=True, hide_index=True)

                        csv_ventas = df_v_filtrado.to_csv(index=False).encode("utf-8")
                        st.download_button(
                            label="📥 Descargar Reporte Filtrado en CSV",
                            data=csv_ventas,
                            file_name=f"reporte_ventas_{fecha_inicio}_al_{fecha_fin}.csv",
                            mime="text/csv",
                            use_container_width=True
                        )
                    else:
                        st.warning("⚠️ No se encontraron ventas registradas con los filtros seleccionados.")
                else:
                    st.info("Aún no hay registros de ventas en la base de datos.")
            except Exception as e:
                st.error(f"Error al leer o filtrar el registro de ventas: {e}")

        with tab_rendimiento:
            st.markdown("### 🏆 Rendimiento de Productos (Qué resurtir y qué quitar)")
            try:
                df_v_rend = obtener_historial_ventas()
                if df_catalogo is None or df_catalogo.empty:
                    st.warning("El catálogo de productos está vacío.")
                else:
                    # --- SELECTOR DE MES / RANGO ---
                    col_r1, col_r2, col_r3 = st.columns([1.2, 1.2, 1.2])
                    hoy = datetime.now().date()
                    primer_dia_mes = hoy.replace(day=1)

                    with col_r1:
                        r_inicio = st.date_input("Desde:", value=primer_dia_mes, format="YYYY-MM-DD", key="rend_f_inicio")
                    with col_r2:
                        r_fin = st.date_input("Hasta:", value=hoy, format="YYYY-MM-DD", key="rend_f_fin")
                    with col_r3:
                        umbral_baja = st.number_input("Baja rotación (≤ piezas):", min_value=1, max_value=20, value=2, step=1, key="rend_umbral")

                    # Filtrar ventas por el rango seleccionado
                    if df_v_rend is not None and not df_v_rend.empty and "Fecha" in df_v_rend.columns:
                        df_v_rend["Fecha_dt"] = pd.to_datetime(df_v_rend["Fecha"], errors="coerce")
                        mask_r = (df_v_rend["Fecha_dt"].dt.date >= r_inicio) & (df_v_rend["Fecha_dt"].dt.date <= r_fin)
                        df_v_periodo = df_v_rend.loc[mask_r].copy()
                    else:
                        df_v_periodo = pd.DataFrame()

                    # Agrupar ventas por SKU
                    if not df_v_periodo.empty and "SKU" in df_v_periodo.columns:
                        df_v_periodo["SKU_limpio"] = df_v_periodo["SKU"].astype(str).str.strip()
                        df_v_periodo["Cantidad_num"] = pd.to_numeric(df_v_periodo.get("Cantidad", 0), errors="coerce").fillna(0.0)
                        df_v_periodo["Venta_num"] = pd.to_numeric(df_v_periodo.get("Total_Venta", 0), errors="coerce").fillna(0.0)
                        df_v_periodo["Ganancia_num"] = pd.to_numeric(df_v_periodo.get("Ganancia", 0), errors="coerce").fillna(0.0)

                        df_agrupado = df_v_periodo.groupby("SKU_limpio", as_index=False).agg(
                            Piezas_Vendidas=("Cantidad_num", "sum"),
                            Ingresos=("Venta_num", "sum"),
                            Ganancia=("Ganancia_num", "sum"),
                        )
                    else:
                        df_agrupado = pd.DataFrame(columns=["SKU_limpio", "Piezas_Vendidas", "Ingresos", "Ganancia"])

                    # Cruzar contra TODO el catálogo para detectar los que vendieron 0
                    df_base = df_catalogo[["SKU", "Producto", "Stock"]].copy() if "Stock" in df_catalogo.columns else df_catalogo[["SKU", "Producto"]].copy()
                    df_base["SKU_limpio"] = df_base["SKU"].astype(str).str.strip()

                    df_cruce = df_base.merge(df_agrupado, on="SKU_limpio", how="left")
                    df_cruce["Piezas_Vendidas"] = df_cruce["Piezas_Vendidas"].fillna(0.0)
                    df_cruce["Ingresos"] = df_cruce["Ingresos"].fillna(0.0)
                    df_cruce["Ganancia"] = df_cruce["Ganancia"].fillna(0.0)

                    # Clasificación automática
                    def _clasificar(pzas):
                        if pzas <= 0:
                            return "❄️ Sin ventas (Evaluar quitar)"
                        elif pzas <= umbral_baja:
                            return "🟡 Baja rotación (Promocionar)"
                        elif pzas >= 10:
                            return "🔥 Estrella (Resurtir)"
                        else:
                            return "✅ Movimiento normal"

                    df_cruce["Estado_Estanteria"] = df_cruce["Piezas_Vendidas"].apply(_clasificar)
                    df_cruce = df_cruce.drop(columns=["SKU_limpio"], errors="ignore")

                    # Métricas resumen
                    sin_ventas = int((df_cruce["Piezas_Vendidas"] <= 0).sum())
                    baja_rot = int(((df_cruce["Piezas_Vendidas"] > 0) & (df_cruce["Piezas_Vendidas"] <= umbral_baja)).sum())
                    con_mov = int((df_cruce["Piezas_Vendidas"] > umbral_baja).sum())

                    km1, km2, km3 = st.columns(3)
                    km1.metric("🔥 Con buen movimiento", f"{con_mov} prod.")
                    km2.metric("🟡 Baja rotación", f"{baja_rot} prod.")
                    km3.metric("❄️ Sin ventas en el periodo", f"{sin_ventas} prod.")

                    # --- GRÁFICOS DINÁMICOS CON PLOTLY ---
                    st.markdown("---")
                    st.markdown("#### 📊 Gráficos Dinámicos de Rendimiento")
                    col_g1, col_g2 = st.columns([1.4, 1])

                    with col_g1:
                        metrica_graf = st.radio(
                            "Ver Top 10 por:",
                            ["Piezas_Vendidas", "Ingresos", "Ganancia"],
                            horizontal=True,
                            key="radio_metrica_rend"
                        )
                        df_top10 = df_cruce[df_cruce["Piezas_Vendidas"] > 0].sort_values(
                            by=metrica_graf, ascending=False
                        ).head(10).sort_values(by=metrica_graf, ascending=True)

                        if not df_top10.empty:
                            fig_bar = px.bar(
                                df_top10,
                                x=metrica_graf,
                                y="Producto",
                                orientation="h",
                                color="Estado_Estanteria",
                                text_auto=".2s" if metrica_graf != "Piezas_Vendidas" else True,
                                hover_data=["SKU", "Piezas_Vendidas", "Ingresos", "Ganancia"],
                                title=f"Top 10 Productos ({metrica_graf.replace('_', ' ')})",
                            )
                            fig_bar.update_layout(
                                height=420,
                                margin=dict(l=10, r=10, t=40, b=10),
                                legend_title_text="Estado",
                                yaxis_title="",
                            )
                            st.plotly_chart(fig_bar, use_container_width=True)
                        else:
                            st.info("Sin ventas en este periodo para graficar.")

                    with col_g2:
                        conteo_estados = df_cruce["Estado_Estanteria"].value_counts().reset_index()
                        conteo_estados.columns = ["Estado", "Cantidad"]

                        fig_pie = px.pie(
                            conteo_estados,
                            values="Cantidad",
                            names="Estado",
                            hole=0.45,
                            color="Estado",
                            color_discrete_map={
                                "🔥 Estrella (Resurtir)": "#2e7d32",
                                "✅ Movimiento normal": "#1976d2",
                                "🟡 Baja rotación (Promocionar)": "#f9a825",
                                "❄️ Sin ventas (Evaluar quitar)": "#90a4ae",
                            },
                            title="Salud del Catálogo",
                        )
                        fig_pie.update_traces(textposition="inside", textinfo="percent+value")
                        fig_pie.update_layout(
                            height=420,
                            margin=dict(l=10, r=10, t=40, b=10),
                            showlegend=True,
                        )
                        st.plotly_chart(fig_pie, use_container_width=True)

                    st.markdown("---")
                    st.markdown("#### 🥇 Top: Lo más vendido del periodo")
                    df_top = df_cruce[df_cruce["Piezas_Vendidas"] > 0].sort_values(
                        by=["Piezas_Vendidas", "Ingresos"], ascending=[False, False]
                    )
                    if not df_top.empty:
                        st.dataframe(df_top, use_container_width=True, hide_index=True)
                    else:
                        st.info("No hay ventas registradas en este rango de fechas.")

                    st.markdown("#### 🧹 Candidatos para quitar de la estantería (0 o baja rotación)")
                    df_quitar = df_cruce[df_cruce["Piezas_Vendidas"] <= umbral_baja].sort_values(
                        by=["Piezas_Vendidas", "Producto"], ascending=[True, True]
                    )
                    if not df_quitar.empty:
                        st.dataframe(df_quitar, use_container_width=True, hide_index=True)
                    else:
                        st.success("🎉 ¡Todos los productos registrados tuvieron buena rotación en este periodo!")

                    csv_rend = df_cruce.sort_values(by="Piezas_Vendidas", ascending=False).to_csv(index=False).encode("utf-8")
                    st.download_button(
                        label="📥 Descargar Reporte de Rendimiento (CSV)",
                        data=csv_rend,
                        file_name=f"rendimiento_productos_{r_inicio}_al_{r_fin}.csv",
                        mime="text/csv",
                        use_container_width=True,
                    )
            except Exception as e:
                st.error(f"Error al generar reporte de rendimiento: {e}")

        with tab_deudas_prov:
            st.markdown("### 📑 Control de Cuentas por Pagar a Proveedores")
            if os.path.exists(COMPRAS_FILE):
                try:
                    df_compras = pd.read_csv(COMPRAS_FILE)
                    if not df_compras.empty:
                        deuda_total_prov = df_compras[df_compras["Estado"] == "Pendiente"]["Saldo_Adeudado"].sum()
                        st.metric("⚠️ Deuda Total Pendiente a Proveedores", f"${deuda_total_prov:,.2f} MXN")

                        st.markdown("---")
                        st.dataframe(df_compras, use_container_width=True)

                        st.markdown("### 💸 Registrar Abono o Pago a Proveedor")
                        proveedores_pendientes = df_compras[df_compras["Estado"] == "Pendiente"]["Proveedor"].unique().tolist()

                        if proveedores_pendientes:
                            prov_sel = st.selectbox("Selecciona Proveedor con adeudo:", proveedores_pendientes)
                            compras_prov = df_compras[(df_compras["Proveedor"] == prov_sel) & (df_compras["Estado"] == "Pendiente")]

                            opciones_compra_id = (
                                compras_prov["Fecha_Hora"].astype(str)
                                + " - " + compras_prov["Producto"].astype(str)
                                + " (Saldo: $" + compras_prov["Saldo_Adeudado"].astype(str) + ")"
                            )
                            compra_adeudar_str = st.selectbox("Selecciona la factura o compra:", opciones_compra_id)

                            if compra_adeudar_str:
                                idx_compra_real = opciones_compra_id[opciones_compra_id == compra_adeudar_str].index[0]
                                saldo_actual_linea = float(df_compras.loc[idx_compra_real, "Saldo_Adeudado"])

                                monto_abono = st.number_input("Monto a abonar ($):", min_value=0.0, max_value=saldo_actual_linea, value=saldo_actual_linea, step=50.0)

                                if st.button("✅ Aplicar Abono / Liquidar", use_container_width=True):
                                    nuevo_saldo = saldo_actual_linea - monto_abono
                                    df_compras.loc[idx_compra_real, "Saldo_Adeudado"] = nuevo_saldo
                                    df_compras.loc[idx_compra_real, "Monto_Pagado"] = float(df_compras.loc[idx_compra_real, "Monto_Pagado"]) + monto_abono
                                    if nuevo_saldo <= 0:
                                        df_compras.loc[idx_compra_real, "Estado"] = "Pagado"

                                    df_compras.to_csv(COMPRAS_FILE, index=False)
                                    st.success(f"¡Abono registrado correctamente! Saldo restante: ${nuevo_saldo:,.2f} MXN")
                                    st.rerun()
                        else:
                            st.success("🎉 ¡No hay deudas pendientes con proveedores actualmente!")
                    else:
                        st.info("No hay registros de compras.")
                except Exception as e:
                    st.error(f"Error al leer compras: {e}")
            else:
                st.info("No hay historial de compras registrado.")

        with tab_inventario:
            st.markdown("### 📦 Inventario General Valuado")
            if not df_catalogo.empty:
                df_inv = df_catalogo.copy()
                df_inv["Valor_Costo_Total"] = df_inv["Stock"] * df_inv["Costo"]
                df_inv["Valor_Venta_Total"] = df_inv["Stock"] * df_inv["Precio_Menudeo"]

                val_total_almacen = df_inv["Valor_Costo_Total"].sum()
                val_potencial_venta = df_inv["Valor_Venta_Total"].sum()

                c_inv1, c_inv2 = st.columns(2)
                c_inv1.metric("📦 Inversión en Almacén (Costo)", f"${val_total_almacen:,.2f} MXN")
                c_inv2.metric("🏷️ Valor Potencial de Venta (Menudeo)", f"${val_potencial_venta:,.2f} MXN")

                st.markdown("---")
                st.dataframe(df_inv, use_container_width=True)
            else:
                st.warning("El catálogo está vacío.")

        with tab_comparativa:
            st.markdown("### 📅 Comparativa Anual (Excel Histórico vs. Sistema)")
            st.caption("Adaptado a tu formato de Excel con columnas: concepto, monto, cantidad, total y mes.")

            HIST_FILE = "ventas_historicas_excel.csv"
            archivo_hist = st.file_uploader(
                "Sube tu Excel (.xlsx / .csv) de ventas anteriores:",
                type=["xlsx", "xls", "csv"],
                key="upload_hist_excel_ana"
            )

            def _limpiar_excel_ventas_ana(df_raw, anio_default):
                filas_limpias = []
                # Detectar columnas aunque tengan espacios o mayúsculas
                cols_norm = {str(c).strip().lower(): c for c in df_raw.columns}
                col_conc = cols_norm.get("concepto", df_raw.columns[0] if len(df_raw.columns) > 0 else None)
                col_monto = cols_norm.get("monto", df_raw.columns[1] if len(df_raw.columns) > 1 else None)
                col_cant = cols_norm.get("cantidad", df_raw.columns[2] if len(df_raw.columns) > 2 else None)
                col_total = cols_norm.get("total", df_raw.columns[3] if len(df_raw.columns) > 3 else None)
                col_mes = cols_norm.get("mes", df_raw.columns[4] if len(df_raw.columns) > 4 else None)

                for _, row in df_raw.iterrows():
                    conc = str(row[col_conc]).strip() if col_conc in df_raw.columns and pd.notna(row[col_conc]) else ""
                    mes_txt = str(row[col_mes]).strip() if col_mes in df_raw.columns and pd.notna(row[col_mes]) else ""

                    # Saltar encabezados repetidos, filas vacías, totales y "ENTREGADO"
                    if not conc or conc.lower() == "concepto" or "entregado" in conc.lower() or conc.lower() == "nan":
                        continue
                    if not mes_txt or mes_txt.lower() in ("mes", "nan"):
                        continue

                    try:
                        total_val = float(str(row[col_total]).replace("$", "").replace(",", "").strip())
                    except Exception:
                        continue

                    try:
                        cant_val = float(str(row[col_cant]).replace(",", "").strip())
                    except Exception:
                        cant_val = 1.0

                    # Detectar si el mes trae año escrito (ej. "Diciembre 2025")
                    anio_fila = int(anio_default)
                    for palabra in mes_txt.split():
                        if palabra.isdigit() and len(palabra) == 4:
                            anio_fila = int(palabra)
                            mes_txt = mes_txt.replace(palabra, "").strip()

                    filas_limpias.append({
                        "Año": str(anio_fila),
                        "Periodo_Mes": mes_txt.title(),
                        "Concepto": conc,
                        "Cantidad": cant_val,
                        "Total_Venta": total_val,
                        "Origen": "Excel Histórico",
                    })
                return pd.DataFrame(filas_limpias)

            if archivo_hist is not None:
                anio_sel = st.number_input(
                    "Año por defecto de este archivo:",
                    min_value=2020,
                    max_value=2035,
                    value=2025,
                    step=1,
                    key="num_anio_hist_excel"
                )
                if archivo_hist.name.lower().endswith(".csv"):
                    df_raw = pd.read_csv(archivo_hist, header=0)
                else:
                    df_raw = pd.read_excel(archivo_hist, header=0)

                df_preview = _limpiar_excel_ventas_ana(df_raw, anio_sel)
                if not df_preview.empty:
                    st.success(f"✅ Se detectaron **{len(df_preview)}** conceptos válidos por un total de **${df_preview['Total_Venta'].sum():,.2f} MXN**.")
                    st.dataframe(df_preview.head(10), use_container_width=True, hide_index=True)

                    if st.button("💾 Guardar / Agregar al histórico", type="primary", use_container_width=True):
                        if os.path.exists(HIST_FILE):
                            df_existente = pd.read_csv(HIST_FILE)
                            df_final = pd.concat([df_existente, df_preview], ignore_index=True).drop_duplicates()
                        else:
                            df_final = df_preview
                        df_final.to_csv(HIST_FILE, index=False)
                        st.success("¡Histórico guardado correctamente!")
                        st.rerun()
                else:
                    st.warning("No se encontraron filas con formato de ventas (concepto, total, mes).")

            # --- UNIR HISTÓRICO EXCEL + VENTAS NUEVAS DEL SISTEMA ---
            partes = []
            if os.path.exists(HIST_FILE):
                df_h = pd.read_csv(HIST_FILE)
                df_h["Año"] = df_h["Año"].astype(str)
                df_h["Total_Venta"] = pd.to_numeric(df_h["Total_Venta"], errors="coerce").fillna(0.0)
                partes.append(df_h[["Año", "Periodo_Mes", "Total_Venta", "Origen"]])

            df_sis = obtener_historial_ventas()
            if df_sis is not None and not df_sis.empty and "Fecha" in df_sis.columns:
                df_s = df_sis.copy()
                df_s["Fecha_dt"] = pd.to_datetime(df_s["Fecha"], errors="coerce")
                df_s = df_s.dropna(subset=["Fecha_dt"])
                nombres_mes = {
                    1: "Enero", 2: "Febrero", 3: "Marzo", 4: "Abril",
                    5: "Mayo", 6: "Junio", 7: "Julio", 8: "Agosto",
                    9: "Septiembre", 10: "Octubre", 11: "Noviembre", 12: "Diciembre"
                }
                df_s["Año"] = df_s["Fecha_dt"].dt.year.astype(str)
                df_s["Periodo_Mes"] = df_s["Fecha_dt"].dt.month.map(nombres_mes)
                df_s["Total_Venta"] = pd.to_numeric(df_s["Total_Venta"], errors="coerce").fillna(0.0)
                df_s["Origen"] = "Sistema"
                partes.append(df_s[["Año", "Periodo_Mes", "Total_Venta", "Origen"]])

            if partes:
                df_todo = pd.concat(partes, ignore_index=True)
                df_resumen_comp = df_todo.groupby(["Periodo_Mes", "Año"], as_index=False)["Total_Venta"].sum()

                fig_comp = px.bar(
                    df_resumen_comp,
                    x="Periodo_Mes",
                    y="Total_Venta",
                    color="Año",
                    barmode="group",
                    text_auto=".2s",
                    title="Comparativa de Ventas por Mes / Periodo entre Años",
                )
                fig_comp.update_layout(height=420, xaxis_title="Mes / Periodo", yaxis_title="Total Venta ($ MXN)")
                st.plotly_chart(fig_comp, use_container_width=True)

                st.markdown("#### 📊 Tabla Comparativa (Año vs Año)")
                tabla_piv = df_resumen_comp.pivot(index="Periodo_Mes", columns="Año", values="Total_Venta").fillna(0.0)
                st.dataframe(tabla_piv, use_container_width=True)

                # --- SUGERENCIA DE SURTIDO POR MES (INCLUYENDO ENERO 2026) ---
                if os.path.exists(HIST_FILE):
                    st.markdown("---")
                    st.markdown("### 🛒 ¿Qué surtir y qué quitar? (Basado en tu Excel histórico)")
                    df_h_det = pd.read_csv(HIST_FILE)
                    df_h_det["Año"] = df_h_det["Año"].astype(str)
                    df_h_det["Cantidad"] = pd.to_numeric(df_h_det["Cantidad"], errors="coerce").fillna(0.0)
                    df_h_det["Total_Venta"] = pd.to_numeric(df_h_det["Total_Venta"], errors="coerce").fillna(0.0)

                    periodos_disp = sorted(df_h_det["Periodo_Mes"].dropna().unique().tolist())
                    anios_disp = sorted(df_h_det["Año"].dropna().unique().tolist())

                    cs1, cs2, cs3 = st.columns(3)
                    with cs1:
                        anio_base = st.selectbox("Año a revisar:", anios_disp, index=len(anios_disp) - 1, key="sel_anio_surtido")
                    with cs2:
                        idx_ene = periodos_disp.index("Enero") if "Enero" in periodos_disp else 0
                        mes_base = st.selectbox("Mes a revisar:", periodos_disp, index=idx_ene, key="sel_mes_surtido")
                    with cs3:
                        min_pzas_surtir = st.number_input("Mínimo piezas para surtir fuerte:", min_value=1, max_value=50, value=3, step=1, key="num_min_surtir")

                    df_mes_hist = df_h_det[
                        (df_h_det["Año"] == anio_base) & (df_h_det["Periodo_Mes"] == mes_base)
                    ].copy()

                    if not df_mes_hist.empty:
                        df_sug = df_mes_hist.groupby("Concepto", as_index=False).agg(
                            Piezas_Vendidas=("Cantidad", "sum"),
                            Venta_Total=("Total_Venta", "sum"),
                        ).sort_values(by=["Piezas_Vendidas", "Venta_Total"], ascending=[False, False])

                        def _accion_surtido(pzas):
                            if pzas >= min_pzas_surtir:
                                return "🔥 Surtir fuerte"
                            elif pzas == 2:
                                return "🟡 Mantener / Surtir poco"
                            else:
                                return "🧹 Evaluar quitar (solo 1 pza)"

                        df_sug["Accion_Sugerida"] = df_sug["Piezas_Vendidas"].apply(_accion_surtido)

                        st.caption(f"Mostrando **{len(df_sug)}** artículos vendidos en **{mes_base} {anio_base}**.")
                        st.dataframe(df_sug, use_container_width=True, hide_index=True)

                        # --- BOTÓN PARA IMPRIMIR / GUARDAR EN PDF LA LISTA DE SURTIDO ---
                        filas_sug_html = ""
                        for _, r_s in df_sug.iterrows():
                            pzas_s = float(r_s["Piezas_Vendidas"])
                            pzas_txt = f"{int(pzas_s)}" if pzas_s.is_integer() else f"{pzas_s:.2f}"
                            filas_sug_html += (
                                f"<tr>"
                                f"<td>{r_s['Concepto']}</td>"
                                f"<td style='text-align:center;'>{pzas_txt}</td>"
                                f"<td style='text-align:right;'>${float(r_s['Venta_Total']):,.2f}</td>"
                                f"<td style='text-align:center;'>{r_s['Accion_Sugerida']}</td>"
                                f"</tr>"
                            )

                        html_imp_sug = f"""
                        <div style="font-family: Arial, sans-serif; background: #fff; padding: 14px; border: 1px solid #ddd; border-radius: 8px; color: #000;">
                            <div style="text-align:center; font-weight:bold; font-size:15px;">TEXTILES CONCEPCION</div>
                            <div style="text-align:center; font-size:12px;">LISTA DE SURTIDO Y DEPURACIÓN ({mes_base} {anio_base})</div>
                            <div style="text-align:center; font-size:11px; color:#555;">Total de artículos: {len(df_sug)} | Mínimo para surtir fuerte: {min_pzas_surtir} pzas</div>
                            <hr style="border-top: 1px solid #000;">
                            <table style="width:100%; border-collapse:collapse; font-size:11px;">
                                <thead>
                                    <tr style="border-bottom: 1px solid #000; background:#f2f2f2;">
                                        <th style="text-align:left; padding:4px;">Concepto</th>
                                        <th style="text-align:center; padding:4px;">Piezas</th>
                                        <th style="text-align:right; padding:4px;">Venta Total</th>
                                        <th style="text-align:center; padding:4px;">Acción Sugerida</th>
                                    </tr>
                                </thead>
                                <tbody>
                                    {filas_sug_html}
                                </tbody>
                            </table>
                            <br>
                            <div style="text-align:center;">
                                <button onclick="window.print()" style="padding:10px 18px; background:#1976d2; color:#fff; border:none; border-radius:6px; font-weight:bold; cursor:pointer;">
                                    🖨️ Imprimir / Guardar PDF
                                </button>
                            </div>
                        </div>
                        """
                        with st.expander("🖨️ Vista lista para imprimir / guardar en PDF", expanded=False):
                            components.html(html_imp_sug, height=min(550, 180 + len(df_sug) * 26), scrolling=True)

                        csv_sug = df_sug.to_csv(index=False).encode("utf-8")
                        st.download_button(
                            label=f"📥 Descargar lista de surtido {mes_base} {anio_base} (CSV)",
                            data=csv_sug,
                            file_name=f"lista_surtido_{mes_base}_{anio_base}.csv",
                            mime="text/csv",
                            use_container_width=True,
                        )
                    else:
                        st.info(f"Aún no hay registros guardados para {mes_base} {anio_base}.")

                if os.path.exists(HIST_FILE):
                    if st.button("🗑️ Borrar histórico Excel guardado", type="secondary"):
                        os.remove(HIST_FILE)
                        st.rerun()
            else:
                st.info("Sube tu Excel de ventas anteriores para comenzar a comparar con el sistema.")
