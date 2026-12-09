import os, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from mongomock_motor import AsyncMongoMockClient
import database
_c = AsyncMongoMockClient(); _db = _c["t"]
database.configurar(_db)

from fastapi.testclient import TestClient
import regras as R, world
import server

H = lambda t: {"x-token": t}
CAD = {"usuario": "Vibrio_07", "email": "a@b.com", "senha": "senha1234", "nascimento": "1995-05-05"}


def test_regras():
    assert R.abate_necessario(0) == 200 and R.abate_necessario(3) == 260
    assert R.custo_reset(0) == 300 and R.custo_reset(5) == 800 and R.custo_reset(25) == 5000
    assert R.pontos_por_reset(0) == 120 and R.pontos_por_reset(10) == 170
    # nível (MU): 1 no começo, máximo com a barra cheia
    assert R.nivel_de(0, 0) == 1 and R.nivel_de(200, 0) == R.NIVEL_MAX and R.nivel_de(199, 0) == R.NIVEL_MAX - 1
    assert R.nivel_de(100, 0) == 25
    # pontos acumulam a cada reset
    assert R.pontos_apos_reset(0) == 100 and R.pontos_apos_reset(1) == 220 and R.pontos_apos_reset(6) == 100 + 5 * 120 + 140
    # defesa (Agilidade/3) reduz o dano, mas sempre passa 20%
    assert R.estatisticas(0, 0, 0, 0)["defesa"] == round(20 / 3, 1)
    assert R.dano_final(100, 30) == 70 and R.dano_final(100, 500) == 20


def test_fluxo_conta_reset_ranking():
    with TestClient(server.app) as c:
        # idade
        r = c.post("/api/auth/cadastro", json={**CAD, "nascimento": "2020-01-01"}); assert r.status_code == 400
        r = c.post("/api/auth/cadastro", json=CAD); assert r.status_code == 200, r.text
        tok = r.json()["token"]
        assert c.post("/api/auth/cadastro", json=CAD).status_code == 409
        assert c.post("/api/auth/login", json={"email": "a@b.com", "senha": "errada123"}).status_code == 401
        tok = c.post("/api/auth/login", json={"email": "A@b.com", "senha": "senha1234"}).json()["token"]
        assert c.get("/api/personagem").status_code == 401
        p = c.get("/api/personagem", headers=H(tok)).json()
        assert p["pontos_livres"] == 100 and p["resets"] == 0
        # atributos
        assert c.post("/api/personagem/atributos", headers=H(tok), json={"forca": 200}).status_code == 400
        p = c.post("/api/personagem/atributos", headers=H(tok), json={"forca": 60, "vida": 40}).json()
        assert p["forca"] == 60 and p["pontos_livres"] == 0
        # reset sem requisitos
        assert c.post("/api/personagem/resetar", headers=H(tok)).status_code == 400
        # simula ganhos
        database.personagens_col.update_one  # noqa
        import asyncio
        c.portal.call(lambda: database.personagens_col.update_one({"nome": "Vibrio_07"}, {"$set": {"pontos_abate": 200, "nutrientes": 600}}))
        p = c.get("/api/personagem", headers=H(tok)).json()
        assert p["nivel"] == R.NIVEL_MAX and p["pontos_livres"] == (R.NIVEL_MAX - 1) * R.PONTOS_POR_NIVEL  # pontos dos níveis
        p = c.post("/api/personagem/resetar", headers=H(tok)).json()
        assert p["resets"] == 1 and p["pontos_livres"] == 220 and p["forca"] == 0 and p["nutrientes"] == 300 and p["pontos_abate"] == 0
        assert p["nivel"] == 1 and p["pontos_apos_reset"] == R.pontos_apos_reset(2)
        assert p["abate_necessario"] == 220
        rk = c.get("/api/ranking").json()
        assert rk["resets"][0]["nome"] == "Vibrio_07" and rk["resets"][0]["resets"] == 1
        assert c.get("/api/eventos").status_code == 200 and c.get("/api/como-resetar").status_code == 200


