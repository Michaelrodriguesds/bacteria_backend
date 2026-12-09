"""Missões diárias, guildas, loja de créditos (VIP, visuais) e administração."""
from __future__ import annotations

import os
import re
import time
from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field

import realtime
import regras as R
import itens as I
from database import contas_col, guildas_col, movimentos_col, pedidos_col, personagens_col
from routers.auth import conta_logada

router = APIRouter(tags=["social"])


async def _p(conta: dict) -> dict:
    await realtime.flush_conta(conta["id"])
    p = await personagens_col.find_one({"conta_id": conta["id"]})
    if not p:
        raise HTTPException(404, "Personagem não encontrado.")
    return p


# ───────────────────────── missões diárias ─────────────────────────
# (resets mínimos, zona) — segue as camadas: Placa (1-5), Intestino (6-7), Pulmão (8-9), UTI (10-11)
ZONA_POR_RESET = [(0, 1), (1, 2), (3, 3), (8, 4), (14, 5), (18, 6), (21, 7), (24, 8), (28, 9), (32, 10), (36, 11)]
ZONA_MAX = 11


def zona_alvo(resets: int) -> int:
    return max(z for r, z in ZONA_POR_RESET if resets >= r)


def nome_zona(z: int) -> str:
    mp = R.mapa_da_zona(z)
    return f"Zona {z}" + (f" ({R.MAPAS[mp]['nome']})" if mp else "")


def missoes_do_dia(p: dict) -> list[dict]:
    z = zona_alvo(p.get("resets", 0))
    lista = [
        {"id": "m1", "titulo": f"Mate 40 bichos da {nome_zona(z)}", "chave": f"z{z}", "alvo": 40,
         "recompensa": {"nutrientes": 150 * z, "consumiveis": {"pocao_m": 3}}},
    ]
    if z < ZONA_MAX:
        lista.append({"id": "m2", "titulo": f"Desafio: mate 25 bichos da {nome_zona(z + 1)}", "chave": f"z{z + 1}", "alvo": 25,
                      "recompensa": {"nutrientes": 300 * z, "consumiveis": {"enz_lig": 1}}})
    else:
        lista.append({"id": "m2", "titulo": "Ajude a derrotar a Superbactéria KPC (UTI)", "chave": "chefe", "alvo": 1,
                      "recompensa": {"nutrientes": 3000, "consumiveis": {"enz_caos": 1, "enz_lig": 2}}})
    lista.append({"id": "m3", "titulo": "Mate 120 bichos em qualquer zona", "chave": "total", "alvo": 120,
                  "recompensa": {"nutrientes": 500 * z, "consumiveis": {"enz_mut": 1}}})
    diario = p.get("diario") or {}
    hoje = realtime.hoje_br()
    valido = diario.get("dia") == hoje
    for m in lista:
        if m["chave"] == "total":
            prog = sum(diario.get(f"z{i}", 0) for i in range(1, ZONA_MAX + 1)) if valido else 0
        else:
            prog = diario.get(m["chave"], 0) if valido else 0
        m["progresso"] = min(prog, m["alvo"])
        m["resgatada"] = valido and m["id"] in diario.get("resgatadas", [])
        m["pronta"] = prog >= m["alvo"] and not m["resgatada"]
        rec = m["recompensa"]
        partes = [f"{rec['nutrientes']} nutrientes"] + [f"{n}x {_nome_cons(k)}" for k, n in rec.get("consumiveis", {}).items()]
        m["recompensa_texto"] = " + ".join(partes)
    return lista


def _nome_cons(k: str) -> str:
    import itens as I
    return I.CONSUMIVEIS[k]["nome"]


@router.get("/missoes")
async def missoes(conta: dict = Depends(conta_logada)):
    p = await _p(conta)
    return {"missoes": missoes_do_dia(p), "dia": realtime.hoje_br(), "renova": "00:00 (Brasília)"}


