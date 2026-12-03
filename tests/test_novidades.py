"""Testes: fôlego, ataque automático, arremessos, party, loja de créditos, pedidos, Ferreira e drops."""
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from mongomock_motor import AsyncMongoMockClient  # noqa: E402

import database  # noqa: E402

if not database.CONFIGURADO:
    database.configurar(AsyncMongoMockClient()["nov"])

from fastapi.testclient import TestClient  # noqa: E402

import itens as I  # noqa: E402
import realtime  # noqa: E402
import regras as R  # noqa: E402
import server  # noqa: E402
import world  # noqa: E402

H = lambda t: {"x-token": t}  # noqa: E731


def _mundo(*monstros):
    m = world.Mundo()
    m.monstros = list(monstros)
    return m


def _bicho(tipo=3, x=2700, y=1200):
    b = world.Monstro(0, tipo)
    b.x, b.y = x, y
    b.casa = (x, y)
    return b


# ───────── fôlego e automático ─────────
def test_folego_gasta_e_recupera():
    b = _bicho(7)  # bicho forte: não morre rápido
    b.hp = b.hp_max = 10**9
    m = _mundo(b)
    j = m.entrar("a", "A", {}); j.invuln_ate = 9999; j.x, j.y = b.x - 50, b.y
    m.entrada("a", 0, 0, True, False)
    for _ in range(300):  # 15 s atacando sem parar
        m.passo()
    assert j.fol < 30, j.fol  # cansou
    assert any(e["e"] == "cansado" for e in j.eventos)
    m.entrada("a", 0, 0, False, False)
    for _ in range(100):  # 5 s parado
        m.passo()
    assert j.fol >= j.st["folego_max"] - 1


def test_ataque_automatico_so_com_alvo():
    b = _bicho(3)
    m = _mundo(b)
    j = m.entrar("a", "A", {}); j.invuln_ate = 9999
    j.x, j.y = 2400, 900  # longe do bicho
    m.entrada("a", 0, 0, False, False, auto=True)
    for _ in range(20):
        m.passo()
    assert j.fol == j.st["folego_max"] and b.hp == b.hp_max  # sem alvo não gasta
    j.x, j.y = b.x - 50, b.y
    m.passo()
    assert any(e["e"] == "dano" for e in j.eventos) and j.fol < j.st["folego_max"]


def test_habilidade_gasta_folego_e_auto():
    b = _bicho(3)
    m = _mundo(b)
    j = m.entrar("a", "A", {}); j.invuln_ate = 9999; j.x, j.y = b.x - 50, b.y
    j.fol = 10
    m.entrada("a", 0, 0, False, True); m.passo()
    assert j.cd_skill == 0  # sem fôlego não usou
    j.fol = j.st["folego_max"]
    m.entrada("a", 0, 0, False, False, autoS=True); m.passo()
    assert j.cd_skill > 0 and j.fol <= j.st["folego_max"] - R.CUSTO_SKILL + 1


# ───────── arremessos ─────────
def test_frascos_veneno_gelo_protecao():
    b = _bicho(3)
    m = _mundo(b)
    j = m.entrar("a", "A", {"consumiveis": {"arr_veneno": 1, "arr_gelo": 1, "arr_protecao": 1}})
    j.invuln_ate = 9999; j.x, j.y = b.x - 150, b.y
    m.entrada("a", 0, 0, False, False, arr="arr_gelo"); m.passo()
    assert b.congelado_ate > m.t and j.cons["arr_gelo"] == 0 and j.pend["cons"]["arr_gelo"] == -1
    x0 = b.x
    j.invuln_ate = 0
    for _ in range(20):
        m.passo()
    assert b.x == x0  # congelado não anda
    for _ in range(40):
        m.passo()
    m.entrada("a", 0, 0, False, False, arr="arr_veneno")
    for _ in range(50):
        m.passo()
    assert any(e["e"] == "dano" and e["tp"] == "veneno" for e in j.eventos) or b.veneno
    m.entrada("a", 0, 0, False, False, arr="arr_protecao"); m.passo()
    assert j.buff("protecao", m.t)["dd"] == 30


