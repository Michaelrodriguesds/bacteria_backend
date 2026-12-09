"""Testes dos sistemas estilo MU: classes, itens, enzimas, NPCs, Caos, poções, missões, guildas, loja."""
import os
import random
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from mongomock_motor import AsyncMongoMockClient  # noqa: E402

import database  # noqa: E402

if not database.CONFIGURADO:  # se rodar este arquivo sozinho
    database.configurar(AsyncMongoMockClient()["mu"])

from fastapi.testclient import TestClient  # noqa: E402

import itens as I  # noqa: E402
import realtime  # noqa: E402
import regras as R  # noqa: E402
import server  # noqa: E402
import world  # noqa: E402

H = lambda t: {"x-token": t}  # noqa: E731
_n = [0]


def cadastrar(c, classe="staphylococcus", nasc="1990-01-01"):
    _n[0] += 1
    u = f"Mu_{_n[0]}_{random.randint(100, 999)}"
    r = c.post("/api/auth/cadastro", json={"usuario": u, "email": f"{u.lower()}@x.com", "senha": "senha1234",
                                           "nascimento": nasc, "classe": classe})
    assert r.status_code == 200, r.text
    return r.json()["token"], u


def doc_de(c, nome):
    return c.portal.call(lambda: database.personagens_col.find_one({"nome": nome}))


def setar(c, nome, campos):
    c.portal.call(lambda: database.personagens_col.update_one({"nome": nome}, {"$set": campos}))


class RngFixo:
    def __init__(self, v):
        self.v = v

    def random(self):
        return self.v


# ───────── regras/itens puros ─────────
def test_classes_tem_formulas_diferentes():
    war = R.estatisticas(0, 0, 0, 0, classe="staphylococcus")
    mago = R.estatisticas(0, 0, 0, 0, classe="clostridium")
    assert mago["dano"] > war["dano"] * 0.9  # mago escala com energia (30 de base)
    assert war["hp_max"] > mago["hp_max"]
    assert R.estatisticas(0, 0, 200, 0, classe="clostridium")["dano"] > R.estatisticas(0, 0, 200, 0, classe="staphylococcus")["dano"]
    assert set(R.CLASSES_INICIAIS) <= set(R.CLASSES) and len(R.CLASSES) == 6


def test_enzimas_regras_do_mu():
    it = I.novo_item("arma", 1, "corpo")
    for i in range(6):
        ok, _ = I.aplicar_enzima(it, "enz_lig")
        assert ok and it["nv"] == i + 1
    try:
        I.aplicar_enzima(it, "enz_lig"); raise AssertionError("passou de +6")
    except ValueError:
        pass
    ok, _ = I.aplicar_enzima(it, "enz_mut", RngFixo(0.1)); assert ok and it["nv"] == 7
    ok, _ = I.aplicar_enzima(it, "enz_mut", RngFixo(0.9)); assert not ok and it["nv"] == 0  # +7 falhou -> 0
    it["nv"] = 5
    ok, _ = I.aplicar_enzima(it, "enz_mut", RngFixo(0.9)); assert it["nv"] == 4  # até +6 perde 1
    it["sorte"] = True; it["nv"] = 3
    ok, _ = I.aplicar_enzima(it, "enz_mut", RngFixo(0.7)); assert ok  # sorte: 75%
    ok, _ = I.aplicar_enzima(it, "enz_vit", RngFixo(0.1)); assert it["op"] == 1
    ok, _ = I.aplicar_enzima(it, "enz_vit", RngFixo(0.9)); assert it["op"] == 0


def test_bonus_e_mutante():
    normal = I.novo_item("arma", 3, "corpo")
    mut = I.novo_item("arma", 3, "corpo", exc=["exc", "dmg"])
    assert I.bonus_item(mut)["dano"] > I.bonus_item(normal)["dano"]
    assert I.bonus_item(mut)["exc_chance"] == 10 and I.bonus_item(mut)["dano_pct"] == 4
    anel = I.novo_item("anel", 2, exc=["ref", "dd"])
    b = I.bonus_item(anel)
    assert b["reflexo"] == 5 and b["dd"] == 4 and b["hp"] > 0
    asas = I.novo_item("asas", 1)
    assert I.bonus_item(asas)["absorcao"] == 12
    assert I.publico(mut)["titulo"].startswith("Mutante")


def test_requisitos_de_equipar():
    magia = I.novo_item("arma", 1, "magia")
    assert I.pode_equipar(magia, "arma", "staphylococcus", 1)  # guerreiro não usa cetro
    assert I.pode_equipar(magia, "arma", "clostridium", 1) is None
    alto = I.novo_item("armadura", 4)
    assert I.pode_equipar(alto, "armadura", "staphylococcus", 100)
    assert I.pode_equipar(alto, "armadura", "staphylococcus", 400) is None
    assert I.pode_equipar(alto, "escudo", "staphylococcus", 999)


