import streamlit as st
import pandas as pd
from .base_datos import (
    obtener_clientes_recurrentes_lista,
    guardar_cliente_recurrente,
    eliminar_cliente_recurrente,
    obtener_historial_ventas,
    conectar_db,
)


def _normalizar_columna_ticket(df):
    if df is None or df.empty:
        return None
    for col in df.columns:
        c_norm = str(col).strip().lower().replace(" ", "_")
        if c_norm in ("numero_ticket", "folio", "ticket", "no_ticket", "num_ticket"):
            return col
    return None


def _obtener_resumen_clientes(recurrentes_actuales):
    """Une clientes recurrentes + clientes agregados en Ventas + tabla clientes + historial de ventas."""
    set_rec = {str(c).strip().lower() for c in (recurrentes_actuales or []) if str(c).strip()}
    stats = {}

    def _asegurar(nombre_raw):
        nombre = str(nombre_raw).strip()
        if not nombre or nombre.lower() in ("nan", "none", "público general"):
            return None
        clave = nombre.lower()
        if clave not in stats:
            stats[clave] = {
                "Cliente": nombre,
                "Visitas": 0,
                "Total_Facturado": 0.0,
                "Tickets": set(),
                "En_Lista_Preferente": clave in set_rec,
            }
        return clave

    # 1. Asegurar todos los que ya están en la lista preferente
    for c in recurrentes_actuales or []:
        _asegurar(c)

    # 1b. Incluir clientes recién agregados en esta sesión desde Ventas
    for c in st.session_state.get("clientes_nuevos_sesion", []):
        _asegurar(c)

    # 1c. Incluir clientes guardados en la tabla 'clientes' (si existe en Turso/SQLite)
    try:
        tipo, conn = conectar_db()
        if tipo == "turso":
            rs = conn.execute("SELECT Nombre FROM clientes;")
            for row in rs.rows:
                _asegurar(row[0])
        else:
            cur = conn.cursor()
            cur.execute("SELECT Nombre FROM clientes;")
            for row in cur.fetchall():
                _asegurar(row[0])
    except Exception:
        pass

    # 2. Sumar visitas y facturación desde el historial de ventas
    try:
        df_hist = obtener_historial_ventas()
        if df_hist is not None and not df_hist.empty and "Cliente" in df_hist.columns:
            col_tk = _normalizar_columna_ticket(df_hist)
            for idx, row in df_hist.iterrows():
                clave = _asegurar(row.get("Cliente", ""))
                if not clave:
                    continue
                total_v = float(pd.to_numeric(row.get("Total_Venta", 0.0), errors="coerce") or 0.0)
                stats[clave]["Total_Facturado"] += total_v
                folio = str(row.get(col_tk, f"row_{idx}")).strip() if col_tk else f"row_{idx}"
                stats[clave]["Tickets"].add(folio)
    except Exception:
        pass

    filas = []
    for data in stats.values():
        visitas = len(data["Tickets"])
        filas.append({
            "Cliente": data["Cliente"],
            "Visitas": visitas,
            "Total_Facturado": float(data["Total_Facturado"]),
            "Estatus": "⭐ Preferente (Mayoreo 1)" if data["En_Lista_Preferente"] else "👤 Regular",
            "En_Lista": data["En_Lista_Preferente"],
        })

    if not filas:
        return pd.DataFrame(columns=["Cliente", "Visitas", "Total_Facturado", "Estatus", "En_Lista"])

    df = pd.DataFrame(filas)
    return df.sort_values(by=["En_Lista", "Visitas", "Total_Facturado"], ascending=[False, False, False]).reset_index(drop=True)


def mostrar(acceso_propietaria):
    if not acceso_propietaria:
        st.error("⛔ Acceso denegado. Esta sección requiere la contraseña de Propietaria.")
        return

    st.title("⭐ Gestión de Clientes Recurrentes Preferentes")
    st.info("Los clientes registrados aquí obtienen automáticamente **Precio Mayoreo Nivel 1** desde la primera pieza al registrar sus ventas.")

    recurrentes_actuales = obtener_clientes_recurrentes_lista() or []
    df_resumen = _obtener_resumen_clientes(recurrentes_actuales)

    # --- MÉTRICAS RÁPIDAS ---
    c_m1, c_m2 = st.columns(2)
    c_m1.metric("⭐ Clientes Preferentes", len(recurrentes_actuales))
    clientes_regulares = df_resumen[~df_resumen["En_Lista"]] if not df_resumen.empty else pd.DataFrame()
    c_m2.metric("👤 Otros Clientes Registrados", len(clientes_regulares))

    st.divider()

    col_reg1, col_reg2 = st.columns(2)

    with col_reg1:
        st.markdown("### ➕ Dar de Alta Cliente Preferente")
        nuevo_nombre_cte = st.text_input("Nombre o Negocio del Cliente:", key="input_nuevo_rec")
        if st.button("💾 Guardar en Lista Preferente", type="primary", use_container_width=True):
            if guardar_cliente_recurrente(nuevo_nombre_cte):
                st.success(f"¡Cliente '{nuevo_nombre_cte.strip()}' agregado exitosamente a la lista preferente!")
                st.rerun()
            else:
                st.warning("El nombre está vacío o ya se encuentra registrado.")

        # Promover rápido a un cliente que ya compró antes o se dio de alta en Ventas
        if not clientes_regulares.empty:
            st.markdown("---")
            st.markdown("#### 🚀 Promover Cliente Existente")
            opciones_prom = clientes_regulares["Cliente"].tolist()
            cte_promover = st.selectbox("Selecciona un cliente existente:", opciones_prom, key="sel_promover_cte")
            if st.button("⭐ Hacer Preferente (Mayoreo 1)", use_container_width=True):
                if guardar_cliente_recurrente(cte_promover):
                    st.success(f"'{cte_promover}' ahora es Cliente Preferente.")
                    st.rerun()
                else:
                    st.warning("No se pudo agregar o ya estaba en la lista.")

    with col_reg2:
        st.markdown("### 🗑️ Quitar de Lista Preferente")
        if recurrentes_actuales:
            cte_a_borrar = st.selectbox("Selecciona cliente a eliminar de recurrentes:", recurrentes_actuales)
            if st.button("🗑️ Eliminar de la Lista Preferente", use_container_width=True):
                if eliminar_cliente_recurrente(cte_a_borrar):
                    st.success(f"Cliente '{cte_a_borrar}' eliminado de la lista preferente.")
                    st.rerun()
                else:
                    st.error("No se pudo eliminar el cliente.")
        else:
            st.info("No hay clientes recurrentes guardados actualmente.")

    # --- TABLA COMPLETA DE TODOS LOS CLIENTES ---
    st.divider()
    st.markdown("### 📋 Lista Completa de Clientes")
    filtro_cli = st.text_input("🔍 Buscar cliente en la tabla:", placeholder="Escribe un nombre...", key="filtro_tabla_rec")

    df_vista = df_resumen.copy()
    if filtro_cli.strip() and not df_vista.empty:
        df_vista = df_vista[df_vista["Cliente"].str.contains(filtro_cli.strip(), case=False, na=False)]

    if not df_vista.empty:
        st.dataframe(
            df_vista[["Cliente", "Estatus", "Visitas"]],
            use_container_width=True,
            hide_index=True,
        )
    else:
        st.caption("No hay clientes que coincidan con la búsqueda.")
