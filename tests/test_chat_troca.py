"""Testes: chat, troca de itens, fôlego/velocidade pela evolução e fila de envio sem travar."""
import asyncio
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from mongomock_motor import AsyncMongoMockClient  # noqa: E402

import database  # noqa: E402

if not database.CONFIGURADO:
    database.configurar(AsyncMongoMockClient()["ct"])

from fastapi.testclient import TestClient  # noqa: E402

import itens as I  # noqa: E402
import realtime  # noqa: E402
import regras as R  # noqa: E402
import server  # noqa: E402
import world  # noqa: E402


class FakeCx:
    """Conexão de mentira que só guarda as mensagens."""
    def __init__(self):
        self.msgs = []
        self.vivo = True

    def mandar(self, m):
        self.msgs.append(m)


def _cad(c):
    u = f"Ct_{random.randint(10000, 99999)}"
    r = c.post("/api/auth/cadastro", json={"usuario": u, "email": f"{u.lower()}@x.com", "senha": "senha1234", "nascimento": "1990-01-01"})
    tok = r.json()["token"]
    d = c.portal.call(lambda: database.personagens_col.find_one({"nome": u}))
    return tok, u, d


def _entrar(c, d, x=2600, y=1200):
    j = realtime.mundo.entrar(d["id"], d["nome"], d)
    j.x, j.y = x, y
    cx = FakeCx()
    realtime.conexoes[d["id"]] = cx
    return j, cx


def _sair(*docs):
    for d in docs:
        realtime.conexoes.pop(d["id"], None)
        realtime.mundo.sair(d["id"])
        realtime._troca_de.pop(d["id"], None)


def test_chat_canais_privado_e_balao():
    with TestClient(server.app) as c:
        _, ua, da = _cad(c); _, ub, db_ = _cad(c); _, uc, dc = _cad(c)
        a, ca = _entrar(c, da); b, cb = _entrar(c, db_, 2650); far, cc = _entrar(c, dc, 300, 300)
        realtime._ult_chat.clear()
        c.portal.call(realtime.chat, da["id"], {"canal": "perto", "txt": "  oi   galera  "})
        assert cb.msgs[-1]["txt"] == "oi galera" and cb.msgs[-1]["de"] == ua
        assert not [m for m in cc.msgs if m.get("c") == "perto"]  # longe não recebe
        assert realtime.mundo.snapshot(db_["id"])["jog"][0]["fl"] == "oi galera" or any(o["fl"] for o in realtime.mundo.snapshot(db_["id"])["jog"])
        # rápido demais: aviso do sistema
        c.portal.call(realtime.chat, da["id"], {"canal": "perto", "txt": "spam"})
        assert ca.msgs[-1]["c"] == "sistema"
        realtime._ult_chat.clear()
        c.portal.call(realtime.chat, da["id"], {"txt": f"@{uc} segredo"})
        assert cc.msgs[-1]["c"] == "privado" and cc.msgs[-1]["txt"] == "segredo"
        assert not [m for m in cb.msgs if m.get("c") == "privado"]
        realtime._ult_chat.clear()
        c.portal.call(realtime.chat, da["id"], {"canal": "grupo", "txt": "x"})
        assert ca.msgs[-1]["c"] == "sistema"  # sem grupo
        realtime._ult_chat.clear()
        c.portal.call(realtime.chat, da["id"], {"canal": "geral", "txt": "a" * 500})
        assert len(cc.msgs[-1]["txt"]) == realtime.CHAT_MAX
        # mostrar item no chat
        realtime._ult_chat.clear()
        uid = da["equipado"]["arma"]["uid"]
        c.portal.call(realtime.chat, da["id"], {"canal": "perto", "item": uid})
        assert cb.msgs[-1]["item"]["uid"] == uid and cb.msgs[-1]["item"]["titulo"]
        _sair(da, db_, dc)


