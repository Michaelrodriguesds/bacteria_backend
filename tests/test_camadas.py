"""Camadas novas: mapas por reset, teleporte, Full sempre melhor que drop, Ferreiro +15 e custos menores."""
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from mongomock_motor import AsyncMongoMockClient  # noqa: E402

import database  # noqa: E402

if not database.CONFIGURADO:
    database.configurar(AsyncMongoMockClient()["mu"])

from fastapi.testclient import TestClient  # noqa: E402

import itens as I  # noqa: E402
import realtime  # noqa: E402
import regras as R  # noqa: E402
import server  # noqa: E402
import world  # noqa: E402
from routers import social  # noqa: E402

H = lambda t: {"x-token": t}  # noqa: E731
_n = [0]


def cadastrar(c):
    _n[0] += 1
    u = f"Cam_{_n[0]}_{random.randint(100, 999)}"
    r = c.post("/api/auth/cadastro", json={"usuario": u, "email": f"{u.lower()}@x.com", "senha": "senha1234",
                                           "nascimento": "1990-01-01", "classe": "staphylococcus"})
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


ESTILO = {"arma": "corpo"}
TIPOS = ("arma", "armadura", "escudo", "pendente", "anel")
CAMPO = {"arma": "dano", "armadura": "defesa", "escudo": "defesa", "pendente": "dano_pct", "anel": "hp"}


# ───────── Full x drop ─────────
def test_drops_nunca_passam_de_mais7_nem_2_opcoes():
    rng = random.Random(1)
    for tipo in R.MONSTROS:
        for _ in range(150 if R.MONSTROS[tipo].get("chefe") else 300):
            for d in I.gerar_drops(tipo, rng):
                if "item" in d:
                    it = d["item"]
                    assert it["nv"] <= 7 and len(it["exc"]) <= 2 and it["op"] <= 2
                    assert it["tier"] == R.tier_do_monstro(tipo)
    for tier in range(1, 9):
        for _ in range(100):
            for d in I.gerar_drops_dourado(tier, rng):
                if "item" in d:
                    assert d["item"]["nv"] <= 7 and len(d["item"]["exc"]) <= 2


def test_full_sempre_melhor_que_o_melhor_drop_do_mesmo_nivel():
    """O caso que o jogador achou: drop de boss +6 com 2 opções passava um Full +0."""
    for tier in range(1, I.TIER_MAX + 1):
        for tipo in TIPOS:
            full = I.item_full(tipo, tier, ESTILO.get(tipo))
            pool = list(I.EXC_OFENSIVAS if tipo in I.OFENSIVOS else I.EXC_DEFENSIVAS)
            melhor_drop = I.novo_item(tipo, tier, ESTILO.get(tipo), nv=7, op=2, sorte=True, exc=pool[:2])
            bf, bd = I.bonus_item(full), I.bonus_item(melhor_drop)
            assert bf[CAMPO[tipo]] > bd[CAMPO[tipo]], (tipo, tier)
            assert full["nv"] == I.FULL_NV == 9
            # e a seta de comparação concorda (personagem forte o bastante para usar os dois)
            p = {"classe": "staphylococcus", "resets": 45, "nivel": 50, "forca": 3000, "agilidade": 800, "vida": 1000,
                 "energia": 0, "equipado": {I.slot_para(melhor_drop, {}): melhor_drop}}
            assert I.comparar(full, p)["veredito"] == "melhor", (tipo, tier)


def test_full_dos_niveis_novos_na_loja_de_creditos():
    cat = I.catalogo_creditos()
    tiers = {x["tier"] for x in cat if x["categoria"] == "full"}
    assert tiers == set(range(1, 9))
    it, preco = I.criar_do_catalogo("full:arma:magia:8")
    assert it["tier"] == 8 and it["full"] and it["nv"] == 9 and preco == I.PRECO_FULL[8]


def test_itens_novos_tem_nome_e_requisito():
    for tier in (6, 7, 8):
        for tipo in TIPOS:
            it = I.novo_item(tipo, tier, ESTILO.get(tipo))
            assert it["nome"] and I.requisito(it) == I.REQ_PODER[tier]
            assert I.bonus_item(it)[CAMPO[tipo]] > I.bonus_item(I.novo_item(tipo, tier - 1, ESTILO.get(tipo)))[CAMPO[tipo]]


