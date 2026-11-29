from __future__ import annotations

import unittest
from services.ulucu_client import generate_ulucu_auth_header, ULUCUClient


class TestULUCUClient(unittest.TestCase):

    def test_signature_formula_from_doc(self):
        """
        Prueba la fórmula de autenticación oficial documentada en el archivo del usuario:
        secret: xxxxx
        appid: 123
        uri: /h/test/add
        GET parameter: av=1
        Resultado esperado: Basic MTIzOmI3NjRlMjgzNjc5MzkxYzY2NjliMWJhZjllNjM1ZGVm
        """
        header = generate_ulucu_auth_header(
            app_id="123",
            app_secret="xxxxx",
            uri="/h/test/add",
            get_params_str="av=1",
        )
        expected = "Basic MTIzOmI3NjRlMjgzNjc5MzkxYzY2NjliMWJhZjllNjM1ZGVm"
        self.assertEqual(header, expected)

    def test_client_https_protocol_enforcement(self):
        client = ULUCUClient(
            app_id="test_app",
            app_secret="test_secret",
            base_url="http://open-api.apac-ulucu.com",
        )
        # Debe forzar https:// según especificación oficial revisada de ULUCU
        self.assertTrue(client.base_url.startswith("https://"))
        self.assertFalse(client.base_url.startswith("http://"))


if __name__ == "__main__":
    unittest.main()