@router.post("/missoes/{mid}/resgatar")
async def resgatar(mid: str, conta: dict = Depends(conta_logada)):
    p = await _p(conta)
    m = next((x for x in missoes_do_dia(p) if x["id"] == mid), None)
    if not m:
        raise HTTPException(404, "Missão não encontrada.")
    if m["resgatada"]:
        raise HTTPException(400, "Você já resgatou essa missão hoje.")
    if not m["pronta"]:
        raise HTTPException(400, "Missão ainda não concluída.")
    rec = m["recompensa"]
    inc = {"nutrientes": rec["nutrientes"], **{f"consumiveis.{k}": n for k, n in rec.get("consumiveis", {}).items()}}
    r = await personagens_col.update_one(
        {"id": p["id"], "diario.dia": realtime.hoje_br(), "diario.resgatadas": {"$ne": mid}},
        {"$inc": inc, "$addToSet": {"diario.resgatadas": mid}})
    if r.modified_count != 1:
        raise HTTPException(409, "Não foi possível resgatar agora.")
    await realtime.recarregar(p["id"])
    p = await personagens_col.find_one({"id": p["id"]})
    return {"missoes": missoes_do_dia(p), "msg": f"Recompensa: {m['recompensa_texto']}"}


# ───────────────────────── guildas ─────────────────────────
GUILDA_RE = re.compile(r"^[A-Za-z0-9]{3,12}$")
GUILDA_CUSTO = 20000
GUILDA_MAX = 20
GUILDA_RESETS = 1


async def _recarregar_membros(nome: str | None, extras: list[str] = ()):
    pids = list(extras)
    if nome:
        g = await guildas_col.find_one({"nome": nome})
        if g:
            pids += g["membros"]
    for pid in pids:
        await realtime.recarregar(pid)


@router.get("/guildas")
async def listar_guildas():
    gs = await guildas_col.find({}, {"_id": 0}).to_list(500)
    membros = await personagens_col.find({"guilda": {"$in": [g["nome"] for g in gs]}},
                                         {"_id": 0, "guilda": 1, "resets": 1}).to_list(10000)
    soma: dict[str, int] = {}
    for m in membros:
        soma[m["guilda"]] = soma.get(m["guilda"], 0) + m.get("resets", 0)
    saida = [{"nome": g["nome"], "mestre": g["mestre_nome"], "membros": len(g["membros"]), "resets": soma.get(g["nome"], 0)}
             for g in gs]
    saida.sort(key=lambda x: (-x["resets"], -x["membros"]))
    return {"guildas": [{"pos": i + 1, **g} for i, g in enumerate(saida)], "custo": GUILDA_CUSTO,
            "max": GUILDA_MAX, "resets_minimo": GUILDA_RESETS}


@router.get("/guildas/{nome}")
async def ver_guilda(nome: str):
    g = await guildas_col.find_one({"nome_lower": nome.lower()}, {"_id": 0})
    if not g:
        raise HTTPException(404, "Guilda não encontrada.")
    ms = await personagens_col.find({"guilda": g["nome"]}, {"_id": 0, "nome": 1, "resets": 1, "nivel": 1, "classe": 1}).to_list(50)
    ms.sort(key=lambda x: -x.get("resets", 0))
    return {"nome": g["nome"], "mestre": g["mestre_nome"], "membros": ms}


class GuildaIn(BaseModel):
    nome: str = Field(min_length=3, max_length=12)


@router.post("/guildas")
async def criar_guilda(dados: GuildaIn, conta: dict = Depends(conta_logada)):
    p = await _p(conta)
    if p.get("guilda"):
        raise HTTPException(400, "Saia da sua guilda primeiro.")
    if not GUILDA_RE.match(dados.nome):
        raise HTTPException(400, "Nome da guilda: 3 a 12 letras ou números.")
    if p.get("resets", 0) < GUILDA_RESETS:
        raise HTTPException(400, f"Precisa de {GUILDA_RESETS} reset para criar guilda.")
    if await guildas_col.find_one({"nome_lower": dados.nome.lower()}):
        raise HTTPException(409, "Já existe uma guilda com esse nome.")
    r = await personagens_col.update_one({"id": p["id"], "nutrientes": {"$gte": GUILDA_CUSTO}, "guilda": p.get("guilda")},
                                         {"$inc": {"nutrientes": -GUILDA_CUSTO}, "$set": {"guilda": dados.nome}})
    if r.modified_count != 1:
        raise HTTPException(400, f"Criar guilda custa {GUILDA_CUSTO} nutrientes.")
    await guildas_col.insert_one({"nome": dados.nome, "nome_lower": dados.nome.lower(), "mestre": p["id"],
                                  "mestre_nome": p["nome"], "membros": [p["id"]], "criada_em": datetime.now(timezone.utc)})
    await realtime.recarregar(p["id"])
    return {"msg": f"Guilda {dados.nome} criada!", "guilda": dados.nome}