def test_drops_e_chefe():
    rng = random.Random(1)
    total = [I.gerar_drops(1, rng) for _ in range(2000)]
    assert any(d for d in total) and sum(len(d) for d in total) < 2000  # bicho comum dá pouco
    chefe = I.gerar_drops(11, random.Random(2))
    assert sum(1 for d in chefe if "item" in d) == 6


def test_caos_flagelo1():
    it = I.novo_item("armadura", 2, nv=4, op=1)
    r = I.combinar("flagelo1", [it], {"enz_caos": 1}, 50000, RngFixo(0.0))
    assert r["ok"] and r["adicionar"][0]["tipo"] == "asas" and r["remover"] == [it["uid"]]
    r = I.combinar("flagelo1", [it], {"enz_caos": 1}, 50000, RngFixo(0.99))
    assert not r["ok"] and r["alterar"][it["uid"]]["nv"] == 2
    try:
        I.combinar("flagelo1", [I.novo_item("anel", 1)], {"enz_caos": 1}, 50000)
        raise AssertionError
    except ValueError:
        pass


# ───────── mundo ─────────
def _mundo_vazio():
    m = world.Mundo()
    m.monstros = []
    return m


def test_mago_ataca_de_longe_com_magia_azul():
    m = _mundo_vazio()
    mon = world.Monstro(0, 1); m.monstros = [mon]
    j = m.entrar("a", "A", {"classe": "clostridium"}); j.invuln_ate = 0
    mon.x, mon.y = 2700, 1200
    j.x, j.y = mon.x - 200, mon.y
    m.entrada("a", 0, 0, True, False); m.passo()
    ev = [e for e in j.eventos if e["e"] == "dano"]
    assert ev and ev[0]["tp"] in ("magia", "crit", "exc")
    assert any(f["f"] == "tiro" and f["m"] == 1 for f in m.efeitos)


def test_veneno_verde_e_cura_rosa():
    m = _mundo_vazio()
    mon = world.Monstro(0, 4); m.monstros = [mon]
    j = m.entrar("a", "A", {"classe": "clostridium", "energia": 50}); j.invuln_ate = 0
    mon.x, mon.y = 2700, 1200
    j.x, j.y = mon.x - 60, mon.y
    m.entrada("a", 0, 0, False, True)
    for _ in range(50):
        m.passo()
    assert any(e["e"] == "dano" and e["tp"] == "veneno" for e in j.eventos)
    m2 = _mundo_vazio()
    s = m2.entrar("s", "S", {"classe": "lactobacillus"}); amigo = m2.entrar("b", "B", {})
    for x in (s, amigo):
        x.x, x.y = 1800 + 600, 1200; x.hp = 10
    amigo.x += 50
    m2.entrada("s", 0, 0, False, True); m2.passo()
    assert any(e["e"] == "cura" for e in amigo.eventos) and amigo.hp > 10


def test_pocao_e_reflexo():
    m = _mundo_vazio()
    j = m.entrar("a", "A", {"consumiveis": {"pocao_p": 2}}); j.invuln_ate = 0
    j.x, j.y = 2600, 1200; j.hp = 20
    m.entrada("a", 0, 0, False, False, True); m.passo()
    assert j.hp > 20 and j.cons["pocao_p"] == 1 and j.pend["cons"]["pocao_p"] == -1
    assert any(e["e"] == "cura" and e["f"] == "pocao" for e in j.eventos)
    # reflexo: anel com reflexo machuca o bicho que bate
    refl = m.entrar("r", "R", {"equipado": {"anel1": I.novo_item("anel", 1, exc=["ref"]), "anel2": I.novo_item("anel", 1, exc=["ref"])}})
    refl.invuln_ate = 0
    mon = world.Monstro(1, 3); m.monstros = [mon]
    mon.x, mon.y = 2800, 1300
    refl.x, refl.y = mon.x + 30, mon.y; mon.cd = 0
    j.x, j.y = 50, 50
    hp0 = mon.hp
    m.passo()
    assert mon.hp < hp0 and any(e["e"] == "dano" and e["tp"] == "reflexo" for e in refl.eventos)


