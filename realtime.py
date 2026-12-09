"""WebSocket do mundo: um loop global de ticks; persistência por lotes."""
from __future__ import annotations

import asyncio
import time
from collections import deque
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from pymongo import ReturnDocument

import eventos
import itens as I
import regras as R
import world
import database
from database import contas_col, personagens_col

router = APIRouter(tags=["mundo"])

TIMEOUT_AUTH_S = 15
SNAP_CADA_TICKS = 2  # 10 Hz
FLUSH_CADA_S = 5.0
MAX_ONLINE = 150

mundo = world.Mundo()
_loop_task: asyncio.Task | None = None
_flush_task: asyncio.Task | None = None
_trava = asyncio.Lock()


class Conexao:
    """Cada jogador tem sua própria fila de envio: um celular com internet lenta não trava o jogo dos outros."""

    def __init__(self, ws: WebSocket):
        self.ws = ws
        self.snap: dict | None = None
        self.msgs: deque = deque(maxlen=200)
        self.evento = asyncio.Event()
        self.vivo = True
        self.task = asyncio.create_task(self._enviar())

    def mandar_snap(self, s: dict):
        if self.snap is not None:  # o anterior não saiu ainda: junta os eventos para não perder nada
            s["ev"] = self.snap["ev"] + s["ev"]
            s["fx"] = self.snap["fx"] + s["fx"]
        self.snap = s
        self.evento.set()

    def mandar(self, m: dict):
        self.msgs.append(m)
        self.evento.set()

    async def _enviar(self):
        try:
            while self.vivo:
                await self.evento.wait()
                self.evento.clear()
                while self.msgs:
                    await self.ws.send_json(self.msgs.popleft())
                if self.snap is not None:
                    s, self.snap = self.snap, None
                    await self.ws.send_json(s)
        except Exception:
            self.vivo = False

    def parar(self):
        self.vivo = False
        self.task.cancel()


conexoes: dict[str, Conexao] = {}


def enviar(pid: str, msg: dict):
    cx = conexoes.get(pid)
    if cx and cx.vivo:
        cx.mandar(msg)


def hoje_br() -> str:
    return (datetime.now(timezone.utc) - timedelta(hours=3)).strftime("%Y-%m-%d")


async def flush(pid: str):
    """Grava no banco o que foi ganho no mundo (abates, nutrientes, itens, poções, missões)."""
    j = mundo.jogadores.get(pid)
    if not j:
        return
    p = j.pend
    if not (p["pontos"] or p["nutrientes"] or p["abates"] or p["pvp"] or p["itens"] or p["cons"] or p["zonas"]):
        return
    j.pend = world.novo_pend()
    inc = {"pontos_abate": p["pontos"], "nutrientes": p["nutrientes"],
           "abates_total": p["abates"], "abates_pvp": p["pvp"]}
    for cod, n in p["cons"].items():
        if n:
            inc[f"consumiveis.{cod}"] = n
    upd: dict = {"$inc": inc}
    if p["itens"]:
        upd["$push"] = {"inventario": {"$each": p["itens"]}}
        inc["inv_v"] = 1
    hoje = hoje_br()
    if p["zonas"]:
        if j.diario_dia == hoje:
            for k, n in p["zonas"].items():
                inc[f"diario.{k}"] = n
        else:  # virou o dia: zera os contadores das missões
            upd["$set"] = {"diario": {"dia": hoje, "resgatadas": [], **p["zonas"]}}
            j.diario_dia = hoje
    doc = await personagens_col.find_one_and_update({"id": pid}, upd, return_document=ReturnDocument.AFTER)
    if doc:
        j.base_abate = doc.get("pontos_abate", 0)
        await aplicar_niveis(doc)