def test_protecao_reduz_dano():
    m = _mundo()
    a = m.entrar("a", "A", {}); b = m.entrar("b", "B", {})
    for x in (a, b):
        x.invuln_ate = 0; x.x, x.y = 2600, 1200
    b.hp = b.hp_max = 10000
    m._ferir_jogador(None, b, 100, sem_defesa=True)
    sem = 10000 - b.hp
    b.hp = 10000; b.buffs["protecao"] = (m.t + 10, {"dd": 30})
    m._ferir_jogador(None, b, 100, sem_defesa=True)
    com = 10000 - b.hp
    assert round(com) == round(sem * 0.7)


def test_frasco_nao_gasta_sem_alvo():
    m = _mundo()
    j = m.entrar("a", "A", {"consumiveis": {"arr_veneno": 1}}); j.x, j.y = 2600, 1200
    m.entrada("a", 0, 0, False, False, arr="arr_veneno"); m.passo()
    assert j.cons["arr_veneno"] == 1


# ───────── party ─────────
def test_party_convite_divide_abate_e_sem_fogo_amigo():
    b = _bicho(3)
    m = _mundo(b)
    forte = m.entrar("f", "Forte", {"forca": 500}); fraco = m.entrar("w", "Fraco", {})
    for x in (forte, fraco):
        x.invuln_ate = 9999; x.x, x.y = b.x - 50, b.y
    fraco.x -= 100
    m.party("f", "convidar", "fraco")
    assert fraco.convite and any(e["e"] == "convite" for e in fraco.eventos)
    m.party("w", "aceitar")
    assert forte.grupo == fraco.grupo and forte.grupo
    snap = m.snapshot("w")
    assert len(snap["eu"]["pt"]) == 2 and snap["eu"]["pt"][0]["l"] == 1
    # sem fogo amigo
    forte.invuln_ate = fraco.invuln_ate = 0
    assert all(alvo is not fraco for alvo, *_ in m._inimigos(forte))
    # o forte mata; os dois ganham pontos (com bônus de party)
    b.hp = 1
    m._dano_monstro(forte, b, 9999)
    esperado = max(1, round(R.MONSTROS[3]["pontos"] * (1 + R.PARTY_BONUS) / 2))
    assert fraco.pend["pontos"] == esperado and forte.pend["pontos"] == esperado
    assert fraco.pend["nutrientes"] == 0 and forte.pend["nutrientes"] > 0
    # longe demais não ganha
    b2 = _bicho(3, 600, 600); m.monstros.append(b2)
    antes = fraco.pend["pontos"]
    m._dano_monstro(forte, b2, 99999)
    assert fraco.pend["pontos"] == antes
    # sair desfaz o grupo de 2
    m.party("w", "sair")
    assert forte.grupo is None and fraco.grupo is None


def test_party_maximo_e_expulsar():
    m = _mundo()
    js = [m.entrar(str(i), f"P{i}", {}) for i in range(7)]
    for i in range(1, 7):
        m.party("0", "convidar", f"P{i}")
        m.party(str(i), "aceitar")
    assert len(m._membros(js[0])) == R.PARTY_MAX
    assert js[6].grupo is None
    m.party("1", "expulsar", "2")  # não é líder
    assert js[2].grupo == js[0].grupo
    m.party("0", "expulsar", "2")
    assert js[2].grupo is None
    m.sair("0")  # líder sai do jogo: grupo continua com os outros
    assert js[1].grupo is not None


# ───────── itens / lojas ─────────
def test_drops_nunca_iguais_ao_full():
    rng = random.Random(5)
    for _ in range(300):
        for d in I.gerar_drops(11, rng) + I.gerar_drops(9, rng):
            if "item" in d:
                assert len(d["item"]["exc"]) <= 2 and not d["item"].get("full")
    chefe = [d["item"] for d in I.gerar_drops(11, random.Random(1)) if "item" in d]
    assert all(3 <= it["nv"] <= 6 and it["op"] >= 1 for it in chefe)
    full = I.item_full("pendente", 3)
    assert len(full["exc"]) == 4 and full["op"] == 4 and full["sorte"]
    assert I.bonus_item(full)["dano_pct"] > I.bonus_item(I.novo_item("pendente", 3, exc=["dmg", "exc"]))["dano_pct"]


