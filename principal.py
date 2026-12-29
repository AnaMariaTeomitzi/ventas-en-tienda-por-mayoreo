import streamlit as st
import pandas as pd
import time
from datetime import datetime, timedelta
import extra_streamlit_components as stx

# Importar funciones desde la carpeta modulos
from modulos.base_datos import (
    obtener_catalogo,
    CATALOGO_FILE,
    HISTORIAL_COSTOS_FILE,
    VENTAS_FILE,
    COMPRAS_FILE,
    limpiar_y_preparar_catalogo,
    registrar_en_historial,
    obtener_umbrales_mayoreo,
    guardar_umbrales_mayoreo,
)
from modulos.usuarios_db import inicializar_usuario_admin_por_defecto, verificar_credenciales

# Importar módulos de secciones (incluyendo config_impresora)
from modulos import catalogo, ventas, devoluciones, compras, reportes, clientes_historial, clientes_recurrentes, gestion_usuarios, config_impresora

st.set_page_config(page_title="Sistema de Ventas - Textiles Concepcion", layout="wide")

# Asegurar usuario admin inicial
inicializar_usuario_admin_por_defecto()

# --- GESTOR DE COOKIES PARA PERSISTENCIA EN CELULAR Y PC (10 HORAS) ---
cookie_manager = stx.CookieManager(key="cookies_sesion_textiles")

# --- ESTADO DE SESIÓN EN STREAMLIT ---
if "autenticado" not in st.session_state:
    st.session_state.autenticado = False
    st.session_state.usuario = ""
    st.session_state.rol = ""
    st.session_state.sucursal = ""

# --- RESTAURAR SESIÓN DESDE COOKIE (SI NO HA EXPIRADO) ---
if not st.session_state.autenticado:
    cookies = cookie_manager.get_all()
    if cookies is None:
        st.info("⏳ Verificando sesión...")
        st.stop()

    c_user = cookies.get("tx_usuario")
    c_rol = cookies.get("tx_rol")
    c_suc = cookies.get("tx_sucursal")
    if c_user and c_rol and c_suc:
        st.session_state.autenticado = True
        st.session_state.usuario = c_user
        st.session_state.rol = c_rol
        st.session_state.sucursal = c_suc
        st.rerun()

# --- PANTALLA DE ACCESO (SI NO HA INICIADO SESIÓN) ---
if not st.session_state.autenticado:
    st.title("🔒 Textiles Concepcion - Control Textil")
    st.subheader("Acceso Restringido a Personal Autorizado")
    
    col1, col2, col3 = st.columns([1, 2, 1])
    with col2:
        with st.form("form_login"):
            st.write("Por favor, ingresa tus credenciales:")
            input_user = st.text_input("Usuario").strip()
            input_pass = st.text_input("Contraseña", type="password")
            submit_login = st.form_submit_button("Iniciar Sesión", type="primary")

            if submit_login:
                rol_verificado, sucursal_verificada = verificar_credenciales(input_user, input_pass)
                if rol_verificado:
                    expira = datetime.now() + timedelta(hours=10)
                    cookie_manager.set("tx_usuario", input_user, expires_at=expira, key="set_u")
                    cookie_manager.set("tx_rol", rol_verificado, expires_at=expira, key="set_r")
                    cookie_manager.set("tx_sucursal", sucursal_verificada, expires_at=expira, key="set_s")

                    st.session_state.autenticado = True
                    st.session_state.usuario = input_user
                    st.session_state.rol = rol_verificado
                    st.session_state.sucursal = sucursal_verificada
                    st.success("¡Acceso concedido!")
                    time.sleep(0.5)
                    st.rerun()
                else:
                    st.error("Usuario, contraseña incorrectos o cuenta desactivada.")
    
    st.stop()

# =========================================================================
# A PARTIR DE AQUÍ, SOLO SE MUESTRA EL SISTEMA SI YA INICIÓ SESIÓN
# =========================================================================

usuario_actual = st.session_state.usuario
rol_usuario = st.session_state.rol
sucursal_usuario = st.session_state.sucursal
acceso_propietaria = (rol_usuario == "Propietaria (Dueña)")

# --- SIDEBAR: MENÚ Y CONFIGURACIÓN ---
st.sidebar.title("📌 Menú Principal")
st.sidebar.success(f"👤 Sesión: {usuario_actual}\n📍 Sucursal: {sucursal_usuario}\n🛡️ Rol: {rol_usuario}")

if st.sidebar.button("🚪 Cerrar Sesión", type="secondary"):
    cookie_manager.delete("tx_usuario", key="del_u")
    cookie_manager.delete("tx_rol", key="del_r")
    cookie_manager.delete("tx_sucursal", key="del_s")
    st.session_state.autenticado = False
    st.session_state.usuario = ""
    st.session_state.rol = ""
    st.session_state.sucursal = ""
    time.sleep(0.5)
    st.rerun()

