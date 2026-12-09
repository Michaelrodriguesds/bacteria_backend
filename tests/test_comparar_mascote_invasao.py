"""Testes: seta de comparação, mascotes e Invasão Dourada."""
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from mongomock_motor import AsyncMongoMockClient  # noqa: E402

import database  # noqa: E402

if not database.CONFIGURADO:
    database.configurar(AsyncMongoMockClient()["cmi"])

from fastapi.testclient import TestClient  # noqa: E402

import itens as I  # noqa: E402
import realtime  # noqa: E402
import regras as R  # noqa: E402
import server  # noqa: E402
import world  # noqa: E402

H = lambda t: {"x-token": t}  # noqa: E731


def _p(**extra):
    base = {"classe": "staphylococcus", "resets": 0, "nivel": 1, "forca": 0, "agilidade": 0, "energia": 0, "vida": 0,
            "equipado": {"arma": I.novo_item("arma", 1, "corpo"), "armadura": I.novo_item("armadura", 1)}}
    return {**base, **extra}


def test_comparacao_melhor_pior_e_nao_pode():
    p = _p(resets=10)
    assert I.comparar(I.novo_item("arma", 3, "corpo"), p)["veredito"] == "melhor"
    c = I.comparar(I.novo_item("arma", 3, "corpo"), p)
    assert c["deltas"]["Dano"] > 0
    fraca = _p(resets=10, equipado={"arma": I.novo_item("arma", 3, "corpo", nv=5)})
    assert I.comparar(I.novo_item("arma", 1, "corpo"), fraca)["veredito"] == "pior"
    assert I.comparar(I.novo_item("arma", 1, "corpo"), _p())["veredito"] == "igual"
    assert I.comparar(I.novo_item("arma", 1, "magia"), _p())["veredito"] == "nao_pode"  # guerreiro não usa cetro
    assert I.comparar(I.novo_item("armadura", 4), _p())["veredito"] == "nao_pode"  # falta poder
    assert I.comparar(I.novo_item("escudo", 1), _p())["veredito"] == "melhor"  # espaço vazio
    # anel: compara com o espaço vazio ou com o pior dos dois
    dois = _p(equipado={"anel1": I.novo_item("anel", 1, nv=5), "anel2": I.novo_item("anel", 1)})
    c = I.comparar(I.novo_item("anel", 1, nv=2), dois)
    assert c["slot"] == "anel2" and c["veredito"] == "melhor"


def test_mascotes_bonus_e_regras():
    g = I.novo_item("mascote", 1); s_ = I.novo_item("mascote", 2); v = I.novo_item("mascote", 3)
    assert g["nome"] == "Fago Guardião" and I.bonus_item(g) == {"hp": 50, "absorcao": 20}
    assert I.bonus_item(s_)["dano_pct"] == 20 and I.bonus_item(v)["velocidade"] == 40
    assert I.pode_equipar(g, "mascote", "clostridium", 1) is None
    try:
        I.aplicar_enzima(g, "enz_lig"); raise AssertionError
    except ValueError:
        pass
    m = world.Mundo(); j = m.entrar("a", "A", {"equipado": {"mascote": s_}})
    sem = m.entrar("b", "B", {})
    assert j.pet == 2 and j.st["dano"] > sem.st["dano"]
    assert m.snapshot("a")["eu"]["pe"] == 2


def test_comprar_mascote_e_seta_na_bolsa():
    with TestClient(server.app) as c:
        u = f"Cm_{random.randint(1000, 9999)}"
        tok = c.post("/api/auth/cadastro", json={"usuario": u, "email": f"{u.lower()}@x.com", "senha": "senha1234", "nascimento": "1990-01-01"}).json()["token"]
        d = c.portal.call(lambda: database.personagens_col.find_one({"nome": u}))
        c.portal.call(lambda: database.personagens_col.update_one({"id": d["id"]}, {"$set": {"nutrientes": 20000, "inventario": [I.novo_item("escudo", 1)]}}))
        inv = c.get("/api/inventario", headers=H(tok)).json()
        assert inv["inventario"][0]["comp"]["veredito"] == "melhor"
        j = realtime.mundo.entrar(d["id"], u, d); j.x, j.y = world.npc_pos("mercador")
        npc = c.get("/api/npc/mercador", headers=H(tok)).json()
        assert any(l["codigo"] == "mascote:1" and l["item"]["comp"]["veredito"] == "melhor" for l in npc["loja"])
        r = c.post("/api/npc/comprar", headers=H(tok), json={"npc": "mercador", "codigo": "mascote:1"})
        assert r.status_code == 200, r.text
        pet = next(i for i in r.json()["inventario"] if i["tipo"] == "mascote")
        r = c.post("/api/inventario/equipar", headers=H(tok), json={"uid": pet["uid"]}).json()
        assert r["equipado"]["mascote"]["nome"] == "Fago Guardião" and j.pet == 1
        assert r["stats"]["absorcao"] >= 20
        fer = c.get("/api/npc/ferreiro", headers=H(tok)).json()
        assert all("comp" in l["item"] for l in fer["loja"])
        realtime.mundo.sair(d["id"])


def test_invasao_dourada():
    m = world.Mundo()
    antes = len(m.monstros)
    assert m.invasao_dourada() == 8
    dour = [x for x in m.monstros if x.dourado]
    assert len(dour) == 8 and sorted(x.zona for x in dour) == [1, 2, 3, 4, 5, 6, 8, 10]
    for x in dour:
        assert world.tier_em(x.x, x.y, x.mapa) == x.zona and x.d["hp"] == R.MONSTROS[x.tipo]["hp"] * 6
    j = m.entrar("v", "V", {}); alvo = dour[0]; j.x, j.y = alvo.x - 40, alvo.y
    assert any(mm["gd"] == 1 for mm in m.snapshot("v")["mon"])
    alvo.hp = 1
    m._dano_monstro(j, alvo, 99999)
    assert alvo not in m.monstros  # não renasce
    assert j.pend["pontos"] >= R.MONSTROS[alvo.tipo]["pontos"] * 5
    itens = [c for c in m.chao.values() if "item" in c]
    assert len(itens) == 2 and all(c["item"]["nv"] >= 3 and len(c["item"]["exc"]) <= 2 for c in itens)
    for _ in range(3):
        m.passo()
    m.fim_invasao()
    assert not any(x.dourado for x in m.monstros) and len(m.monstros) == antes