@router.post("/guildas/{nome}/entrar")
async def entrar_guilda(nome: str, conta: dict = Depends(conta_logada)):
    p = await _p(conta)
    if p.get("guilda"):
        raise HTTPException(400, "Você já está numa guilda.")
    g = await guildas_col.find_one({"nome_lower": nome.lower()})
    if not g:
        raise HTTPException(404, "Guilda não encontrada.")
    r = await guildas_col.update_one({"nome": g["nome"], f"membros.{GUILDA_MAX - 1}": {"$exists": False}},
                                     {"$addToSet": {"membros": p["id"]}})
    if r.modified_count != 1:
        raise HTTPException(400, "Guilda cheia.")
    await personagens_col.update_one({"id": p["id"]}, {"$set": {"guilda": g["nome"]}})
    await realtime.recarregar(p["id"])
    return {"msg": f"Você entrou na guilda {g['nome']}.", "guilda": g["nome"]}


@router.post("/guildas/sair")
async def sair_guilda(conta: dict = Depends(conta_logada)):
    p = await _p(conta)
    nome = p.get("guilda")
    if not nome:
        raise HTTPException(400, "Você não está em guilda.")
    g = await guildas_col.find_one({"nome": nome})
    if g and g["mestre"] == p["id"]:  # mestre saindo desfaz a guilda (como no MU)
        await personagens_col.update_many({"guilda": nome}, {"$set": {"guilda": None}})
        await guildas_col.delete_one({"nome": nome})
        for pid in g["membros"]:
            await realtime.recarregar(pid)
        return {"msg": "Você era o mestre: a guilda foi desfeita."}
    await guildas_col.update_one({"nome": nome}, {"$pull": {"membros": p["id"]}})
    await personagens_col.update_one({"id": p["id"]}, {"$set": {"guilda": None}})
    await realtime.recarregar(p["id"])
    return {"msg": "Você saiu da guilda."}


class ExpulsarIn(BaseModel):
    nome: str


@router.post("/guildas/expulsar")
async def expulsar(dados: ExpulsarIn, conta: dict = Depends(conta_logada)):
    p = await _p(conta)
    g = await guildas_col.find_one({"nome": p.get("guilda")}) if p.get("guilda") else None
    if not g or g["mestre"] != p["id"]:
        raise HTTPException(403, "Só o mestre da guilda pode expulsar.")
    alvo = await personagens_col.find_one({"nome": dados.nome, "guilda": g["nome"]})
    if not alvo or alvo["id"] == p["id"]:
        raise HTTPException(404, "Membro não encontrado.")
    await guildas_col.update_one({"nome": g["nome"]}, {"$pull": {"membros": alvo["id"]}})
    await personagens_col.update_one({"id": alvo["id"]}, {"$set": {"guilda": None}})
    await realtime.recarregar(alvo["id"])
    return {"msg": f"{dados.nome} foi expulso."}


