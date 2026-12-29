import pandas as pd
from datetime import datetime
import os
import json
import sqlite3
import streamlit as st

@st.cache_resource
def conectar_db():
    """Conecta a Turso de forma segura; si falla o la red tarda, usa SQLite local."""
    try:
        import libsql_client
        turso_url = st.secrets.get("TURSO_URL", "")
        turso_token = st.secrets.get("TURSO_AUTH_TOKEN", "")
        
        if turso_url and turso_token:
            url_http = turso_url.replace("libsql://", "https://")
            client = libsql_client.create_client_sync(url=url_http, auth_token=turso_token)
            return ("turso", client)
    except Exception as e:
        st.warning(f"Aviso: No se pudo conectar a Turso ({e}), usando base de datos local SQLite.")
    
    conn = sqlite3.connect("textiles_local.db", check_same_thread=False)
    return ("sqlite", conn)

def _asegurar_columnas_ventas(tipo, conn):
    """Agrega Numero_Ticket y Atendido_Por a registro_ventas si la tabla ya existía sin ellas."""
    columnas_nuevas = [
        ("Numero_Ticket", "TEXT"),
        ("Atendido_Por", "TEXT"),
    ]
    for col_name, col_type in columnas_nuevas:
        try:
            if tipo == "turso":
                conn.execute(f"ALTER TABLE registro_ventas ADD COLUMN {col_name} {col_type};")
            else:
                cur = conn.cursor()
                cur.execute(f"ALTER TABLE registro_ventas ADD COLUMN {col_name} {col_type};")
                conn.commit()
        except Exception:
            # Si ya existe la columna, SQLite/Turso lanza error y simplemente lo ignoramos
            pass

def _asegurar_tabla_carrito_temporal(tipo, conn):
    """Crea la tabla carrito_temporal si no existe."""
    sql = """
        CREATE TABLE IF NOT EXISTS carrito_temporal (
            Usuario TEXT PRIMARY KEY,
            Cliente TEXT,
            Carrito_JSON TEXT,
            Actualizado TEXT
        );
    """
    if tipo == "turso":
        conn.execute(sql)
    else:
        conn.cursor().execute(sql)
        conn.commit()

def _asegurar_tabla_entregas_dinero(tipo, conn):
    """Crea la tabla entregas_dinero si no existe."""
    sql = """
        CREATE TABLE IF NOT EXISTS entregas_dinero (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            Fecha_Inicio TEXT,
            Fecha_Fin TEXT,
            Sucursal TEXT,
            Total_Periodo REAL,
            Monto_Entregado REAL,
            Estado TEXT,
            Notas TEXT,
            Registrado_Por TEXT,
            Fecha_Registro TEXT
        );
    """
    if tipo == "turso":
        conn.execute(sql)
    else:
        conn.cursor().execute(sql)
        conn.commit()

def _asegurar_tabla_configuracion(tipo, conn):
    """Crea la tabla configuracion si no existe."""
    sql = """
        CREATE TABLE IF NOT EXISTS configuracion (
            Clave TEXT PRIMARY KEY,
            Valor TEXT
        );
    """
    if tipo == "turso":
        conn.execute(sql)
    else:
        conn.cursor().execute(sql)
        conn.commit()