def test_troca_completa_e_segura():
    with TestClient(server.app) as c:
        ta, ua, da = _cad(c); tb, ub, db_ = _cad(c)
        anel = I.novo_item("anel", 2, exc=["ref"]); escudo = I.novo_item("escudo", 1)
        c.portal.call(lambda: database.personagens_col.update_one({"id": da["id"]}, {"$set": {"inventario": [anel], "nutrientes": 500}}))
        c.portal.call(lambda: database.personagens_col.update_one({"id": db_["id"]}, {"$set": {"inventario": [escudo], "nutrientes": 50}}))
        a, ca = _entrar(c, da); b, cb = _entrar(c, db_, 2650)
        call = lambda pid, m: c.portal.call(realtime.troca, pid, m)  # noqa: E731
        call(da["id"], {"acao": "pedir", "alvo": ub})
        assert cb.msgs[-1]["t"] == "troca_convite"
        call(db_["id"], {"acao": "aceitar"})
        assert ca.msgs[-1]["t"] == "troca" and cb.msgs[-1]["outro"]["nome"] == ua
        call(da["id"], {"acao": "oferecer", "uids": [anel["uid"], "naoexiste"], "nut": 9999})
        est = cb.msgs[-1]
        assert [i["uid"] for i in est["outro"]["itens"]] == [anel["uid"]] and est["outro"]["nut"] == 500  # limitado ao que tem
        call(db_["id"], {"acao": "oferecer", "uids": [escudo["uid"]], "nut": 0})
        call(da["id"], {"acao": "confirmar"})
        # B muda a oferta: a confirmação de A cai
        call(db_["id"], {"acao": "oferecer", "uids": [escudo["uid"]], "nut": 10})
        assert ca.msgs[-1]["eu"]["ok"] is False
        call(da["id"], {"acao": "oferecer", "uids": [anel["uid"]], "nut": 100})
        call(da["id"], {"acao": "confirmar"}); call(db_["id"], {"acao": "confirmar"})
        assert ca.msgs[-1]["t"] == "troca_fim" and "feita" in ca.msgs[-1]["msg"]
        pa = c.portal.call(lambda: database.personagens_col.find_one({"id": da["id"]}))
        pb = c.portal.call(lambda: database.personagens_col.find_one({"id": db_["id"]}))
        assert [i["uid"] for i in pa["inventario"]] == [escudo["uid"]] and pa["nutrientes"] == 500 - 100 + 10
        assert [i["uid"] for i in pb["inventario"]] == [anel["uid"]] and pb["nutrientes"] == 50 - 10 + 100
        # nova troca: item sumiu no meio -> cancela sem ninguém perder
        call(da["id"], {"acao": "pedir", "alvo": ub}); call(db_["id"], {"acao": "aceitar"})
        call(da["id"], {"acao": "oferecer", "uids": [escudo["uid"]]})
        c.portal.call(lambda: database.personagens_col.update_one({"id": da["id"]}, {"$set": {"inventario": []}}))
        call(da["id"], {"acao": "confirmar"}); call(db_["id"], {"acao": "confirmar"})
        assert "cancelada" in cb.msgs[-1]["msg"]
        pb2 = c.portal.call(lambda: database.personagens_col.find_one({"id": db_["id"]}))
        assert [i["uid"] for i in pb2["inventario"]] == [anel["uid"]]
        # longe não troca; sair cancela
        call(da["id"], {"acao": "pedir", "alvo": ub}); call(db_["id"], {"acao": "aceitar"})
        c.portal.call(realtime.cancelar_troca, db_["id"], "saiu")
        assert ca.msgs[-1]["t"] == "troca_fim"
        b.x = 100
        call(da["id"], {"acao": "pedir", "alvo": ub})
        assert "perto" in ca.msgs[-1]["msg"]
        _sair(da, db_)


def test_folego_e_velocidade_crescem_com_evolucao():
    novo = R.estatisticas(0, 0, 0, 0)
    forte = R.estatisticas(0, 300, 0, 200, resets=5)
    assert forte["folego_max"] > novo["folego_max"] + 100
    assert forte["cd_ataque"] < novo["cd_ataque"] and forte["ataques_por_s"] > novo["ataques_por_s"]
    assert R.estatisticas(0, 5000, 0, 0)["cd_ataque"] >= 0.22  # tem limite


def test_fila_de_envio_nao_perde_eventos():
    async def rodar():
        class WsLento:
            def __init__(self):
                self.recebidos = []

            async def send_json(self, m):
                await asyncio.sleep(0.05)
                self.recebidos.append(m)
        ws = WsLento()
        cx = realtime.Conexao(ws)
        for i in range(5):  # chegam mais rápido do que o celular consegue receber
            cx.mandar_snap({"t": "snap", "ev": [{"e": "dano", "v": i}], "fx": []})
        cx.mandar({"t": "chat", "txt": "oi"})
        await asyncio.sleep(0.3)
        cx.parar()
        evs = [e["v"] for m in ws.recebidos if m["t"] == "snap" for e in m["ev"]]
        assert sorted(evs) == [0, 1, 2, 3, 4]  # nenhum dano perdido
        assert any(m["t"] == "chat" for m in ws.recebidos)
    asyncio.run(rodar())