# ───────────────────────── loja de créditos / VIP ─────────────────────────
# Preço fixo, sem caixa de sorteio. Créditos só valem no jogo e não podem ser sacados.
# Enzimas (que têm chance de falha) NUNCA são vendidas aqui.
LOJA = {
    "vip7": {"nome": "VIP 7 dias", "preco": 90, "descricao": "+20% abate, +20% nutrientes e bolsa com 64 espaços.", "dias": 7},
    "vip30": {"nome": "VIP 30 dias", "preco": 300, "descricao": "+20% abate, +20% nutrientes e bolsa com 64 espaços.", "dias": 30},
    "acelera1h": {"nome": "Acelerador de abate (1 hora)", "preco": 40, "descricao": "+50% pontos de abate por 1 hora."},
    "visual_neon": {"nome": "Visual Neon", "preco": 120, "descricao": "Sua bactéria fica azul neon (só aparência).", "visual": "neon"},
    "visual_fogo": {"nome": "Visual Fogo", "preco": 120, "descricao": "Sua bactéria fica laranja-fogo (só aparência).", "visual": "fogo"},
    "visual_sombra": {"nome": "Visual Sombra", "preco": 120, "descricao": "Sua bactéria fica escura com brilho roxo (só aparência).", "visual": "sombra"},
}
PACOTES = [{"codigo": "c100", "creditos": 100, "preco": "R$ 5,00"}, {"codigo": "c300", "creditos": 300, "preco": "R$ 14,00"},
           {"codigo": "c1000", "creditos": 1000, "preco": "R$ 40,00"}, {"codigo": "c3000", "creditos": 3000, "preco": "R$ 110,00"}]


def _contato() -> dict:
    return {"whatsapp": os.environ.get("CONTATO_WHATSAPP", "").strip(), "email": os.environ.get("CONTATO_EMAIL", "").strip()}


def _idade(conta: dict) -> int:
    n = conta.get("nascimento")
    if not n:
        return 0
    if isinstance(n, datetime):
        n = n.date()
    hoje = date.today()
    return hoje.year - n.year - ((hoje.month, hoje.day) < (n.month, n.day))


@router.get("/loja")
async def loja(conta: dict = Depends(conta_logada)):
    p = await _p(conta)
    equip = [{**e, "item": {**e["item"], "comp": I.comparar(e["item"], p)}} for e in I.catalogo_creditos()]
    return {"itens": [{"codigo": k, **v} for k, v in LOJA.items()], "pacotes": PACOTES,
            "equipamentos": equip, "contato": _contato(),
            "creditos": conta.get("creditos", 0), "vip_ate": p.get("vip_ate_ts", 0),
            "acelera_ate": p.get("buff_abate_ate_ts", 0), "visual": p.get("visual"),
            "maior_idade": _idade(conta) >= R.IDADE_MINIMA_COMPRAS, "pix_ativo": False,
            "aviso": "Créditos valem só dentro do jogo e não podem ser sacados. Compras apenas para maiores de 18 anos."}


class LojaIn(BaseModel):
    codigo: str


@router.post("/loja/comprar")
async def loja_comprar(dados: LojaIn, conta: dict = Depends(conta_logada)):
    item = LOJA.get(dados.codigo)
    if not item:
        raise HTTPException(404, "Item não existe.")
    if _idade(conta) < R.IDADE_MINIMA_COMPRAS:
        raise HTTPException(403, "Compras na loja são só para maiores de 18 anos.")
    r = await contas_col.update_one({"id": conta["id"], "creditos": {"$gte": item["preco"]}},
                                    {"$inc": {"creditos": -item["preco"]}})
    if r.modified_count != 1:
        raise HTTPException(400, "Créditos insuficientes.")
    p = await _p(conta)
    agora = time.time()
    if "dias" in item:
        novo = max(agora, p.get("vip_ate_ts", 0)) + item["dias"] * 86400
        await personagens_col.update_one({"id": p["id"]}, {"$set": {"vip_ate_ts": novo}})
    elif dados.codigo == "acelera1h":
        novo = max(agora, p.get("buff_abate_ate_ts", 0)) + 3600
        await personagens_col.update_one({"id": p["id"]}, {"$set": {"buff_abate_ate_ts": novo}})
    elif "visual" in item:
        await personagens_col.update_one({"id": p["id"]}, {"$set": {"visual": item["visual"]}})
    await movimentos_col.insert_one({"conta_id": conta["id"], "usuario": conta["usuario"], "qtd": -item["preco"],
                                     "motivo": f"compra:{dados.codigo}", "em": datetime.now(timezone.utc)})
    await realtime.recarregar(p["id"])
    return {"msg": f"Você comprou {item['nome']}!"}