def inicializar_tablas():
    """Crea las tablas necesarias y asegura las columnas nuevas sin borrar datos."""
    tipo, conn = conectar_db()
    try:
        if tipo == "turso":
            conn.execute("""
                CREATE TABLE IF NOT EXISTS catalogo_productos (
                    SKU TEXT PRIMARY KEY,
                    Producto TEXT,
                    Costo REAL,
                    Precio_Menudeo REAL,
                    Precio_Mayoreo_1 REAL,
                    Precio_Mayoreo_2 REAL,
                    Precio_Especial REAL,
                    Stock INTEGER
                );
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS registro_ventas (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    Fecha TEXT,
                    Sucursal TEXT,
                    Cliente TEXT,
                    Numero_Ticket TEXT,
                    SKU TEXT,
                    Producto TEXT,
                    Nivel_Precio TEXT,
                    Precio_Unitario REAL,
                    Costo_Unitario REAL,
                    Cantidad REAL,
                    Total_Venta REAL,
                    Costo_Total REAL,
                    Ganancia REAL,
                    Fecha_Hora TEXT,
                    Tipo_Operacion TEXT,
                    Metodo_Pago TEXT,
                    Monto_Recibido REAL,
                    Cambio REAL,
                    Referencia TEXT,
                    Atendido_Por TEXT
                );
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS clientes_recurrentes (
                    Cliente TEXT PRIMARY KEY
                );
            """)
        else:
            cursor = conn.cursor()
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS catalogo_productos (
                    SKU TEXT PRIMARY KEY,
                    Producto TEXT,
                    Costo REAL,
                    Precio_Menudeo REAL,
                    Precio_Mayoreo_1 REAL,
                    Precio_Mayoreo_2 REAL,
                    Precio_Especial REAL,
                    Stock INTEGER
                );
            """)
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS registro_ventas (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    Fecha TEXT,
                    Sucursal TEXT,
                    Cliente TEXT,
                    Numero_Ticket TEXT,
                    SKU TEXT,
                    Producto TEXT,
                    Nivel_Precio TEXT,
                    Precio_Unitario REAL,
                    Costo_Unitario REAL,
                    Cantidad REAL,
                    Total_Venta REAL,
                    Costo_Total REAL,
                    Ganancia REAL,
                    Fecha_Hora TEXT,
                    Tipo_Operacion TEXT,
                    Metodo_Pago TEXT,
                    Monto_Recibido REAL,
                    Cambio REAL,
                    Referencia TEXT,
                    Atendido_Por TEXT
                );
            """)
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS clientes_recurrentes (
                    Cliente TEXT PRIMARY KEY
                );
            """)
            conn.commit()
        _asegurar_columnas_ventas(tipo, conn)
        _asegurar_tabla_carrito_temporal(tipo, conn)
        _asegurar_tabla_entregas_dinero(tipo, conn)
        _asegurar_tabla_configuracion(tipo, conn)
    except Exception as e:
        st.error(f"Error al inicializar tablas: {e}")

# Definición de archivos y variables de respaldo
CATALOGO_FILE = "catalogo_productos.csv"
CLIENTES_RECURRENTES_FILE = "clientes_recurrentes.csv"
HISTORIAL_COSTOS_FILE = "historial_costos.csv"
VENTAS_FILE = "registro_ventas.csv"
COMPRAS_FILE = "compras.csv"

def leer_archivo_catalogo(archivo_subido):
    """Lee un archivo subido detectando automáticamente si es Excel o CSV."""
    if archivo_subido is None:
        return None
    if isinstance(archivo_subido, pd.DataFrame):
        return archivo_subido
    try:
        nombre = getattr(archivo_subido, "name", "").lower()
        if nombre.endswith('.csv'):
            try:
                return pd.read_csv(archivo_subido, encoding='utf-8')
            except Exception:
                archivo_subido.seek(0)
                return pd.read_csv(archivo_subido, encoding='latin1')
        else:
            return pd.read_excel(archivo_subido)
    except Exception as e:
        st.error(f"Error al leer el archivo: {e}")
        return None

def limpiar_y_preparar_catalogo(df):
    if isinstance(df, pd.DataFrame):
        df = df.dropna(how='all', axis=1).dropna(how='all', axis=0)
        df = df.loc[:, ~df.columns.str.contains('^Unnamed', case=False, na=False)]
        df = df.reset_index(drop=True)

    num_cols = df.shape[1]
    
    df_nuevo = pd.DataFrame()
    df_nuevo['SKU'] = [f"P{i+1:03d}" for i in range(len(df))]
    df_nuevo['Producto'] = df.iloc[:, 0].astype(str).str.strip() if num_cols > 0 else ""
    df_nuevo['Costo'] = df.iloc[:, 1] if num_cols > 1 else 0.0
    df_nuevo['Precio_Menudeo'] = df.iloc[:, 2] if num_cols > 2 else 0.0
    df_nuevo['Precio_Mayoreo_1'] = df.iloc[:, 3] if num_cols > 3 else 0.0
    df_nuevo['Precio_Mayoreo_2'] = df.iloc[:, 4] if num_cols > 4 else 0.0
    df_nuevo['Precio_Especial'] = df.iloc[:, 5] if num_cols > 5 else 0.0
    df_nuevo['Stock'] = 100

    cols_num = ['Costo', 'Precio_Menudeo', 'Precio_Mayoreo_1', 'Precio_Mayoreo_2', 'Precio_Especial']
    for col in cols_num:
        serie = df_nuevo[col]
        if isinstance(serie, pd.DataFrame):
            serie = serie.iloc[:, 0]
        serie_limpia = serie.astype(str).str.replace('$', '', regex=False).str.replace(',', '', regex=False).str.strip()
        df_nuevo[col] = pd.to_numeric(serie_limpia, errors='coerce').fillna(0.0)

    return df_nuevo

def guardar_catalogo_db(input_data):
    tipo, conn = conectar_db()
    try:
        df = leer_archivo_catalogo(input_data)
        
        if df is None or getattr(df, 'empty', True):
            st.error("El archivo está vacío o no se pudo leer.")
            return False
            
        df = limpiar_y_preparar_catalogo(df)
        
        def to_scalar(val, default=0.0, is_int=False):
            if isinstance(val, pd.Series):
                val = val.iloc[0]
            try:
                num = pd.to_numeric(val, errors='coerce')
                if pd.isna(num):
                    return default
                return int(num) if is_int else float(num)
            except Exception:
                return str(val) if default == "" else default

        sku_col = df["SKU"]
        if isinstance(sku_col, pd.DataFrame):
            sku_col = sku_col.iloc[:, 0]
            
        sku_limpio = sku_col.astype(str).str.strip()
        sku_limpio = sku_limpio.apply(lambda x: x[:-2] if x.endswith('.0') else x)
        df["SKU"] = sku_limpio
        
        mask = (df["SKU"] != "") & (df["SKU"].str.lower() != "nan") & (df["SKU"].notna())
        df = df[mask]
        
        if df.empty:
            st.error("El archivo no contiene productos con un SKU válido para guardar.")
            return False

        if tipo == "turso":
            for _, row in df.iterrows():
                sku = str(to_scalar(row.get("SKU", ""), default="")).strip()
                producto = str(to_scalar(row.get("Producto", ""), default="")).strip()
                costo = to_scalar(row.get("Costo", 0.0), default=0.0)
                p_menudeo = to_scalar(row.get("Precio_Menudeo", 0.0), default=0.0)
                p_may1 = to_scalar(row.get("Precio_Mayoreo_1", 0.0), default=0.0)
                p_may2 = to_scalar(row.get("Precio_Mayoreo_2", 0.0), default=0.0)
                p_esp = to_scalar(row.get("Precio_Especial", 0.0), default=0.0)
                stock = to_scalar(row.get("Stock", 100), default=100, is_int=True)

                conn.execute(
                    "INSERT OR REPLACE INTO catalogo_productos (SKU, Producto, Costo, Precio_Menudeo, Precio_Mayoreo_1, Precio_Mayoreo_2, Precio_Especial, Stock) VALUES (?, ?, ?, ?, ?, ?, ?, ?);",
                    (sku, producto, costo, p_menudeo, p_may1, p_may2, p_esp, stock)
                )
        else:
            df.to_sql("catalogo_productos", conn, if_exists="replace", index=False)
            
        df.to_csv(CATALOGO_FILE, index=False)
            
        st.cache_data.clear()
        st.success("¡Catálogo actualizado con éxito!")
        st.rerun()
        return True
    except Exception as e:
        st.error(f"Error al guardar catálogo en la base de datos: {e}")
        return False

def limpiar_columna_numerica(serie):
    if isinstance(serie, pd.DataFrame):
        serie = serie.iloc[:, 0]
    if hasattr(serie, 'dtype') and serie.dtype == object:
        serie = serie.astype(str).str.replace('$', '', regex=False).str.replace(',', '', regex=False).str.strip()
    return pd.to_numeric(serie, errors='coerce').fillna(0.0)

def registrar_en_historial(df):
    pass

def cargar_catalogo_defecto():
    datos = {
        "SKU": ["PROD01", "PROD02", "PROD03"],
        "Producto": ["Juego de Sábanas Matrimonial", "Edredón Ligero Sabina", "Toalla Facial Sola Textil"],
        "Costo": [130.0, 240.0, 18.0],
        "Precio_Menudeo": [250.0, 450.0, 35.0],
        "Precio_Mayoreo_1": [220.0, 400.0, 30.0],
        "Precio_Mayoreo_2": [200.0, 370.0, 26.0],
        "Precio_Especial": [180.0, 340.0, 22.0],
        "Stock": [50, 30, 100]
    }
    return pd.DataFrame(datos)

def obtener_catalogo():
    inicializar_tablas()
    tipo, conn = conectar_db()
    try:
        if tipo == "turso":
            rs = conn.execute("SELECT * FROM catalogo_productos;")
            rows = rs.rows
            if not rows:
                df = cargar_catalogo_defecto()
                guardar_catalogo_db(df)
                return df
            return pd.DataFrame(rows, columns=rs.columns)
        else:
            df = pd.read_sql("SELECT * FROM catalogo_productos", conn)
            if df.empty:
                df = cargar_catalogo_defecto()
                guardar_catalogo_db(df)
            return df
    except Exception as e:
        st.error(f"Error al obtener catálogo de la BD: {e}")
        return cargar_catalogo_defecto()

def obtener_clientes_recurrentes_lista():
    tipo, conn = conectar_db()
    try:
        if tipo == "turso":
            rs = conn.execute("SELECT Cliente FROM clientes_recurrentes;")
            return [str(row[0]).strip() for row in rs.rows if row[0] and str(row[0]).strip()]
        else:
            df_cr = pd.read_sql("SELECT Cliente FROM clientes_recurrentes", conn)
            return [c.strip() for c in df_cr["Cliente"].dropna().unique().tolist() if c.strip()]
    except Exception:
        return []

def guardar_cliente_recurrente(nuevo_cliente):
    cliente_clean = nuevo_cliente.strip()
    if not cliente_clean:
        return False
    tipo, conn = conectar_db()
    try:
        if tipo == "turso":
            conn.execute("INSERT OR IGNORE INTO clientes_recurrentes (Cliente) VALUES (?);", (cliente_clean,))
        else:
            cursor = conn.cursor()
            cursor.execute("INSERT OR IGNORE INTO clientes_recurrentes (Cliente) VALUES (?);", (cliente_clean,))
            conn.commit()
        return True
    except Exception:
        return False

def eliminar_cliente_recurrente(cliente_eliminar):
    tipo, conn = conectar_db()
    try:
        if tipo == "turso":
            conn.execute("DELETE FROM clientes_recurrentes WHERE TRIM(LOWER(Cliente)) = TRIM(LOWER(?));", (cliente_eliminar.strip(),))
        else:
            cursor = conn.cursor()
            cursor.execute("DELETE FROM clientes_recurrentes WHERE TRIM(LOWER(Cliente)) = TRIM(LOWER(?));", (cliente_eliminar.strip(),))
            conn.commit()
        return True
    except Exception:
        return False

def guardar_venta_db(df_ventas):
    tipo, conn = conectar_db()
    try:
        _asegurar_columnas_ventas(tipo, conn)
        if tipo == "turso":
            for _, row in df_ventas.iterrows():
                conn.execute(
                    """INSERT INTO registro_ventas 
                    (Fecha, Sucursal, Cliente, Numero_Ticket, SKU, Producto, Nivel_Precio, Precio_Unitario, Costo_Unitario, Cantidad, Total_Venta, Costo_Total, Ganancia, Fecha_Hora, Tipo_Operacion, Metodo_Pago, Monto_Recibido, Cambio, Referencia, Atendido_Por) 
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);""",
                    (
                        str(row.get("Fecha", "")),
                        str(row.get("Sucursal", "")),
                        str(row.get("Cliente", "")),
                        str(row.get("Numero_Ticket", "")),
                        str(row.get("SKU", "")),
                        str(row.get("Producto", "")),
                        str(row.get("Nivel_Precio", "")),
                        float(row.get("Precio_Unitario", 0.0)),
                        float(row.get("Costo_Unitario", 0.0)),
                        float(row.get("Cantidad", 0.0)),
                        float(row.get("Total_Venta", 0.0)),
                        float(row.get("Costo_Total", 0.0)),
                        float(row.get("Ganancia", 0.0)),
                        str(row.get("Fecha_Hora", "")),
                        str(row.get("Tipo_Operacion", "")),
                        str(row.get("Metodo_Pago", "")),
                        float(row.get("Monto_Recibido", 0.0)),
                        float(row.get("Cambio", 0.0)),
                        str(row.get("Referencia", "")),
                        str(row.get("Atendido_Por", "Mostrador"))
                    )
                )
        else:
            df_ventas.to_sql("registro_ventas", conn, if_exists="append", index=False)
        return True
    except Exception as e:
        st.error(f"Error al guardar venta: {e}")
        return False

def obtener_historial_ventas():
    tipo, conn = conectar_db()
    try:
        if tipo == "turso":
            rs = conn.execute("SELECT * FROM registro_ventas;")
            rows = rs.rows
            if not rows:
                return pd.DataFrame()
            return pd.DataFrame(rows, columns=rs.columns)
        else:
            return pd.read_sql("SELECT * FROM registro_ventas", conn)
    except Exception:
        return pd.DataFrame()

def guardar_carrito_temporal(usuario, cliente, carrito_lista):
    """Guarda el carrito en curso en BD para que no se pierda al recargar."""
    if not usuario:
        return
    tipo, conn = conectar_db()
    try:
        _asegurar_tabla_carrito_temporal(tipo, conn)
        carrito_json = json.dumps(carrito_lista or [], ensure_ascii=False)
        ahora_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        if tipo == "turso":
            conn.execute(
                "INSERT OR REPLACE INTO carrito_temporal (Usuario, Cliente, Carrito_JSON, Actualizado) VALUES (?, ?, ?, ?);",
                (str(usuario).strip(), str(cliente or "Público General").strip(), carrito_json, ahora_str)
            )
        else:
            cur = conn.cursor()
            cur.execute(
                "INSERT OR REPLACE INTO carrito_temporal (Usuario, Cliente, Carrito_JSON, Actualizado) VALUES (?, ?, ?, ?);",
                (str(usuario).strip(), str(cliente or "Público General").strip(), carrito_json, ahora_str)
            )
            conn.commit()
    except Exception:
        pass

def cargar_carrito_temporal(usuario):
    """Recupera el último carrito guardado del usuario."""
    if not usuario:
        return None, []
    tipo, conn = conectar_db()
    try:
        _asegurar_tabla_carrito_temporal(tipo, conn)
        if tipo == "turso":
            rs = conn.execute(
                "SELECT Cliente, Carrito_JSON FROM carrito_temporal WHERE Usuario = ?;",
                (str(usuario).strip(),)
            )
            if rs.rows:
                return str(rs.rows[0][0] or "Público General"), json.loads(rs.rows[0][1] or "[]")
        else:
            cur = conn.cursor()
            cur.execute(
                "SELECT Cliente, Carrito_JSON FROM carrito_temporal WHERE Usuario = ?;",
                (str(usuario).strip(),)
            )
            row = cur.fetchone()
            if row:
                return str(row[0] or "Público General"), json.loads(row[1] or "[]")
    except Exception:
        pass
    return None, []

def limpiar_carrito_temporal(usuario):
    """Borra el respaldo cuando la venta se confirma o se vacía el carrito."""
    if not usuario:
        return
    tipo, conn = conectar_db()
    try:
        _asegurar_tabla_carrito_temporal(tipo, conn)
        if tipo == "turso":
            conn.execute("DELETE FROM carrito_temporal WHERE Usuario = ?;", (str(usuario).strip(),))
        else:
            cur = conn.cursor()
            cur.execute("DELETE FROM carrito_temporal WHERE Usuario = ?;", (str(usuario).strip(),))
            conn.commit()
    except Exception:
        pass

def registrar_entrega_dinero(fecha_inicio, fecha_fin, sucursal, total_periodo, monto_entregado, estado, notas, registrado_por):
    tipo, conn = conectar_db()
    try:
        _asegurar_tabla_entregas_dinero(tipo, conn)
        ahora_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        sql = """
            INSERT INTO entregas_dinero
            (Fecha_Inicio, Fecha_Fin, Sucursal, Total_Periodo, Monto_Entregado, Estado, Notas, Registrado_Por, Fecha_Registro)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);
        """
        params = (
            str(fecha_inicio),
            str(fecha_fin),
            str(sucursal),
            float(total_periodo),
            float(monto_entregado),
            str(estado),
            str(notas).strip(),
            str(registrado_por).strip(),
            ahora_str,
        )
        if tipo == "turso":
            conn.execute(sql, params)
        else:
            conn.cursor().execute(sql, params)
            conn.commit()
        return True
    except Exception as e:
        st.error(f"Error al registrar entrega de dinero: {e}")
        return False

def obtener_entregas_dinero():
    tipo, conn = conectar_db()
    try:
        _asegurar_tabla_entregas_dinero(tipo, conn)
        if tipo == "turso":
            rs = conn.execute("SELECT * FROM entregas_dinero ORDER BY id DESC;")
            if not rs.rows:
                return pd.DataFrame()
            return pd.DataFrame(rs.rows, columns=rs.columns)
        else:
            return pd.read_sql("SELECT * FROM entregas_dinero ORDER BY id DESC;", conn)
    except Exception:
        return pd.DataFrame()

def actualizar_estado_entrega_dinero(id_entrega, nuevo_estado, nuevo_monto=None, nuevas_notas=None):
    """Actualiza el estatus (y opcionalmente monto/notas) de un registro existente en entregas_dinero."""
    tipo, conn = conectar_db()
    try:
        _asegurar_tabla_entregas_dinero(tipo, conn)
        ahora_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        campos = ["Estado = ?", "Fecha_Registro = ?"]
        params = [str(nuevo_estado), ahora_str]

        if nuevo_monto is not None:
            campos.append("Monto_Entregado = ?")
            params.append(float(nuevo_monto))
        if nuevas_notas is not None:
            campos.append("Notas = ?")
            params.append(str(nuevas_notas).strip())

        params.append(int(id_entrega))
        sql = f"UPDATE entregas_dinero SET {', '.join(campos)} WHERE id = ?;"

        if tipo == "turso":
            conn.execute(sql, tuple(params))
        else:
            conn.cursor().execute(sql, tuple(params))
            conn.commit()
        return True
    except Exception as e:
        st.error(f"Error al actualizar estado de entrega: {e}")
        return False

def obtener_umbrales_mayoreo():
    """Devuelve (mayoreo_1, mayoreo_2, especial) guardados en la BD."""
    tipo, conn = conectar_db()
    defaults = {"mayoreo_1": 1000.0, "mayoreo_2": 2500.0, "especial": 5000.0}
    try:
        _asegurar_tabla_configuracion(tipo, conn)
        if tipo == "turso":
            rs = conn.execute("SELECT Clave, Valor FROM configuracion;")
            for row in rs.rows:
                if row[0] in defaults:
                    defaults[row[0]] = float(row[1])
        else:
            cur = conn.cursor()
            cur.execute("SELECT Clave, Valor FROM configuracion;")
            for clave, valor in cur.fetchall():
                if clave in defaults:
                    defaults[clave] = float(valor)
    except Exception:
        pass
    return defaults["mayoreo_1"], defaults["mayoreo_2"], defaults["especial"]

def guardar_umbrales_mayoreo(m1, m2, esp):
    """Guarda los tres umbrales en la BD para que persistan entre sesiones."""
    tipo, conn = conectar_db()
    try:
        _asegurar_tabla_configuracion(tipo, conn)
        pares = [
            ("mayoreo_1", str(float(m1))),
            ("mayoreo_2", str(float(m2))),
            ("especial", str(float(esp))),
        ]
        if tipo == "turso":
            for clave, valor in pares:
                conn.execute(
                    "INSERT OR REPLACE INTO configuracion (Clave, Valor) VALUES (?, ?);",
                    (clave, valor),
                )
        else:
            cur = conn.cursor()
            for clave, valor in pares:
                cur.execute(
                    "INSERT OR REPLACE INTO configuracion (Clave, Valor) VALUES (?, ?);",
                    (clave, valor),
                )
            conn.commit()
        return True
    except Exception as e:
        st.error(f"Error al guardar umbrales: {e}")
        return False