async def aplicar_niveis(doc: dict):
    """Se os pontos de abate passaram de um nível, grava o nível novo e dá +5 pontos por nível (MU)."""
    antigo = doc.get("nivel", 1)
    novo = R.nivel_de(doc.get("pontos_abate", 0), doc.get("resets", 0))
    if novo <= antigo:
        return
    filtro = {"id": doc["id"], "nivel": antigo}
    if antigo == 1 and "nivel" not in doc:
        filtro = {"id": doc["id"], "nivel": {"$exists": False}}
    await personagens_col.update_one(
        filtro, {"$set": {"nivel": novo}, "$inc": {"pontos_livres": (novo - antigo) * R.PONTOS_POR_NIVEL}})


async def recarregar(pid: str, vida_cheia: bool = False):
    """Chamado após reset/atributos/itens para o mundo enxergar os novos números."""
    j = mundo.jogadores.get(pid)
    if j:
        doc = await personagens_col.find_one({"id": pid})
        if doc:
            j.atualizar(doc)
            if vida_cheia:
                j.hp = j.hp_max


def perto_de_npc(pid: str, npc: str | None = None) -> bool:
    """O jogador precisa estar online e perto do NPC (ou de qualquer NPC)."""
    j = mundo.jogadores.get(pid)
    if not j or j.morto_ate:
        return False
    alvos = [npc] if npc else list(I.NPCS)
    return any(world._dist(j.x, j.y, *world.npc_pos(n)) <= I.DIST_NPC for n in alvos)


def _atualizar_evento():
    ativo = eventos.evento_ativo()
    nome = ativo["nome"] if ativo else ""
    codigo = ativo.get("codigo") if ativo else ""
    if nome != mundo.evento_nome:
        if codigo == "cacada":
            mundo.forcar_chefe()
        if codigo == "invasao":
            mundo.invasao_dourada()
            for pid in list(conexoes):
                _sistema(pid, "⚠️ INVASÃO DOURADA! Bactérias douradas apareceram em cada zona da Placa e nos mapas novos. Cace antes que sumam!")
        elif any(m.dourado for m in mundo.monstros):
            mundo.fim_invasao()
    mundo.evento_nome = nome
    mundo.mult_evento = 2.0 if ativo and ativo.get("codigo") == "abate_dobrado" else 1.0


async def _loop():
    prox = time.perf_counter()
    n = 0
    ult_flush = ult_evt = time.perf_counter()
    _atualizar_evento()
    while True:
        prox += world.TICK
        try:
            mundo.passo()
            n += 1
            if n % SNAP_CADA_TICKS == 0:
                for pid, cx in list(conexoes.items()):
                    if cx.vivo:
                        snap = mundo.snapshot(pid)
                        if snap:
                            cx.mandar_snap(snap)
                mundo.efeitos.clear()
            agora = time.perf_counter()
            if agora - ult_evt >= 1.0:
                ult_evt = agora
                _atualizar_evento()
            global _flush_task
            if agora - ult_flush >= FLUSH_CADA_S and (_flush_task is None or _flush_task.done()):
                # grava no banco EM PARALELO: o mundo não para esperando o banco responder
                ult_flush = agora
                _flush_task = asyncio.create_task(_flush_todos())
        except Exception as exc:  # o loop nunca pode morrer
            print(f"⚠️  erro no loop do mundo: {exc!r}")
        atraso = prox - time.perf_counter()
        if atraso > 0:
            await asyncio.sleep(atraso)
        else:
            prox = time.perf_counter()
            await asyncio.sleep(0)


async def _flush_todos():
    for pid in list(mundo.jogadores):
        try:
            await flush(pid)
        except Exception as exc:
            print(f"⚠️  erro ao gravar {pid}: {exc!r}")


async def garantir_loop():
    global _loop_task
    async with _trava:
        if _loop_task is None or _loop_task.done():
            _loop_task = asyncio.create_task(_loop())