def test_recuperacao_senha(capsys):
    with TestClient(server.app) as c:
        c.post("/api/auth/cadastro", json={**CAD, "usuario": "Rec_01", "email": "r@b.com"})
        assert c.post("/api/auth/esqueci-senha", json={"email": "naoexiste@b.com"}).status_code == 200
        assert c.post("/api/auth/esqueci-senha", json={"email": "r@b.com"}).status_code == 200
        out = capsys.readouterr().out
        token = out.split("token=")[1].split()[0]
        assert c.post("/api/auth/redefinir-senha", json={"token": token, "senha": "novasenha99"}).status_code == 200
        assert c.post("/api/auth/redefinir-senha", json={"token": token, "senha": "outrasenha1"}).status_code == 400  # uso único
        assert c.post("/api/auth/login", json={"email": "r@b.com", "senha": "novasenha99"}).status_code == 200


def test_mundo_combate_e_pvp():
    m = world.Mundo()
    doc = {"forca": 50, "agilidade": 0, "energia": 0, "vida": 0}
    a = m.entrar("a", "A", doc); b = m.entrar("b", "B", doc)
    a.invuln_ate = b.invuln_ate = 0
    # zona segura: sem dano
    a.x, a.y = R.ZONA_SEGURA["x"], R.ZONA_SEGURA["y"]; b.x, b.y = a.x + 30, a.y; a.fx = 1.0
    m.entrada("a", 0, 0, True, False); m.passo(); assert b.hp == b.hp_max
    # fora: PvP funciona e morrer não tira pontos
    for j in (a, b): j.x = R.ZONA_SEGURA["x"] + 1000; j.y = R.ZONA_SEGURA["y"]
    b.x = a.x + 40; a.fx, a.fy = 1.0, 0.0
    m.monstros = []
    for _ in range(400):
        m.entrada("a", 0, 0, True, False); m.passo()
        if b.morto_ate: break
    assert b.morto_ate and a.pend["pvp"] == 1 and a.pend["pontos"] == R.PONTOS_ABATE_PVP
    assert b.pend["pontos"] == 0
    # respawn na zona segura
    for _ in range(100): m.passo()
    assert not b.morto_ate and b.hp == b.hp_max
    # anti-farm: mesma vítima dentro do cooldown não pontua
    b.x, b.y = a.x + 40, a.y; b.invuln_ate = 0; b.hp = 1
    m.entrada("a", 0, 0, True, False); m.passo()
    assert a.pend["pvp"] == 1


def test_mundo_monstros():
    m = world.Mundo()
    a = m.entrar("a", "A", {"forca": 100})
    a.invuln_ate = 0
    mon = next(x for x in m.monstros if x.tier == 1)
    a.x, a.y = mon.x - 30, mon.y; a.fx, a.fy = 1.0, 0.0
    m.entrada("a", 0, 0, True, False)
    for _ in range(200):
        m.passo()
        if mon.morto_ate: break
    assert a.pend["abates"] >= 1 and a.pend["nutrientes"] >= 3
    s = m.snapshot("a"); assert s["t"] == "snap" and s["eu"]["pts"] >= 2


def test_websocket_fim_a_fim():
    with TestClient(server.app) as c:
        tok = c.post("/api/auth/cadastro", json={**CAD, "usuario": "WS_1", "email": "w@b.com"}).json()["token"]
        with c.websocket_connect("/api/mundo/ws") as ws:
            ws.send_json({"token": "invalido"})
            assert ws.receive_json()["t"] == "erro"
        with c.websocket_connect("/api/mundo/ws") as ws:
            ws.send_json({"token": tok})
            assert ws.receive_json()["t"] == "ola"
            ws.send_json({"t": "in", "dx": 1, "dy": 0, "atk": False})
            x0 = None
            for _ in range(15):
                m = ws.receive_json()
                if m["t"] == "snap":
                    if x0 is None: x0 = m["eu"]["x"]
                    elif m["eu"]["x"] > x0: break
            else:
                raise AssertionError("não se moveu")
            assert m["online"] == 1


def test_entrada_invalida_nao_teleporta():
    import json
    m = world.Mundo()
    j = m.entrar("x", "X", {})
    x0, y0 = j.x, j.y
    d = json.loads('{"dx": NaN, "dy": Infinity}')
    m.entrada("x", float(d["dx"]), float(d["dy"]), 0, 0)
    for _ in range(5):
        m.passo()
    assert (j.x, j.y) == (x0, y0)
    assert all(map(lambda v: v == v, (j.fx, j.fy)))  # mira continua válida (não NaN)
    m.entrada("x", 1.0, 0.0, 0, 0)
    m.passo()
    assert j.x > x0  # movimento normal continua funcionando