def _cad(c, nasc="1990-01-01"):
    u = f"Nv_{random.randint(10000, 99999)}"
    r = c.post("/api/auth/cadastro", json={"usuario": u, "email": f"{u.lower()}@x.com", "senha": "senha1234", "nascimento": nasc})
    return r.json()["token"], u


def test_loja_itens_full_e_pedidos():
    os.environ["ADMIN_KEY"] = "k"
    A = {"x-admin-key": "k"}
    with TestClient(server.app) as c:
        tok, u = _cad(c)
        lj = c.get("/api/loja", headers=H(tok)).json()
        assert any(e["categoria"] == "full" for e in lj["equipamentos"]) and any(e["categoria"] == "raro" for e in lj["equipamentos"])
        assert c.post("/api/loja/comprar-item", headers=H(tok), json={"codigo": "full:pendente:-:2"}).status_code == 400  # sem créditos
        # pedido de créditos -> admin aprova
        r = c.post("/api/loja/pedido", headers=H(tok), json={"pacote": "c300"}).json()
        pid = r["pedido"]["id"]
        assert any(p["id"] == pid for p in c.get("/api/admin/pedidos", headers=A).json()["pedidos"])
        assert c.post(f"/api/admin/pedidos/{pid}/aprovar", headers=A).status_code == 200
        assert c.post(f"/api/admin/pedidos/{pid}/aprovar", headers=A).status_code == 400  # não libera 2x
        assert c.get("/api/loja", headers=H(tok)).json()["creditos"] == 300
        assert c.get("/api/loja/pedidos", headers=H(tok)).json()["pedidos"][0]["status"] == "aprovado"
        # compra item Full: vai para a bolsa
        r = c.post("/api/loja/comprar-item", headers=H(tok), json={"codigo": "full:pendente:-:2"})
        assert r.status_code == 200, r.text
        inv = c.get("/api/inventario", headers=H(tok)).json()
        full = next(i for i in inv["inventario"] if i.get("full"))
        assert full["titulo"].startswith("Full") and len(full["exc"]) == 4
        assert c.get("/api/loja", headers=H(tok)).json()["creditos"] == 300 - I.PRECO_FULL[2]
        assert c.post("/api/loja/comprar-item", headers=H(tok), json={"codigo": "full:xx:-:9"}).status_code == 404
        # menor de idade não pede créditos
        jt, _ = _cad(c, "2011-01-01")
        assert c.post("/api/loja/pedido", headers=H(jt), json={"pacote": "c100"}).status_code == 403


def test_ferreira_vende_tier5_e_mercador_frascos():
    with TestClient(server.app) as c:
        tok, u = _cad(c)
        d = c.portal.call(lambda: database.personagens_col.find_one({"nome": u}))
        c.portal.call(lambda: database.personagens_col.update_one({"id": d["id"]}, {"$set": {"nutrientes": 10**7}}))
        j = realtime.mundo.entrar(d["id"], u, d)
        j.x, j.y = world.npc_pos("ferreiro")
        r = c.post("/api/npc/comprar", headers=H(tok), json={"npc": "ferreiro", "codigo": "armadura:-:5", "qtd": 1})
        assert r.status_code == 200, r.text
        assert any(i["tier"] == 5 and not i["exc"] for i in r.json()["inventario"])  # item normal
        j.x, j.y = world.npc_pos("mercador")
        r = c.post("/api/npc/comprar", headers=H(tok), json={"npc": "mercador", "codigo": "arr_gelo", "qtd": 5}).json()
        assert any(x["codigo"] == "arr_gelo" and x["qtd"] == 5 for x in r["consumiveis"]) and j.cons["arr_gelo"] == 5
        realtime.mundo.sair(d["id"])
