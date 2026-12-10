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
