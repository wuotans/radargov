"""Testes de rota que não dependem de serviços externos."""
import os
os.environ.setdefault("SESSION_SECRET","test-secret-for-tests")
from fastapi.testclient import TestClient
from app.main import app


def test_home_renders():
    with TestClient(app) as client:
        response = client.get("/")
        assert response.status_code == 200
        assert "Sua empresa" in response.text
        assert "RadarGov" in response.text


def test_register_renders():
    with TestClient(app) as client:
        response = client.get("/cadastro")
        assert response.status_code == 200
        assert 'name="csrf"' in response.text


def test_protected_dashboard():
    with TestClient(app) as client:
        response = client.get("/dashboard")
        assert response.status_code == 401



def test_signup_company_settings_and_plan_limit():
    import re
    import uuid
    with TestClient(app) as client:
        page = client.get("/cadastro")
        token = re.search(r'name="csrf" value="([^"]+)"',page.text).group(1)
        email = f"test-{uuid.uuid4().hex[:12]}@example.org"
        signup = client.post("/cadastro",data={
            "name":"Empresa Teste","email":email,"password":"senha-de-teste-segura-123","csrf":token
        },follow_redirects=False)
        assert signup.status_code == 303
        assert signup.headers["location"] == "/configuracoes"
        settings = client.get("/configuracoes")
        token = re.search(r'name="csrf" value="([^"]+)"',settings.text).group(1)
        saved = client.post("/configuracoes",data={
            "csrf":token,"company_name":"Exemplo Tecnologia",
            "keywords":"desenvolvimento web,portal institucional",
            "uf":"MT","min_score":"65"
        })
        assert saved.status_code == 200
        assert "Preferências salvas" in saved.text
        listing = client.get("/empresas")
        assert listing.status_code == 200
        assert "Exemplo Tecnologia" in listing.text
        denied = client.post("/empresas/nova",data={"csrf":token})
        assert denied.status_code == 200
        assert "limite do seu plano" in denied.text
