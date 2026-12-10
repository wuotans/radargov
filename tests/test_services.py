from app.services import clean_cnpj, cnpj_valid
from app.main import score_opportunity
from types import SimpleNamespace


def test_cnpj():
    assert clean_cnpj("11.222.333/0001-81") == "11222333000181"
    assert cnpj_valid("11.222.333/0001-81")
    assert not cnpj_valid("00.000.000/0000-00")


def test_matching():
    c = SimpleNamespace(keywords="desenvolvimento web,portal institucional",uf="MT",name="Exemplo",cnae="")
    o = SimpleNamespace(title="Contratação de desenvolvimento web para portal institucional",uf="MT")
    assert score_opportunity(c,o) >= 80
    o2 = SimpleNamespace(title="Compra de alimentos para merenda escolar",uf="SP")
    assert score_opportunity(c,o2) < 40