# ───────── Ferreiro +15 ─────────
def test_melhorar_regras():
    it = I.novo_item("arma", 5, "corpo")
    for nv in range(6):  # até +6 sempre funciona
        ok, _ = I.melhorar(it, rng=RngFixo(0.99))
        assert ok and it["nv"] == nv + 1
    assert I.info_melhorar(it)["chance"] == 85 and I.info_melhorar(it)["perde"]
    ok, msg = I.melhorar(it, proteger=True, rng=RngFixo(0.99))
    assert not ok and it["nv"] == 6 and "protegeu" in msg
    ok, _ = I.melhorar(it, rng=RngFixo(0.99))
    assert not ok and it["nv"] == 5  # sem proteção perde 1 nível (não volta para +0)
    it["nv"] = 14
    assert I.chance_melhorar(it) == 30
    ok, _ = I.melhorar(it, rng=RngFixo(0.0))
    assert ok and it["nv"] == 15 and I.info_melhorar(it) is None
    try:
        I.melhorar(it)
        assert False
    except ValueError:
        pass
    # de +10 a +15 cada nível vale em dobro
    a = I.bonus_item(I.novo_item("arma", 5, "corpo", nv=9))["dano"]
    b = I.bonus_item(I.novo_item("arma", 5, "corpo", nv=10))["dano"]
    c = I.bonus_item(I.novo_item("arma", 5, "corpo", nv=8))["dano"]
    assert round(b - a, 3) == round(2 * (a - c), 3)
    # sorte ajuda (+10%) e custos crescem com nível e tier
    s = I.novo_item("arma", 5, "corpo", nv=9, sorte=True)
    assert I.chance_melhorar(s) == 65
    assert I.custo_melhorar(I.novo_item("anel", 5, nv=9)) > I.custo_melhorar(I.novo_item("anel", 5, nv=3)) > I.custo_melhorar(I.novo_item("anel", 2, nv=3))


def test_endpoint_ferreiro_melhorar():
    with TestClient(server.app) as c:
        tok, u = cadastrar(c)
        arma = I.novo_item("arma", 1, "corpo", nv=6)
        setar(c, u, {"inventario": [arma], "nutrientes": 1_000_000, "consumiveis": {"enz_lig": 1}})
        # precisa estar perto da Ferreira
        assert c.post("/api/npc/melhorar", headers=H(tok), json={"uid": arma["uid"]}).status_code == 400
        d = doc_de(c, u)
        j = realtime.mundo.entrar(d["id"], u, d)
        j.x, j.y = world.npc_pos("ferreiro")
        tela = c.get("/api/npc/ferreiro", headers=H(tok)).json()
        alvo = next(x for x in tela["melhorar"] if x["uid"] == arma["uid"])
        custo = alvo["melhorar"]["custo"]
        assert alvo["melhorar"]["para"] == 7 and tela["enz_lig"] == 1
        random.seed(3)
        r = c.post("/api/npc/melhorar", headers=H(tok), json={"uid": arma["uid"], "proteger": True})
        assert r.status_code == 200, r.text
        res = r.json()
        assert res["nutrientes"] == 1_000_000 - custo
        assert not any(x["codigo"] == "enz_lig" for x in res["consumiveis"])  # gastou a proteção
        nv = next(i for i in res["inventario"] if i["uid"] == arma["uid"])["nv"]
        assert nv == (7 if res["ok"] else 6)  # protegido: nunca cai
        # sem enzima não dá para proteger
        r = c.post("/api/npc/melhorar", headers=H(tok), json={"uid": arma["uid"], "proteger": True})
        assert r.status_code == 400
        # melhorar item equipado também funciona
        anel = I.novo_item("anel", 1)
        setar(c, u, {"equipado": {**(doc_de(c, u).get("equipado") or {}), "anel1": anel}})
        r = c.post("/api/npc/melhorar", headers=H(tok), json={"uid": anel["uid"]}).json()
        assert r["ok"] and r["equipado"]["anel1"]["nv"] == 1
        # sem nutrientes
        setar(c, u, {"nutrientes": 0})
        assert c.post("/api/npc/melhorar", headers=H(tok), json={"uid": anel["uid"]}).status_code == 400
        realtime.mundo.sair(d["id"])


# ───────── mapas e teleporte ─────────
def test_cada_bicho_nasce_no_seu_mapa():
    m = world.Mundo()
    for mid in R.MAPAS:
        assert any(x.mapa == mid for x in m.monstros), mid
    for x in m.monstros:
        assert x.mapa == R.mapa_da_zona(x.zona)
        assert world.tier_em(x.x, x.y, x.mapa) == x.zona
    assert sum(1 for x in m.monstros if x.d.get("chefe")) == 2