def test_item_no_chao_dono_e_bolsa():
    m = _mundo_vazio()
    a = m.entrar("a", "A", {}); b = m.entrar("b", "B", {})
    for x in (a, b):
        x.x, x.y = 2600, 1200
    b.x += 400
    cid = m.soltar(b.x, b.y, {"item": I.novo_item("anel", 1)}, dono="a")
    m.passo()
    assert cid in m.chao  # b não pega antes de 10 s
    a.x, a.y = b.x, b.y
    m.passo()
    assert cid not in m.chao and len(a.pend["itens"]) == 1
    m.soltar(a.x, a.y, {"cons": "enz_lig", "qtd": 1}, dono=None); m.passo()
    assert a.pend["cons"]["enz_lig"] == 1


def test_guilda_nao_se_ataca():
    m = _mundo_vazio()
    a = m.entrar("a", "A", {"guilda": "Lab"}); b = m.entrar("b", "B", {"guilda": "Lab"})
    for x in (a, b):
        x.invuln_ate = 0; x.x, x.y = 2600, 1200
    b.x += 30
    m.entrada("a", 0, 0, True, False); m.passo()
    assert b.hp == b.hp_max


# ───────── API ─────────
def test_cadastro_com_classe_e_itens_iniciais():
    with TestClient(server.app) as c:
        tok, u = cadastrar(c, "clostridium")
        inv = c.get("/api/inventario", headers=H(tok)).json()
        assert inv["classe"] == "clostridium" and inv["equipado"]["arma"]["estilo"] == "magia"
        assert any(x["codigo"] == "pocao_p" and x["qtd"] == 10 for x in inv["consumiveis"])
        r = c.post("/api/auth/cadastro", json={"usuario": "Avancado1", "email": "av@x.com", "senha": "senha1234",
                                               "nascimento": "1990-01-01", "classe": "bacillus"})
        assert r.status_code == 400


def test_bolsa_equipar_vender_enzima_npc_caos():
    with TestClient(server.app) as c:
        tok, u = cadastrar(c)
        d = doc_de(c, u)
        anel = I.novo_item("anel", 1); arm = I.novo_item("armadura", 2, nv=4, op=1)
        setar(c, u, {"inventario": [anel, arm], "nutrientes": 100000, "consumiveis": {"enz_lig": 2, "enz_caos": 1, "pocao_p": 1}})
        # equipar anel
        r = c.post("/api/inventario/equipar", headers=H(tok), json={"uid": anel["uid"]}); assert r.status_code == 200, r.text
        assert r.json()["equipado"]["anel1"]["uid"] == anel["uid"]
        # armadura tier 2 pede poder 20: nível 1 não pode
        assert c.post("/api/inventario/equipar", headers=H(tok), json={"uid": arm["uid"]}).status_code == 400
        # enzima de ligação no anel equipado
        r = c.post("/api/inventario/enzima", headers=H(tok), json={"enzima": "enz_lig", "uid": anel["uid"]}).json()
        assert r["ok"] and r["equipado"]["anel1"]["nv"] == 1
        # vender exige estar perto de NPC (online)
        assert c.post("/api/inventario/vender", headers=H(tok), json={"uid": arm["uid"]}).status_code == 400
        j = realtime.mundo.entrar(d["id"], u, doc_de(c, u))
        j.x, j.y = world.npc_pos("mercador")
        r = c.post("/api/npc/comprar", headers=H(tok), json={"npc": "mercador", "codigo": "pocao_m", "qtd": 3}).json()
        assert any(x["codigo"] == "pocao_m" and x["qtd"] == 3 for x in r["consumiveis"]) and j.cons["pocao_m"] == 3
        # Máquina do Caos: precisa estar perto dela
        assert c.post("/api/npc/caos", headers=H(tok), json={"receita": "flagelo1", "uids": [arm["uid"]]}).status_code == 400
        j.x, j.y = world.npc_pos("caos")
        r = c.post("/api/npc/caos", headers=H(tok), json={"receita": "flagelo1", "uids": [arm["uid"]]})
        assert r.status_code == 200, r.text
        res = r.json()
        assert res["nutrientes"] == 100000 - 210 - 10000
        assert not any(x["codigo"] == "enz_caos" for x in res["consumiveis"])
        tem_asa = any(i["tipo"] == "asas" for i in res["inventario"])
        assert tem_asa == res["ok"]
        # vender perto de NPC
        alvo = res["inventario"][0]
        r = c.post("/api/inventario/vender", headers=H(tok), json={"uid": alvo["uid"]}).json()
        assert "Vendido" in r["msg"]
        realtime.mundo.sair(d["id"])