def test_nivel_sobe_no_mundo_e_grava_pontos():
    """Matar bichos sobe o nível na hora (evento) e o flush grava +5 pontos por nível."""
    import realtime
    with TestClient(server.app) as c:
        tok = c.post("/api/auth/cadastro", json={**CAD, "usuario": "Niv_01", "email": "n@b.com"}).json()["token"]
        doc = c.portal.call(lambda: database.personagens_col.find_one({"nome": "Niv_01"}))
        j = realtime.mundo.entrar(doc["id"], doc["nome"], doc)
        hp_antes = j.hp_max
        j.ganhar_pontos(20)  # 20 de 200 -> nível 5
        assert j.nivel == 5 and any(e["e"] == "nivel" and e["nv"] == 5 for e in j.eventos)
        assert j.hp_max == hp_antes + 4 * 2  # +2 de vida por nível
        c.portal.call(realtime.flush, doc["id"])
        p = c.get("/api/personagem", headers=H(tok)).json()
        assert p["nivel"] == 5 and p["pontos_livres"] == 100 + 4 * R.PONTOS_POR_NIVEL
        # flush repetido não paga de novo
        c.portal.call(realtime.flush, doc["id"])
        c.portal.call(realtime.aplicar_niveis, c.portal.call(lambda: database.personagens_col.find_one({"id": doc["id"]})))
        assert c.get("/api/personagem", headers=H(tok)).json()["pontos_livres"] == 120
        realtime.mundo.sair(doc["id"])


def test_defesa_e_dano_recebido():
    m = world.Mundo(); m.monstros = [world.Monstro(0, 3)]
    fraco = m.entrar("f", "F", {}); forte = m.entrar("g", "G", {"agilidade": 300})
    mon = m.monstros[0]
    for j in (fraco, forte):
        j.invuln_ate = 0
    # cada um apanha do bicho sozinho
    for j in (fraco, forte):
        outro = forte if j is fraco else fraco
        outro.x, outro.y = 10, 10
        j.x, j.y = mon.x + 30, mon.y; j.hp = j.hp_max; mon.cd = 0
        m.passo()
        ev = [e for e in j.eventos if e["e"] == "atingido"]
        assert ev, "deveria ter apanhado"
        j.dano_recebido = ev[-1]["v"]
    assert fraco.dano_recebido == round(22 - 20 / 3) and forte.dano_recebido < fraco.dano_recebido


def test_chefe_recompensa_todos():
    m = world.Mundo()
    m.monstros = [world.Monstro(0, 11)]
    boss = m.monstros[0]
    a = m.entrar("a", "A", {"forca": 400}); b = m.entrar("b", "B", {"forca": 400})
    for j in (a, b):
        j.invuln_ate = 0; j.x, j.y = boss.x - 40, boss.y; j.fx, j.fy = 1.0, 0.0
    boss.hp = 50  # quase morto
    m._dano_monstro(b, boss, 200)  # b só encosta
    boss.hp = 1
    m._dano_monstro(a, boss, 300)  # a finaliza
    assert boss.morto_ate > 0
    assert a.pend["nutrientes"] == R.MONSTROS[11]["nutrientes"] == b.pend["nutrientes"]
    assert a.pend["pontos"] == b.pend["pontos"] == R.MONSTROS[11]["pontos"]


def test_bichos_nascem_na_zona_certa():
    m = world.Mundo()
    assert len(m.monstros) == sum(R.MONSTROS_QTD.values())
    for mon in m.monstros:
        zona = mon.d.get("zona", mon.tier)
        assert world.tier_em(mon.x, mon.y, mon.mapa) == zona
        assert 0 < mon.x < R.MUNDO_L and 0 < mon.y < R.MUNDO_A


def test_bichos_nao_empilham():
    m = world.Mundo(); a, b = world.Monstro(0, 3), world.Monstro(1, 3)
    b.x, b.y = a.x, a.y
    m.monstros = [a, b]
    for _ in range(10): m._separar()
    assert world._dist(a.x, a.y, b.x, b.y) >= (a.d["r"] + b.d["r"]) * 0.84
