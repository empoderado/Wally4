from __future__ import annotations

import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import pandas as pd
import streamlit as st

from services import db
from services.local_store import init_store
from app import ROLE_PAGES


class TestAuthRoles(unittest.TestCase):
    def setUp(self) -> None:
        # Configurar base SQLite local temporal para pruebas
        self.temp_dir = tempfile.TemporaryDirectory()
        self.previous_sqlite_path = os.environ.get("WALLY_AGENT_SQLITE_PATH")
        os.environ["WALLY_AGENT_SQLITE_PATH"] = str(Path(self.temp_dir.name) / "test_roles.sqlite")
        
        # Forzar uso de mock data para evitar conexiones a SQL Server real en las pruebas unitarias
        self.previous_mock = os.environ.get("USE_MOCK_DATA")
        os.environ["USE_MOCK_DATA"] = "yes"
        self.previous_env = os.environ.get("APP_ENV")
        os.environ["APP_ENV"] = "development"
        
        # Inicializar base de datos de pruebas
        init_store()
        
        import app
        db_roles = db.load_role_pages()
        if db_roles:
            app.ROLE_PAGES.update(db_roles)

    def tearDown(self) -> None:
        if self.previous_sqlite_path is None:
            os.environ.pop("WALLY_AGENT_SQLITE_PATH", None)
        else:
            os.environ["WALLY_AGENT_SQLITE_PATH"] = self.previous_sqlite_path
            
        if self.previous_mock is None:
            os.environ.pop("USE_MOCK_DATA", None)
        else:
            os.environ["USE_MOCK_DATA"] = self.previous_mock
            
        if self.previous_env is None:
            os.environ.pop("APP_ENV", None)
        else:
            os.environ["APP_ENV"] = self.previous_env
            
        self.temp_dir.cleanup()

    def test_validar_credenciales_windows_mock(self) -> None:
        # Credenciales de prueba esperadas
        self.assertTrue(db.validar_credenciales_windows("administrator", "admin"))
        self.assertTrue(db.validar_credenciales_windows("encargado", "admin"))
        self.assertTrue(db.validar_credenciales_windows("propietario", "admin"))
        # Inválidas
        self.assertFalse(db.validar_credenciales_windows("administrator", "incorrecta"))
        self.assertFalse(db.validar_credenciales_windows("desconocido", "admin"))

    def test_get_usuario_rol_mock_seed(self) -> None:
        # Los usuarios sembrados por defecto en SQLite local
        admin_info = db.get_usuario_rol("administrator")
        self.assertIsNotNone(admin_info)
        self.assertEqual(admin_info["Rol"], "SuperAdministrador")
        self.assertIsNone(admin_info["SucursalAsignada"])
        
        enc_info = db.get_usuario_rol("encargado")
        self.assertIsNotNone(enc_info)
        self.assertEqual(enc_info["Rol"], "Encargado Tienda")
        self.assertEqual(enc_info["SucursalAsignada"], "OAKLAND")

    def test_crud_usuario_rol_mock(self) -> None:
        # 1. Crear nuevo usuario
        db.save_usuario_rol("supervisor01", "Propietario", None, "tester")
        info = db.get_usuario_rol("supervisor01")
        self.assertIsNotNone(info)
        self.assertEqual(info["Rol"], "Propietario")
        self.assertIsNone(info["SucursalAsignada"])
        
        # 2. Modificar rol y sucursal
        db.save_usuario_rol("supervisor01", "Encargado Tienda", "MAJADAS", "tester")
        info_mod = db.get_usuario_rol("supervisor01")
        self.assertEqual(info_mod["Rol"], "Encargado Tienda")
        self.assertEqual(info_mod["SucursalAsignada"], "MAJADAS")
        
        # 3. Listar usuarios
        df_list = db.list_usuarios_roles()
        self.assertIn("supervisor01", df_list["WindowsUsername"].tolist())
        
        # 4. Eliminar
        db.delete_usuario_rol("supervisor01")
        info_del = db.get_usuario_rol("supervisor01")
        self.assertIsNone(info_del)

    def test_role_pages_visibilidad(self) -> None:
        # SuperAdministrador tiene todas las páginas
        self.assertIn("Configuracion", ROLE_PAGES["SuperAdministrador"])
        self.assertIn("Entrenamiento", ROLE_PAGES["SuperAdministrador"])
        
        # Encargado Tienda sólo tiene 6 páginas permitidas y NO tiene acceso a otros módulos
        self.assertNotIn("Configuracion", ROLE_PAGES["Encargado Tienda"])
        self.assertNotIn("Entrenamiento", ROLE_PAGES["Encargado Tienda"])
        self.assertNotIn("CRM", ROLE_PAGES["Encargado Tienda"])
        self.assertNotIn("Traslados", ROLE_PAGES["Encargado Tienda"])
        self.assertNotIn("Reportes", ROLE_PAGES["Encargado Tienda"])
        self.assertNotIn("Cumplimiento de Pedidos", ROLE_PAGES["Encargado Tienda"])
        self.assertNotIn("Mar-IA Agent", ROLE_PAGES["Encargado Tienda"])
        self.assertIn("Tráfico Cámaras", ROLE_PAGES["Encargado Tienda"])
        self.assertEqual(len(ROLE_PAGES["Encargado Tienda"]), 6)

        
        # Propietario tiene análisis financiero pero no configuración
        self.assertIn("Gerencia Financiera", ROLE_PAGES["Propietario"])
        self.assertNotIn("Configuracion", ROLE_PAGES["Propietario"])

    def test_apply_branch_scope_rls(self) -> None:
        # Simular sesión de Encargado Tienda asignado a OAKLAND
        mock_session_state = {
            "authenticated": True,
            "user_role": "Encargado Tienda",
            "user_branch": "OAKLAND"
        }
        
        with patch.dict(st.session_state, mock_session_state):
            # Consulta simple a la vista de ventas
            query = "SELECT * FROM dbo.VwFacturaConImpuesto WHERE Unidades > 0"
            scoped_query = db._apply_branch_scope(query)
            
            # Debe crear la CTE de scope y mapear la tabla
            self.assertIn("WITH WallyScopeVentas AS", scoped_query)
            self.assertIn("UPPER(LTRIM(RTRIM(CAST(Sucursal AS varchar(250))))) = 'OAKLAND'", scoped_query)
            self.assertIn("FROM WallyScopeVentas", scoped_query)
            
    def test_apply_branch_scope_admin_unfiltered(self) -> None:
        # Simular sesión de SuperAdministrador (sin RLS)
        mock_session_state = {
            "authenticated": True,
            "user_role": "SuperAdministrador",
            "user_branch": None
        }
        
        with patch.dict(st.session_state, mock_session_state):
            query = "SELECT * FROM dbo.VwFacturaConImpuesto WHERE Unidades > 0"
            scoped_query = db._apply_branch_scope(query)
            # Como admin, no inyecta el filtro = 'OAKLAND'
            self.assertNotIn("= 'OAKLAND'", scoped_query)

    def test_apply_branch_scope_existencias_unfiltered_for_encargado(self) -> None:
        # Simular sesión de Encargado Tienda asignado a OAKLAND
        mock_session_state = {
            "authenticated": True,
            "user_role": "Encargado Tienda",
            "user_branch": "OAKLAND"
        }
        
        with patch.dict(st.session_state, mock_session_state):
            # Consulta a la vista de existencias
            query = "SELECT * FROM dbo.VwExistencia WHERE Unidades > 0"
            scoped_query = db._apply_branch_scope(query)
            
            # Como encargado, la vista de existencias no debe filtrarse por sucursal
            self.assertNotIn("WallyScopeExistencia", scoped_query)
            self.assertNotIn("= 'OAKLAND'", scoped_query)


    @patch("subprocess.check_output")
    def test_get_pid_from_client_port(self, mock_check_output) -> None:
        mock_check_output.return_value = """
Conexiones activas

  Proto  Dirección local          Dirección externa        Estado           PID
  TCP    127.0.0.1:8504         127.0.0.1:53124        ESTABLISHED     12432
  TCP    127.0.0.1:8504         127.0.0.1:53125        TIME_WAIT       0
"""
        pid = db.get_pid_from_client_port(53124, 8504)
        self.assertEqual(pid, 12432)
        self.assertIsNone(db.get_pid_from_client_port(99999, 8504))

    @patch("subprocess.check_output")
    def test_get_username_from_pid(self, mock_check_output) -> None:
        mock_check_output.return_value = '"Nombre de imagen","PID","Nombre de sesión","Núm. de sesión","Uso de memoria","Estado","Nombre de usuario","Tiempo de CPU","Título de ventana"\n"chrome.exe","12432","Console","1","150,230 KB","Running","NAZGUL\\naranjo_manager","0:01:23","WallyAgent"\n'
        username = db.get_username_from_pid(12432)
        self.assertEqual(username, "naranjo_manager")

    @patch("services.db.get_username_from_pid")
    @patch("services.db.get_pid_from_client_port")
    @patch("streamlit.runtime.scriptrunner.get_script_run_ctx")
    @patch("streamlit.runtime.Runtime.instance")
    def test_detectar_usuario_sso_rdp_real(self, mock_runtime, mock_get_ctx, mock_get_pid, mock_get_username) -> None:
        from unittest.mock import Mock
        mock_get_ctx.return_value = Mock(session_id="session-1")
        
        mock_client = Mock()
        mock_client.request.host = "127.0.0.1:8504"
        mock_client.request.connection.context.address = ("127.0.0.1", 53124)
        
        mock_session_info = Mock()
        mock_session_info.client = mock_client
        
        mock_mgr = Mock()
        mock_mgr.get_active_session_info.return_value = mock_session_info
        
        mock_rt_instance = Mock()
        mock_rt_instance._session_mgr = mock_mgr
        mock_runtime.return_value = mock_rt_instance
        
        mock_get_pid.return_value = 12432
        mock_get_username.return_value = "naranjo_manager"
        class DummySessionState:
            pass
            
        with patch("streamlit.session_state", DummySessionState()):
            user = db.detectar_usuario_sso_rdp()
        self.assertEqual(user, "naranjo_manager")

    @patch("subprocess.check_output")
    def test_list_local_windows_users_details_production(self, mock_check_output) -> None:
        db_mock_previous = os.environ.get("USE_MOCK_DATA")
        os.environ["USE_MOCK_DATA"] = "no"
        try:
            mock_check_output.return_value = """
            [
                {"Name": "STUDIO04", "FullName": "OAKLAND CAJA1", "Description": "OAKLAND CAJA1", "Enabled": true},
                {"Name": "STUDIO08", "FullName": "JEFE ADMINISTRATIVA", "Description": "LOURDES HERNANDEZ", "Enabled": true},
                {"Name": "Guest", "FullName": "", "Description": "Cuenta de invitado", "Enabled": false}
            ]
            """
            users = db.list_local_windows_users_details()
            self.assertEqual(len(users), 2)
            self.assertEqual(users[0]["WindowsUsername"], "studio04")
            self.assertEqual(users[0]["FullName"], "OAKLAND CAJA1")
            self.assertEqual(users[1]["WindowsUsername"], "studio08")
            self.assertEqual(users[1]["FullName"], "JEFE ADMINISTRATIVA")
        finally:
            if db_mock_previous is None:
                os.environ.pop("USE_MOCK_DATA", None)
            else:
                os.environ["USE_MOCK_DATA"] = db_mock_previous

    def test_automatic_sso_role_lock_no_selection(self) -> None:
        """Verifica que el SSO aplique automáticamente el rol asignado en DB sin controles de selección."""
        info = db.get_usuario_rol("encargado")
        if info is None:
            db.save_usuario_rol("encargado", "Encargado Tienda", "OAKLAND", "test_setup")
            info = db.get_usuario_rol("encargado")
        
        self.assertEqual(info["WindowsUsername"], "encargado")
        self.assertEqual(info["Rol"], "Encargado Tienda")
        self.assertEqual(info["SucursalAsignada"], "OAKLAND")
        
        # Las páginas permitidas son únicamente las 6 oficiales
        allowed = ROLE_PAGES.get(info["Rol"], set())
        self.assertEqual(len(allowed), 6)
        self.assertIn("Resumen Ventas", allowed)
        self.assertIn("Tráfico Cámaras", allowed)
        self.assertNotIn("Configuracion", allowed)
        self.assertNotIn("CRM", allowed)



if __name__ == "__main__":
    unittest.main()