@router.post("/loja/visual-padrao")
async def visual_padrao(conta: dict = Depends(conta_logada)):
    p = await _p(conta)
    await personagens_col.update_one({"id": p["id"]}, {"$set": {"visual": None}})
    await realtime.recarregar(p["id"])
    return {"msg": "Visual padrão restaurado."}


class ItemCreditoIn(BaseModel):
    codigo: str = Field(max_length=40)


@router.post("/loja/comprar-item")
async def loja_comprar_item(dados: ItemCreditoIn, conta: dict = Depends(conta_logada)):
    """Compra um item Full ou raro com créditos. O item vai direto para a bolsa."""
    try:
        it, preco = I.criar_do_catalogo(dados.codigo)
    except (ValueError, IndexError):
        raise HTTPException(404, "Item não existe.")
    if _idade(conta) < R.IDADE_MINIMA_COMPRAS:
        raise HTTPException(403, "Compras na loja são só para maiores de 18 anos.")
    p = await _p(conta)
    cap = R.INV_MAX_VIP if p.get("vip_ate_ts", 0) > time.time() else R.INV_MAX
    if len(p.get("inventario") or []) >= cap:
        raise HTTPException(400, "Bolsa cheia. Abra espaço antes de comprar.")
    r = await contas_col.update_one({"id": conta["id"], "creditos": {"$gte": preco}}, {"$inc": {"creditos": -preco}})
    if r.modified_count != 1:
        raise HTTPException(400, "Créditos insuficientes.")
    await personagens_col.update_one({"id": p["id"]}, {"$push": {"inventario": it}, "$inc": {"inv_v": 1}})
    await movimentos_col.insert_one({"conta_id": conta["id"], "usuario": conta["usuario"], "qtd": -preco,
                                     "motivo": f"item:{dados.codigo}", "em": datetime.now(timezone.utc)})
    await realtime.recarregar(p["id"])
    return {"msg": f"{I.publico(it)['titulo']} foi para a sua bolsa!"}


class PedidoIn(BaseModel):
    pacote: str


def _pedido_publico(d: dict) -> dict:
    return {"id": d["id"], "creditos": d["creditos"], "preco": d["preco"], "status": d["status"],
            "usuario": d.get("usuario"), "em": d["em"].isoformat() if isinstance(d.get("em"), datetime) else d.get("em")}


@router.post("/loja/pedido")
async def criar_pedido(dados: PedidoIn, conta: dict = Depends(conta_logada)):
    """O jogador pede créditos; o dono recebe o pagamento pelo contato e aprova no /admin."""
    pac = next((x for x in PACOTES if x["codigo"] == dados.pacote), None)
    if not pac:
        raise HTTPException(404, "Pacote não existe.")
    if _idade(conta) < R.IDADE_MINIMA_COMPRAS:
        raise HTTPException(403, "Comprar créditos é só para maiores de 18 anos.")
    if await pedidos_col.count_documents({"conta_id": conta["id"], "status": "pendente"}) >= 3:
        raise HTTPException(400, "Você já tem 3 pedidos esperando. Aguarde a liberação.")
    import secrets
    pid = secrets.token_hex(3).upper()
    doc = {"id": pid, "conta_id": conta["id"], "usuario": conta["usuario"], "creditos": pac["creditos"],
           "preco": pac["preco"], "status": "pendente", "em": datetime.now(timezone.utc)}
    await pedidos_col.insert_one(doc)
    return {"pedido": _pedido_publico(doc), "contato": _contato(),
            "msg": f"Pedido {pid} criado. Entre em contato para pagar; os créditos entram assim que o dono liberar."}


@router.get("/loja/pedidos")
async def meus_pedidos(conta: dict = Depends(conta_logada)):
    ds = await pedidos_col.find({"conta_id": conta["id"]}, {"_id": 0}).sort("em", -1).limit(20).to_list(20)
    return {"pedidos": [_pedido_publico(d) for d in ds]}