def test_teleporte_exige_resets_e_sem_luta():
    m = world.Mundo()
    j = m.entrar("a", "A", {"resets": 12})
    assert "20 resets" in m.teleportar("a", 2)
    assert m.teleportar("a", 99) == "Mapa inválido."
    assert m.teleportar("a", "x") == "Mapa inválido."
    assert m.teleportar("a", 1) is None and j.mapa == 1 and world.na_zona_segura(j.x, j.y)
    assert any(e["e"] == "mapa" for e in j.eventos)
    assert "já está" in m.teleportar("a", 1)
    # em luta não pode viajar (não dá para fugir do PvP)
    j.combate_t = m.t
    assert "luta" in m.teleportar("a", 0)
    m.t += R.TELEPORTE_CD_S + 0.1
    assert m.teleportar("a", 0) is None and j.mapa == 0


def test_mapas_nao_se_misturam():
    m = world.Mundo()
    a = m.entrar("a", "A", {"resets": 30})
    b = m.entrar("b", "B", {"resets": 30})
    m.t += 10
    assert m.teleportar("a", 3) is None
    # mesmo lugar, mapas diferentes: um não vê nem ataca o outro
    a.x, a.y = b.x, b.y = 300, 300
    a.invuln_ate = b.invuln_ate = 0
    snap = m.snapshot("a")
    assert snap["eu"]["mp"] == 3 and not snap["jog"]
    assert all(R.mapa_da_zona(R.MONSTROS[x["k"]]["zona"]) == 3 for x in snap["mon"])
    assert b not in [alvo for alvo, *_ in m._inimigos(a)]
    assert all(mon.mapa == 3 for mon, *_ in m._inimigos(a) if isinstance(mon, world.Monstro))
    # bicho do mapa 3 morre: o drop fica no mapa 3 e só quem está lá pega
    mon = next(x for x in m.monstros if x.mapa == 3 and not x.d.get("chefe"))
    cid = m.soltar(500, 500, {"cons": "enz_lig", "qtd": 1}, None, mon.mapa)
    b.x, b.y = 500, 500
    m._chao()
    assert cid in m.chao  # B está no mapa 0, não pega
    a.x, a.y = 500, 500
    m._chao()
    assert cid not in m.chao and a.cons.get("enz_lig") == 1
    # bicho só persegue quem está no mesmo mapa
    mon.x, mon.y = b.x + 60, b.y
    a.x, a.y = 3000, 2000
    hp_b = b.hp
    for _ in range(40):
        m._monstro(mon, 0.05)
    assert b.hp == hp_b


def test_drop_dos_mapas_novos_tem_tier_maior():
    rng = random.Random(5)
    tiers = {12: 5, 14: 6, 16: 7, 18: 8}
    for tipo, tier in tiers.items():
        achou = False
        for _ in range(400):
            for d in I.gerar_drops(tipo, rng):
                if "item" in d:
                    assert d["item"]["tier"] == tier
                    achou = True
        assert achou, tipo


def test_ws_teleporte_e_info_dos_mapas():
    with TestClient(server.app) as c:
        tok, u = cadastrar(c)
        setar(c, u, {"resets": 21})
        with c.websocket_connect("/api/mundo/ws") as ws:
            ws.send_json({"token": tok})
            ola = ws.receive_json()
            assert ola["t"] == "ola" and [x["req"] for x in ola["mundo"]["mapas"]] == [0, 10, 20, 30]
            assert ola["mundo"]["mons"]["18"]["tier"] == 8 or ola["mundo"]["mons"][18]["tier"] == 8
            pid = doc_de(c, u)["id"]
            realtime.mundo.jogadores[pid].combate_t = -99
            ws.send_json({"t": "mapa", "id": 3})
            ws.send_json({"t": "mapa", "id": 2})
            aviso, mp = None, None
            for _ in range(80):
                msg = ws.receive_json()
                if msg.get("t") == "aviso":
                    aviso = msg["msg"]
                if msg.get("t") == "snap" and msg["eu"].get("mp") == 2:
                    mp = 2
                if aviso and mp:
                    break
            assert aviso and "30 resets" in aviso and mp == 2


# ───────── missões e custos ─────────
def test_missoes_seguem_as_camadas():
    assert social.zona_alvo(0) == 1 and social.zona_alvo(17) == 5 and social.zona_alvo(27) == 8 and social.zona_alvo(40) == 11
    for r, z in social.ZONA_POR_RESET:
        assert r >= R.MAPAS[R.mapa_da_zona(z)]["req"]  # a missão nunca manda para um mapa trancado
    ms = social.missoes_do_dia({"resets": 27})
    assert "Pulmão" in ms[0]["titulo"]
    assert "KPC" in social.missoes_do_dia({"resets": 40})[1]["titulo"]


def test_custos_menores():
    assert R.custo_reset(26) == 5000
    assert I.RECEITAS_CAOS["flagelo1"]["nutrientes"] == 10000 and I.RECEITAS_CAOS["mais10"]["nutrientes"] == 25000