def info_mundo() -> dict:
    return {"l": R.MUNDO_L, "a": R.MUNDO_A, "seg": R.ZONA_SEGURA, "zonas": R.ZONAS,
            "mapas": [{"id": k, "nome": v["nome"], "req": v["req"], "zonas": v["zonas"], "descricao": v["descricao"]}
                      for k, v in R.MAPAS.items()],
            "mons": {k: {"nome": v["nome"], "r": v["r"], "chefe": bool(v.get("chefe")), "zona": v["zona"],
                         "tier": R.tier_do_monstro(k)}
                     for k, v in R.MONSTROS.items()},
            "npcs": [{"cod": k, "nome": v["nome"], "icone": v["icone"], "fala": v["fala"],
                      "x": world.npc_pos(k)[0], "y": world.npc_pos(k)[1]} for k, v in I.NPCS.items()],
            "dist_npc": I.DIST_NPC,
            "skills": {k: {"nome": c["skill"]["nome"], "tipo": c["skill"]["tipo"]} for k, c in R.CLASSES.items()},
            "arremessos": {k: {"nome": v["nome"]} for k, v in R.ARREMESSAVEIS.items()}}


@router.websocket("/mundo/ws")
async def ws_mundo(ws: WebSocket):
    await ws.accept()
    pid = None
    try:
        msg = await asyncio.wait_for(ws.receive_json(), timeout=TIMEOUT_AUTH_S)
        token = msg.get("token") if isinstance(msg, dict) else None
        conta = await contas_col.find_one({"token": token}) if token else None
        if not conta or conta.get("banido"):
            await ws.send_json({"t": "erro", "msg": "Sessão inválida. Entre novamente."})
            await ws.close()
            return
        doc = await personagens_col.find_one({"conta_id": conta["id"]})
        if not doc:
            await ws.send_json({"t": "erro", "msg": "Personagem não encontrado."})
            await ws.close()
            return
        pid = doc["id"]
        if pid in conexoes:  # uma sessão por personagem: a nova derruba a antiga
            antiga = conexoes.pop(pid)
            antiga.parar()
            try:
                await antiga.ws.send_json({"t": "erro", "msg": "Você entrou em outro dispositivo."})
                await antiga.ws.close()
            except Exception:
                pass
            await cancelar_troca(pid, "O outro jogador saiu.")
            await flush(pid)
            mundo.sair(pid)
        if len(conexoes) >= MAX_ONLINE:
            await ws.send_json({"t": "erro", "msg": "Servidor cheio. Tente em instantes."})
            await ws.close()
            return
        mundo.entrar(pid, doc["nome"], doc)
        await ws.send_json({"t": "ola", "mundo": info_mundo(), "nome": doc["nome"]})
        cx = Conexao(ws)
        conexoes[pid] = cx
        await garantir_loop()
        while True:
            m = await ws.receive_json()
            if isinstance(m, dict) and m.get("t") == "in":
                try:
                    mundo.entrada(pid, float(m.get("dx", 0)), float(m.get("dy", 0)),
                                  m.get("atk"), m.get("skill"), m.get("pot"),
                                  m.get("auto"), m.get("autoS"), m.get("arr"))
                except (TypeError, ValueError):
                    pass
            elif isinstance(m, dict) and m.get("t") == "party" and isinstance(m.get("acao"), str):
                alvo = m.get("alvo")
                mundo.party(pid, m["acao"], str(alvo)[:40] if alvo else None)
            elif isinstance(m, dict) and m.get("t") == "mapa":
                erro = mundo.teleportar(pid, m.get("id"))
                if erro:
                    enviar(pid, {"t": "aviso", "msg": erro})
            elif isinstance(m, dict) and m.get("t") == "chat":
                await chat(pid, m)
            elif isinstance(m, dict) and m.get("t") == "troca" and isinstance(m.get("acao"), str):
                await troca(pid, m)
    except (WebSocketDisconnect, asyncio.TimeoutError):
        pass
    except Exception as exc:
        print(f"⚠️  ws mundo: {exc!r}")
    finally:
        cx = conexoes.get(pid) if pid else None
        if cx and cx.ws is ws:
            conexoes.pop(pid, None)
            cx.parar()
            await cancelar_troca(pid, "O outro jogador saiu do jogo.")
            await flush(pid)
            mundo.sair(pid)