def test_itens_do_chao_vao_para_o_banco():
    with TestClient(server.app) as c:
        tok, u = cadastrar(c)
        d = doc_de(c, u)
        j = realtime.mundo.entrar(d["id"], u, d)
        j.pend["itens"].append(I.novo_item("escudo", 1)); j.pend["cons"]["enz_mut"] = 2; j.pend["zonas"]["z1"] = 5
        c.portal.call(realtime.flush, d["id"])
        inv = c.get("/api/inventario", headers=H(tok)).json()
        assert any(i["tipo"] == "escudo" for i in inv["inventario"])
        assert any(x["codigo"] == "enz_mut" and x["qtd"] == 2 for x in inv["consumiveis"])
        ms = c.get("/api/missoes", headers=H(tok)).json()["missoes"]
        assert ms[0]["progresso"] == 5
        realtime.mundo.sair(d["id"])


def test_missao_resgate_uma_vez():
    with TestClient(server.app) as c:
        tok, u = cadastrar(c)
        setar(c, u, {"diario": {"dia": realtime.hoje_br(), "z1": 40, "resgatadas": []}})
        r = c.post("/api/missoes/m1/resgatar", headers=H(tok)); assert r.status_code == 200, r.text
        assert c.post("/api/missoes/m1/resgatar", headers=H(tok)).status_code == 400
        assert c.post("/api/missoes/m3/resgatar", headers=H(tok)).status_code == 400
        assert doc_de(c, u)["nutrientes"] == 150


def test_guildas():
    with TestClient(server.app) as c:
        t1, u1 = cadastrar(c); t2, u2 = cadastrar(c)
        assert c.post("/api/guildas", headers=H(t1), json={"nome": "Lab01"}).status_code == 400  # sem reset
        setar(c, u1, {"resets": 1, "nutrientes": 30000})
        assert c.post("/api/guildas", headers=H(t1), json={"nome": "Lab01"}).status_code == 200
        assert c.post("/api/guildas/lab01/entrar", headers=H(t2)).status_code == 200
        g = c.get("/api/guildas").json()["guildas"]
        assert any(x["nome"] == "Lab01" and x["membros"] == 2 for x in g)
        assert c.post("/api/guildas/expulsar", headers=H(t2), json={"nome": u1}).status_code == 403
        assert c.post("/api/guildas/sair", headers=H(t1)).status_code == 200  # mestre desfaz
        assert doc_de(c, u2)["guilda"] is None


def test_loja_creditos_idade_e_admin():
    os.environ["ADMIN_KEY"] = "segredo-teste"
    with TestClient(server.app) as c:
        tok, u = cadastrar(c)
        jovem, uj = cadastrar(c, nasc="2010-01-01")
        assert c.post("/api/admin/creditos", json={"usuario": u, "quantidade": 500}).status_code == 403
        r = c.post("/api/admin/creditos", headers={"x-admin-key": "segredo-teste"}, json={"usuario": u, "quantidade": 500})
        assert r.json()["saldo"] == 500
        c.post("/api/admin/creditos", headers={"x-admin-key": "segredo-teste"}, json={"usuario": uj, "quantidade": 500})
        assert c.post("/api/loja/comprar", headers=H(jovem), json={"codigo": "vip7"}).status_code == 403
        assert c.post("/api/loja/comprar", headers=H(tok), json={"codigo": "vip30"}).status_code == 200
        lj = c.get("/api/loja", headers=H(tok)).json()
        assert lj["creditos"] == 200 and lj["vip_ate"] > time.time() + 29 * 86400
        assert c.post("/api/loja/comprar", headers=H(tok), json={"codigo": "vip30"}).status_code == 400  # sem saldo
        assert c.get("/api/personagem", headers=H(tok)).json()["vip"] is True
        assert not any("enz" in i["codigo"] for i in lj["itens"])  # enzimas nunca à venda
        assert c.get("/api/admin/resumo", headers={"x-admin-key": "segredo-teste"}).status_code == 200


def test_troca_de_classe_e_ranking():
    with TestClient(server.app) as c:
        tok, u = cadastrar(c)
        assert c.post("/api/personagem/classe", headers=H(tok), json={"classe": "pseudomonas"}).status_code == 400
        setar(c, u, {"resets": 5, "forca": 30, "pontos_livres": 10})
        r = c.post("/api/personagem/classe", headers=H(tok), json={"classe": "pseudomonas"})
        assert r.status_code == 200, r.text
        p = r.json()
        assert p["classe"] == "pseudomonas" and p["pontos_livres"] == 40 and p["forca"] == 0
        inv = c.get("/api/inventario", headers=H(tok)).json()
        assert inv["equipado"]["arma"] is None and any(i["tipo"] == "arma" for i in inv["inventario"])  # arma de corpo foi pra bolsa
        rk = c.get("/api/ranking?classe=pseudomonas").json()
        assert all(x["classe"] == "pseudomonas" for x in rk["resets"])
        for rota in ("/api/guia", "/api/noticias", "/api/eventos"):
            assert c.get(rota).status_code == 200
