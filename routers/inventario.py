"""Bolsa (inventário), equipamentos, enzimas, lojas dos NPCs e Máquina do Caos."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

import itens as I
import realtime
import regras as R
from database import personagens_col
from routers.auth import conta_logada

router = APIRouter(tags=["inventario"])


async def _doc(conta: dict) -> dict:
    await realtime.flush_conta(conta["id"])
    p = await personagens_col.find_one({"conta_id": conta["id"]})
    if not p:
        raise HTTPException(404, "Personagem não encontrado.")
    return p


def _filtro_versao(p: dict, extra: dict | None = None) -> dict:
    f = {"id": p["id"], **(extra or {})}
    f["inv_v"] = p["inv_v"] if "inv_v" in p else {"$exists": False}
    return f


async def _salvar(p: dict, set_: dict, inc: dict | None = None, extra_filtro: dict | None = None):
    """Grava só se ninguém mexeu na bolsa desde a leitura (evita duplicar item com dois cliques)."""
    upd = {"$set": set_, "$inc": {"inv_v": 1, **(inc or {})}}
    r = await personagens_col.update_one(_filtro_versao(p, extra_filtro), upd)
    if r.modified_count != 1:
        raise HTTPException(409, "A bolsa mudou agora há pouco. Tente de novo.")
    await realtime.recarregar(p["id"])


def _poder(p: dict) -> int:
    return R.poder(p.get("resets", 0), p.get("nivel", 1))


def _cap(p: dict) -> int:
    import time
    return R.INV_MAX_VIP if p.get("vip_ate_ts", 0) > time.time() else R.INV_MAX


def _resumo(p: dict) -> dict:
    eq = p.get("equipado") or {}
    st = R.estatisticas(p["forca"], p["agilidade"], p["energia"], p["vida"], nivel=p.get("nivel", 1),
                        classe=p.get("classe", R.CLASSE_INICIAL), bonus=I.bonus_total(eq), resets=p.get("resets", 0))
    cons = p.get("consumiveis") or {}
    return {
        "inventario": [{**I.publico(i), "comp": I.comparar(i, p)} for i in p.get("inventario") or []],
        "equipado": {s: (I.publico(eq[s]) if eq.get(s) else None) for s in I.SLOTS},
        "consumiveis": [{"codigo": k, "qtd": cons.get(k, 0), **v} for k, v in I.CONSUMIVEIS.items() if cons.get(k, 0) > 0],
        "capacidade": _cap(p), "nutrientes": p.get("nutrientes", 0), "poder": _poder(p),
        "classe": p.get("classe", R.CLASSE_INICIAL), "stats": st,
        "perto": [n for n in I.NPCS if realtime.perto_de_npc(p["id"], n)],
    }


def _achar(p: dict, uid: str) -> tuple[str, dict]:
    for it in p.get("inventario") or []:
        if it["uid"] == uid:
            return "inv", it
    for s, it in (p.get("equipado") or {}).items():
        if it and it["uid"] == uid:
            return s, it
    raise HTTPException(404, "Item não encontrado.")


@router.get("/inventario")
async def ver(conta: dict = Depends(conta_logada)):
    return _resumo(await _doc(conta))


class UidIn(BaseModel):
    uid: str = Field(min_length=4, max_length=40)


class SlotIn(BaseModel):
    slot: str


@router.post("/inventario/equipar")
async def equipar(dados: UidIn, conta: dict = Depends(conta_logada)):
    p = await _doc(conta)
    onde, it = _achar(p, dados.uid)
    if onde != "inv":
        raise HTTPException(400, "Esse item já está equipado.")
    eq = dict(p.get("equipado") or {})
    slot = I.slot_para(it, eq)
    motivo = I.pode_equipar(it, slot, p.get("classe", R.CLASSE_INICIAL), _poder(p))
    if motivo:
        raise HTTPException(400, motivo)
    inv = [i for i in p.get("inventario") or [] if i["uid"] != it["uid"]]
    if eq.get(slot):
        inv.append(eq[slot])  # troca: o antigo volta para a bolsa
    eq[slot] = it
    await _salvar(p, {"inventario": inv, "equipado": eq})
    return _resumo(await personagens_col.find_one({"id": p["id"]}))


@router.post("/inventario/desequipar")
async def desequipar(dados: SlotIn, conta: dict = Depends(conta_logada)):
    p = await _doc(conta)
    eq = dict(p.get("equipado") or {})
    if dados.slot not in I.SLOTS or not eq.get(dados.slot):
        raise HTTPException(400, "Nada equipado aí.")
    inv = list(p.get("inventario") or [])
    if len(inv) >= _cap(p):
        raise HTTPException(400, "Bolsa cheia.")
    inv.append(eq.pop(dados.slot))
    await _salvar(p, {"inventario": inv, "equipado": eq})
    return _resumo(await personagens_col.find_one({"id": p["id"]}))


@router.post("/inventario/descartar")
async def descartar(dados: UidIn, conta: dict = Depends(conta_logada)):
    p = await _doc(conta)
    onde, it = _achar(p, dados.uid)
    if onde != "inv":
        raise HTTPException(400, "Desequipe antes de descartar.")
    await _salvar(p, {"inventario": [i for i in p["inventario"] if i["uid"] != it["uid"]]})
    return _resumo(await personagens_col.find_one({"id": p["id"]}))


@router.post("/inventario/vender")
async def vender(dados: UidIn, conta: dict = Depends(conta_logada)):
    p = await _doc(conta)
    if not realtime.perto_de_npc(p["id"]):
        raise HTTPException(400, "Para vender, fique perto de um NPC na zona segura.")
    onde, it = _achar(p, dados.uid)
    if onde != "inv":
        raise HTTPException(400, "Desequipe antes de vender.")
    valor = I.valor_venda(it)
    await _salvar(p, {"inventario": [i for i in p["inventario"] if i["uid"] != it["uid"]]}, {"nutrientes": valor})
    return {**_resumo(await personagens_col.find_one({"id": p["id"]})), "msg": f"Vendido por {valor} nutrientes."}


class EnzimaIn(BaseModel):
    enzima: str
    uid: str = Field(min_length=4, max_length=40)


@router.post("/inventario/enzima")
async def usar_enzima(dados: EnzimaIn, conta: dict = Depends(conta_logada)):
    p = await _doc(conta)
    if dados.enzima not in ("enz_lig", "enz_mut", "enz_vit"):
        raise HTTPException(400, "Essa enzima é usada na Máquina do Caos.")
    if (p.get("consumiveis") or {}).get(dados.enzima, 0) < 1:
        raise HTTPException(400, "Você não tem essa enzima.")
    onde, it = _achar(p, dados.uid)
    novo = dict(it)
    try:
        ok, msg = I.aplicar_enzima(novo, dados.enzima)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if onde == "inv":
        set_ = {"inventario": [novo if i["uid"] == it["uid"] else i for i in p["inventario"]]}
    else:
        eq = dict(p["equipado"])
        eq[onde] = novo
        set_ = {"equipado": eq}
    await _salvar(p, set_, {f"consumiveis.{dados.enzima}": -1}, {f"consumiveis.{dados.enzima}": {"$gte": 1}})
    return {**_resumo(await personagens_col.find_one({"id": p["id"]})), "ok": ok, "msg": msg, "item": I.publico(novo)}


class MelhorarIn(BaseModel):
    uid: str = Field(min_length=4, max_length=40)
    proteger: bool = False


@router.post("/npc/melhorar")
async def melhorar(dados: MelhorarIn, conta: dict = Depends(conta_logada)):
    """Ferreiro: sobe o item +1 (até +15) pagando nutrientes. Funciona na bolsa ou equipado."""
    p = await _doc(conta)
    if not realtime.perto_de_npc(p["id"], "ferreiro"):
        raise HTTPException(400, "Chegue perto da Ferreira para melhorar itens.")
    onde, it = _achar(p, dados.uid)
    info = I.info_melhorar(it)
    if not info:
        raise HTTPException(400, "Esse item não pode ser melhorado.")
    custo = info["custo"]
    if p.get("nutrientes", 0) < custo:
        raise HTTPException(400, f"Faltam nutrientes: precisa de {custo}.")
    proteger = dados.proteger and info["perde"]
    if proteger and (p.get("consumiveis") or {}).get("enz_lig", 0) < 1:
        raise HTTPException(400, "Você não tem Enzima de Ligação para proteger.")
    novo = dict(it)
    try:
        ok, msg = I.melhorar(novo, proteger)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if onde == "inv":
        set_ = {"inventario": [novo if i["uid"] == it["uid"] else i for i in p["inventario"]]}
    else:
        eq = dict(p["equipado"])
        eq[onde] = novo
        set_ = {"equipado": eq}
    inc = {"nutrientes": -custo}
    filtro = {"nutrientes": {"$gte": custo}}
    if proteger:
        inc["consumiveis.enz_lig"] = -1
        filtro["consumiveis.enz_lig"] = {"$gte": 1}
    await _salvar(p, set_, inc, filtro)
    return {**_resumo(await personagens_col.find_one({"id": p["id"]})), "ok": ok, "msg": msg,
            "item": {**I.publico(novo), "melhorar": I.info_melhorar(novo)}}


# ───────── NPCs ─────────
@router.get("/npc/{npc}")
async def npc(npc: str, conta: dict = Depends(conta_logada)):
    if npc not in I.NPCS:
        raise HTTPException(404, "NPC não existe.")
    p = await _doc(conta)
    loja = I.loja_npc(npc)
    for l in loja:  # seta de comparação também nos itens à venda
        if l.get("item"):
            l["item"] = {**l["item"], "comp": I.comparar(l["item"], p)}
    saida = {"npc": {"codigo": npc, **I.NPCS[npc]}, "loja": loja, **_resumo(p)}
    if npc == "ferreiro":  # itens que dá para melhorar (bolsa + equipados)
        eq = p.get("equipado") or {}
        lista = [(i, "bolsa") for i in p.get("inventario") or []] + [(eq[s_], "equipado") for s_ in I.SLOTS if eq.get(s_)]
        saida["melhorar"] = [{**I.publico(i), "onde": onde, "melhorar": I.info_melhorar(i)} for i, onde in lista
                             if I.info_melhorar(i)]
        saida["enz_lig"] = (p.get("consumiveis") or {}).get("enz_lig", 0)
    if npc == "caos":
        saida["receitas"] = [{"codigo": k, **v} for k, v in I.RECEITAS_CAOS.items()]
    return saida


class CompraIn(BaseModel):
    npc: str
    codigo: str = Field(max_length=40)
    qtd: int = Field(1, ge=1, le=100)


@router.post("/npc/comprar")
async def comprar(dados: CompraIn, conta: dict = Depends(conta_logada)):
    p = await _doc(conta)
    if not realtime.perto_de_npc(p["id"], dados.npc):
        raise HTTPException(400, "Chegue perto do NPC para comprar.")
    tabela = {**R.POCOES, **R.ARREMESSAVEIS}
    if dados.npc == "mercador" and dados.codigo in tabela:
        custo = tabela[dados.codigo]["preco"] * dados.qtd
        r = await personagens_col.update_one({"id": p["id"], "nutrientes": {"$gte": custo}},
                                             {"$inc": {"nutrientes": -custo, f"consumiveis.{dados.codigo}": dados.qtd}})
        if r.modified_count != 1:
            raise HTTPException(400, "Nutrientes insuficientes.")
        await realtime.recarregar(p["id"])
        return {**_resumo(await personagens_col.find_one({"id": p["id"]})), "msg": f"Comprou {dados.qtd}x {tabela[dados.codigo]['nome']}."}
    if dados.npc == "mercador" and dados.codigo.startswith("mascote:"):
        try:
            t = int(dados.codigo.split(":")[1])
            m = I.MASCOTES[t]
        except (ValueError, KeyError, IndexError):
            raise HTTPException(400, "Mascote inválido.")
        it = I.novo_item("mascote", t)
        inv = list(p.get("inventario") or [])
        if len(inv) >= _cap(p):
            raise HTTPException(400, "Bolsa cheia.")
        if p.get("nutrientes", 0) < m["preco"]:
            raise HTTPException(400, "Nutrientes insuficientes.")
        await _salvar(p, {"inventario": inv + [it]}, {"nutrientes": -m["preco"]}, {"nutrientes": {"$gte": m["preco"]}})
        return {**_resumo(await personagens_col.find_one({"id": p["id"]})), "msg": f"Comprou {it['nome']}!"}
    if dados.npc == "ferreiro":
        try:
            tipo, estilo, tier = dados.codigo.split(":")
            tier_i = int(tier)
        except ValueError:
            raise HTTPException(400, "Item inválido.")
        if tier_i not in (1, 2, 3, 4, 5) or tipo not in ("arma", "armadura", "escudo", "pendente", "anel"):
            raise HTTPException(400, "O Ferreiro não vende isso.")
        it = I.novo_item(tipo, tier_i, None if estilo == "-" else estilo)
        custo = I.valor_venda(it) * 4
        inv = list(p.get("inventario") or [])
        if len(inv) >= _cap(p):
            raise HTTPException(400, "Bolsa cheia.")
        if p.get("nutrientes", 0) < custo:
            raise HTTPException(400, "Nutrientes insuficientes.")
        await _salvar(p, {"inventario": inv + [it]}, {"nutrientes": -custo}, {"nutrientes": {"$gte": custo}})
        return {**_resumo(await personagens_col.find_one({"id": p["id"]})), "msg": f"Comprou {it['nome']}."}
    raise HTTPException(400, "Esse NPC não vende isso.")


class CaosIn(BaseModel):
    receita: str
    uids: list[str] = Field(default_factory=list, max_length=4)


@router.post("/npc/caos")
async def caos(dados: CaosIn, conta: dict = Depends(conta_logada)):
    p = await _doc(conta)
    if not realtime.perto_de_npc(p["id"], "caos"):
        raise HTTPException(400, "Chegue perto da Máquina do Caos.")
    inv = list(p.get("inventario") or [])
    escolhidos = [i for i in inv if i["uid"] in set(dados.uids)]
    if not escolhidos:
        raise HTTPException(400, "Coloque os itens da bolsa na máquina (desequipe antes).")
    try:
        r = I.combinar(dados.receita, escolhidos, p.get("consumiveis") or {}, p.get("nutrientes", 0))
    except ValueError as e:
        raise HTTPException(400, str(e))
    if len(inv) - len(r["remover"]) + len(r["adicionar"]) > _cap(p):
        raise HTTPException(400, "Bolsa cheia.")
    novo_inv = [r["alterar"].get(i["uid"], i) for i in inv if i["uid"] not in r["remover"]] + r["adicionar"]
    inc = {"nutrientes": -r["gastar_nutrientes"], **{f"consumiveis.{k}": -n for k, n in r["gastar_cons"].items()}}
    filtro = {"nutrientes": {"$gte": r["gastar_nutrientes"]}, **{f"consumiveis.{k}": {"$gte": n} for k, n in r["gastar_cons"].items()}}
    await _salvar(p, {"inventario": novo_inv}, inc, filtro)
    return {**_resumo(await personagens_col.find_one({"id": p["id"]})), "ok": r["ok"], "msg": r["msg"], "chance": r["chance"]}