async def flush_conta(conta_id: str):
    doc = await personagens_col.find_one({"conta_id": conta_id}, {"id": 1})
    if doc:
        await flush(doc["id"])


# ═════════════════════════ CHAT (como o do MU) ═════════════════════════
CHAT_MAX = 120
CHAT_INTERVALO_S = 0.8
CHAT_RAIO = 900
CANAIS = ("perto", "geral", "grupo", "guilda")
_ult_chat: dict[str, float] = {}


def _sistema(pid: str, txt: str):
    enviar(pid, {"t": "chat", "c": "sistema", "de": "", "txt": txt})


async def _item_do_jogador(pid: str, uid: str) -> dict | None:
    doc = await personagens_col.find_one({"id": pid}, {"inventario": 1, "equipado": 1})
    if not doc:
        return None
    for it in list(doc.get("inventario") or []) + [i for i in (doc.get("equipado") or {}).values() if i]:
        if it.get("uid") == uid:
            return I.publico(it)
    return None


async def chat(pid: str, m: dict):
    """Canais: perto (quem está na tela), geral (todos), grupo, guilda e privado (@nome mensagem)."""
    j = mundo.jogadores.get(pid)
    if not j:
        return
    agora = time.monotonic()
    if agora - _ult_chat.get(pid, 0) < CHAT_INTERVALO_S:
        return _sistema(pid, "Calma! Espere um pouquinho para mandar outra mensagem.")
    txt = " ".join(str(m.get("txt") or "").split())[:CHAT_MAX]
    canal = m.get("canal") if m.get("canal") in CANAIS else "perto"
    item = await _item_do_jogador(pid, str(m["item"])[:40]) if m.get("item") else None
    if not txt and not item:
        return
    _ult_chat[pid] = agora
    para = None
    if txt.startswith("@"):
        nome, _, resto = txt[1:].partition(" ")
        alvo = next((o for o in mundo.jogadores.values() if o.nome.lower() == nome.lower()), None)
        if not alvo:
            return _sistema(pid, f"{nome} não está online.")
        canal, txt, para = "privado", resto.strip(), alvo.nome
        if not txt and not item:
            return
        destino = {pid, alvo.id}
    elif canal == "perto":
        destino = {o.id for o in mundo.jogadores.values() if o.mapa == j.mapa and world._dist(j.x, j.y, o.x, o.y) <= CHAT_RAIO}
    elif canal == "geral":
        destino = set(mundo.jogadores)
    elif canal == "grupo":
        if not j.grupo:
            return _sistema(pid, "Você não está em grupo. Toque em 👥 Grupo para convidar alguém.")
        destino = {o.id for o in mundo._membros(j)}
    else:
        if not j.guilda:
            return _sistema(pid, "Você não está em guilda.")
        destino = {o.id for o in mundo.jogadores.values() if o.guilda == j.guilda}
    msg = {"t": "chat", "c": canal, "de": j.nome, "txt": txt, "item": item, "para": para}
    for d in destino:
        enviar(d, msg)
    if canal in ("perto", "geral") and txt:
        j.fala = (txt[:60], mundo.t + 4.0)  # balão em cima do personagem


# ═════════════════════════ TROCA DE ITENS (como o Trade do MU) ═════════════════════════
TROCA_DIST = 400
TROCA_MAX_ITENS = 8
TROCA_CONVITE_S = 30
_trocas: dict[int, dict] = {}
_troca_de: dict[str, int] = {}
_convites_troca: dict[str, tuple[str, float]] = {}
_prox_troca = [1]


def _estado_troca(tid: int, para: str) -> dict:
    t = _trocas[tid]
    outro = t["b"] if para == t["a"] else t["a"]

    def lado(p):
        return {"nome": t["nomes"][p], "itens": t["itens"][p], "nut": t["nut"][p], "ok": t["ok"][p]}

    return {"t": "troca", "id": tid, "eu": lado(para), "outro": lado(outro)}