# ───────────────────────── administração ─────────────────────────
def admin(x_admin_key: str | None = Header(default=None, alias="x-admin-key")):
    chave = os.environ.get("ADMIN_KEY", "")
    if not chave or x_admin_key != chave:
        raise HTTPException(403, "Chave de administrador inválida (configure ADMIN_KEY no servidor).")
    return True


class CreditoIn(BaseModel):
    usuario: str
    quantidade: int = Field(ge=-100000, le=100000)
    motivo: str = Field("pix", max_length=80)


@router.post("/admin/creditos")
async def admin_creditos(dados: CreditoIn, _: bool = Depends(admin)):
    conta = await contas_col.find_one({"usuario_lower": dados.usuario.lower()})
    if not conta:
        raise HTTPException(404, "Usuário não encontrado.")
    await contas_col.update_one({"id": conta["id"]}, {"$inc": {"creditos": dados.quantidade}})
    await movimentos_col.insert_one({"conta_id": conta["id"], "usuario": conta["usuario"], "qtd": dados.quantidade,
                                     "motivo": f"admin:{dados.motivo}", "em": datetime.now(timezone.utc)})
    novo = await contas_col.find_one({"id": conta["id"]})
    return {"msg": f"{dados.quantidade:+d} créditos para {conta['usuario']}.", "saldo": novo.get("creditos", 0)}


class BanirIn(BaseModel):
    usuario: str
    banir: bool = True


@router.post("/admin/banir")
async def admin_banir(dados: BanirIn, _: bool = Depends(admin)):
    r = await contas_col.update_one({"usuario_lower": dados.usuario.lower()}, {"$set": {"banido": dados.banir}})
    if r.matched_count != 1:
        raise HTTPException(404, "Usuário não encontrado.")
    return {"msg": f"{dados.usuario} {'banido' if dados.banir else 'liberado'}."}


@router.get("/admin/resumo")
async def admin_resumo(_: bool = Depends(admin)):
    movs = await movimentos_col.find({}, {"_id": 0}).sort("em", -1).limit(30).to_list(30)
    for m in movs:
        m["em"] = m["em"].isoformat() if isinstance(m.get("em"), datetime) else m.get("em")
    return {"online": len(realtime.mundo.jogadores), "contas": await contas_col.count_documents({}),
            "personagens": await personagens_col.count_documents({}), "movimentos": movs}


@router.get("/admin/pedidos")
async def admin_pedidos(status: str = "pendente", _: bool = Depends(admin)):
    ds = await pedidos_col.find({"status": status} if status != "todos" else {}, {"_id": 0}).sort("em", -1).limit(100).to_list(100)
    return {"pedidos": [_pedido_publico(d) for d in ds]}


@router.post("/admin/pedidos/{pid}/{acao}")
async def admin_decidir_pedido(pid: str, acao: str, _: bool = Depends(admin)):
    if acao not in ("aprovar", "recusar"):
        raise HTTPException(404, "Ação inválida.")
    novo = "aprovado" if acao == "aprovar" else "recusado"
    # só muda se ainda estiver pendente: impede liberar o mesmo pedido duas vezes
    d = await pedidos_col.find_one_and_update({"id": pid, "status": "pendente"}, {"$set": {"status": novo, "decidido_em": datetime.now(timezone.utc)}})
    if not d:
        raise HTTPException(400, "Pedido não encontrado ou já decidido.")
    if novo == "aprovado":
        await contas_col.update_one({"id": d["conta_id"]}, {"$inc": {"creditos": d["creditos"]}})
        await movimentos_col.insert_one({"conta_id": d["conta_id"], "usuario": d["usuario"], "qtd": d["creditos"],
                                         "motivo": f"pedido:{pid}", "em": datetime.now(timezone.utc)})
    return {"msg": f"Pedido {pid} {novo}." + (f" +{d['creditos']} créditos para {d['usuario']}." if novo == "aprovado" else "")}