st.sidebar.divider()

# --- SUCURSALES ACTUALIZADAS (TEXTILES ANITA MARÍA POR DEFECTO) ---
SUCURSALES_DISPONIBLES = ["Textiles Anita María", "Tienda Ixcotla", "Tienda Santa Ana", "Textiles Ruiz"]

if acceso_propietaria:
    st.sidebar.subheader("🏪 Sucursal Activa (Dueña)")
    sucursal_activa = st.sidebar.selectbox("Selecciona sucursal de trabajo:", SUCURSALES_DISPONIBLES, index=0)
    
    opciones_disponibles = [
        "📦 Catálogo y Excel", 
        "🛒 Registrar Venta", 
        "🔄 Registrar Devolución",
        "📥 Registrar Compra / Proveedor", 
        "📊 Reportes y Deudas",
        "👥 Historial por Cliente",
        "⭐ Gestión Clientes Recurrentes",
        "👥 Gestión de Usuarios",
        "⚙️ Configuración Impresora"
    ]
else:
    # Si es empleado, opera estrictamente en su sucursal asignada
    sucursal_activa = sucursal_usuario if sucursal_usuario in SUCURSALES_DISPONIBLES else "Textiles Anita María"
    st.sidebar.info(f"📍 Operando en: **{sucursal_activa}**")
    
    opciones_disponibles = [
        "📦 Catálogo y Excel", 
        "🛒 Registrar Venta", 
        "🔄 Registrar Devolución"
    ]

opcion_menu = st.sidebar.radio("Selecciona una sección:", opciones_disponibles)

st.sidebar.divider()
st.sidebar.header("⚙️ Umbrales de Mayoreo ($)")

# Cargar siempre los valores reales guardados en la base de datos
m1_guardado, m2_guardado, esp_guardado = obtener_umbrales_mayoreo()

if acceso_propietaria:
    editar_umbrales = st.sidebar.toggle("🔓 Desbloquear umbrales", value=False)
    monto_mayoreo_1 = st.sidebar.number_input("Mayoreo 1 desde:", value=m1_guardado, step=100.0, disabled=not editar_umbrales)
    monto_mayoreo_2 = st.sidebar.number_input("Mayoreo 2 desde:", value=m2_guardado, step=100.0, disabled=not editar_umbrales)
    monto_especial = st.sidebar.number_input("Precio Especial desde:", value=esp_guardado, step=100.0, disabled=not editar_umbrales)
    if not editar_umbrales:
        st.sidebar.caption("🔒 Bloqueados para evitar cambios por error.")
    else:
        if st.sidebar.button("💾 Guardar umbrales", type="primary", use_container_width=True):
            if guardar_umbrales_mayoreo(monto_mayoreo_1, monto_mayoreo_2, monto_especial):
                st.sidebar.success("✅ Umbrales guardados en la base de datos.")
                time.sleep(0.5)
                st.rerun()
else:
    monto_mayoreo_1 = m1_guardado
    monto_mayoreo_2 = m2_guardado
    monto_especial = esp_guardado
    st.sidebar.info(f"🔒 Umbrales actuales:\n- M1: ${monto_mayoreo_1:,.0f}\n- M2: ${monto_mayoreo_2:,.0f}\n- Esp: ${monto_especial:,.0f}")

# Cargar catálogo actual
df_catalogo = obtener_catalogo()

# --- ENRUTAMIENTO A MÓDULOS ---
if opcion_menu == "📦 Catálogo y Excel":
    catalogo.mostrar(df_catalogo, acceso_propietaria)

elif opcion_menu == "🛒 Registrar Venta":
    ventas.mostrar(df_catalogo, monto_mayoreo_1, monto_mayoreo_2, monto_especial, sucursal_activa)

elif opcion_menu == "🔄 Registrar Devolución":
    devoluciones.mostrar()

elif opcion_menu == "📥 Registrar Compra / Proveedor":
    compras.mostrar(df_catalogo, acceso_propietaria)

elif opcion_menu == "📊 Reportes y Deudas":
    reportes.mostrar(df_catalogo, acceso_propietaria)

elif opcion_menu == "👥 Historial por Cliente":
    clientes_historial.mostrar(acceso_propietaria)
    
elif opcion_menu == "⚙️ Configuración Impresora":
    config_impresora.mostrar()

elif opcion_menu == "⭐ Gestión Clientes Recurrentes":
    clientes_recurrentes.mostrar(acceso_propietaria)

elif opcion_menu == "👥 Gestión de Usuarios":
    if acceso_propietaria:
        gestion_usuarios.mostrar()
    else:
        st.warning("Acceso restringido.")