def _avisar_troca(tid: int):
    t = _trocas[tid]
    for p in (t["a"], t["b"]):
        enviar(p, _estado_troca(tid, p))


async def cancelar_troca(pid: str, motivo: str = "Troca cancelada."):
    _convites_troca.pop(pid, None)
    tid = _troca_de.pop(pid, None)
    if tid and tid in _trocas:
        t = _trocas.pop(tid)
        outro = t["b"] if pid == t["a"] else t["a"]
        _troca_de.pop(outro, None)
        enviar(outro, {"t": "troca_fim", "msg": motivo})
        enviar(pid, {"t": "troca_fim", "msg": "Troca cancelada."})


async def troca(pid: str, m: dict):
    j = mundo.jogadores.get(pid)
    if not j:
        return
    acao = m["acao"]
    aviso = lambda txt: enviar(pid, {"t": "troca_aviso", "msg": txt})  # noqa: E731
    if acao == "pedir":
        alvo_txt = str(m.get("alvo") or "")[:40]
        o = mundo.jogadores.get(alvo_txt) or next((x for x in mundo.jogadores.values() if x.nome.lower() == alvo_txt.lower()), None)
        if not o or o is j:
            return aviso("Jogador não encontrado.")
        if pid in _troca_de or o.id in _troca_de:
            return aviso("Um de vocês já está em uma troca.")
        if o.mapa != j.mapa or world._dist(j.x, j.y, o.x, o.y) > TROCA_DIST:
            return aviso("Chegue mais perto para trocar.")
        _convites_troca[o.id] = (pid, time.monotonic() + TROCA_CONVITE_S)
        enviar(o.id, {"t": "troca_convite", "de": j.nome})
        return aviso(f"Pedido de troca enviado para {o.nome}.")
    if acao == "aceitar":
        conv = _convites_troca.pop(pid, None)
        if not conv or conv[1] < time.monotonic() or conv[0] not in mundo.jogadores:
            return aviso("O pedido de troca expirou.")
        de = conv[0]
        if pid in _troca_de or de in _troca_de:
            return aviso("Um de vocês já está em uma troca.")
        tid = _prox_troca[0]
        _prox_troca[0] += 1
        _trocas[tid] = {"a": de, "b": pid, "nomes": {de: mundo.jogadores[de].nome, pid: j.nome},
                        "uids": {de: [], pid: []}, "itens": {de: [], pid: []}, "nut": {de: 0, pid: 0},
                        "ok": {de: False, pid: False}}
        _troca_de[de] = _troca_de[pid] = tid
        return _avisar_troca(tid)
    if acao == "recusar":
        conv = _convites_troca.pop(pid, None)
        if conv:
            enviar(conv[0], {"t": "troca_aviso", "msg": f"{j.nome} recusou a troca."})
        return
    if acao == "cancelar":
        return await cancelar_troca(pid, f"{j.nome} cancelou a troca.")
    tid = _troca_de.get(pid)
    if not tid or tid not in _trocas:
        return aviso("Você não está em uma troca.")
    t = _trocas[tid]
    if acao == "oferecer":
        uids = list(dict.fromkeys(str(u)[:40] for u in (m.get("uids") or [])))[:TROCA_MAX_ITENS]
        try:
            nut = max(0, int(m.get("nut") or 0))
        except (TypeError, ValueError):
            nut = 0
        await flush(pid)
        doc = await personagens_col.find_one({"id": pid}, {"inventario": 1, "nutrientes": 1})
        inv = {i["uid"]: i for i in (doc or {}).get("inventario") or []}
        uids = [u for u in uids if u in inv]  # só itens da bolsa (desequipe antes)
        t["uids"][pid] = uids
        t["itens"][pid] = [I.publico(inv[u]) for u in uids]
        t["nut"][pid] = min(nut, (doc or {}).get("nutrientes", 0))
        t["ok"] = {t["a"]: False, t["b"]: False}  # mudou a oferta: os dois precisam confirmar de novo
        return _avisar_troca(tid)
    if acao == "confirmar":
        t["ok"][pid] = True
        _avisar_troca(tid)
        if all(t["ok"].values()):
            await _executar_troca(tid)


async def _executar_troca(tid: int):
    """Faz a troca no banco com segurança: se algo mudou no meio, ninguém perde nada."""
    t = _trocas.get(tid)
    if not t:
        return
    a, b = t["a"], t["b"]

    def fim(msg):
        _trocas.pop(tid, None)
        _troca_de.pop(a, None)
        _troca_de.pop(b, None)
        for p in (a, b):
            enviar(p, {"t": "troca_fim", "msg": msg})

    ja, jb = mundo.jogadores.get(a), mundo.jogadores.get(b)
    if not ja or not jb or ja.mapa != jb.mapa or world._dist(ja.x, ja.y, jb.x, jb.y) > TROCA_DIST * 1.5:
        return fim("Troca cancelada: vocês se afastaram.")
    await flush(a)
    await flush(b)
    da = await personagens_col.find_one({"id": a})
    db_ = await personagens_col.find_one({"id": b})
    inv_a, inv_b = list(da.get("inventario") or []), list(db_.get("inventario") or [])
    sai_a = [i for i in inv_a if i["uid"] in t["uids"][a]]
    sai_b = [i for i in inv_b if i["uid"] in t["uids"][b]]
    if len(sai_a) != len(t["uids"][a]) or len(sai_b) != len(t["uids"][b]):
        return fim("Troca cancelada: algum item não está mais na bolsa.")
    if da.get("nutrientes", 0) < t["nut"][a] or db_.get("nutrientes", 0) < t["nut"][b]:
        return fim("Troca cancelada: nutrientes insuficientes.")
    cap = lambda d: R.INV_MAX_VIP if d.get("vip_ate_ts", 0) > time.time() else R.INV_MAX  # noqa: E731
    novo_a = [i for i in inv_a if i not in sai_a] + sai_b
    novo_b = [i for i in inv_b if i not in sai_b] + sai_a
    if len(novo_a) > cap(da) or len(novo_b) > cap(db_):
        return fim("Troca cancelada: bolsa cheia.")
    saldo_a = t["nut"][b] - t["nut"][a]
    filtro = lambda d, nut: {"id": d["id"], "nutrientes": {"$gte": nut},  # noqa: E731
                             "inv_v": d["inv_v"] if "inv_v" in d else {"$exists": False}}
    r1 = await personagens_col.update_one(filtro(da, t["nut"][a]), {"$set": {"inventario": novo_a}, "$inc": {"nutrientes": saldo_a, "inv_v": 1}})
    if r1.modified_count != 1:
        return fim("Troca cancelada: a bolsa mudou. Tente de novo.")
    r2 = await personagens_col.update_one(filtro(db_, t["nut"][b]), {"$set": {"inventario": novo_b}, "$inc": {"nutrientes": -saldo_a, "inv_v": 1}})
    if r2.modified_count != 1:  # desfaz o lado A
        await personagens_col.update_one({"id": a}, {"$set": {"inventario": inv_a}, "$inc": {"nutrientes": -saldo_a, "inv_v": 1}})
        return fim("Troca cancelada: a bolsa mudou. Tente de novo.")
    try:
        await database.db["trocas"].insert_one({"a": t["nomes"][a], "b": t["nomes"][b], "itens_a": [i["uid"] for i in sai_a],
                                                "itens_b": [i["uid"] for i in sai_b], "nut_a": t["nut"][a], "nut_b": t["nut"][b],
                                                "em": datetime.now(timezone.utc)})
    except Exception:
        pass
    await recarregar(a)
    await recarregar(b)
    fim("✅ Troca feita!")
