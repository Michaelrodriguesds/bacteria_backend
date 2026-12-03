"""Personagem: dados, atributos, reset, ranking."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

import time

import itens as I
import realtime
import regras as R
from database import personagens_col
from routers.auth import conta_logada

router = APIRouter(tags=["personagem"])


def _publico(p: dict) -> dict:
    resets = p["resets"]
    nivel = p.get("nivel", 1)
    classe = p.get("classe", R.CLASSE_INICIAL)
    c = R.CLASSES.get(classe, R.CLASSES[R.CLASSE_INICIAL])
    st = R.estatisticas(p["forca"], p["agilidade"], p["energia"], p["vida"], nivel=nivel, classe=classe,
                        bonus=I.bonus_total(p.get("equipado") or {}), resets=p.get("resets", 0))
    return {
        "nome": p["nome"], "classe": classe, "resets": resets,
        "classe_info": {"nome": c["nome"], "papel": c["papel"], "skill": c["skill"]["nome"], "ataque": c["ataque"],
                        "descricao": c["descricao"], "forma": c["forma"], "mu": c["mu"]},
        "classes": [{"codigo": k, "nome": v["nome"], "papel": v["papel"], "req_resets": v["req_resets"],
                     "liberada": resets >= v["req_resets"], "descricao": v["descricao"]} for k, v in R.CLASSES.items()],
        "nivel": nivel, "nivel_max": R.NIVEL_MAX, "pontos_por_nivel": R.PONTOS_POR_NIVEL,
        "pontos_apos_reset": R.pontos_apos_reset(resets + 1), "base": c["base"],
        "poder": R.poder(resets, nivel), "guilda": p.get("guilda"), "visual": p.get("visual"),
        "vip": p.get("vip_ate_ts", 0) > time.time(), "vip_ate": p.get("vip_ate_ts", 0),
        "pontos_abate": p["pontos_abate"], "abate_necessario": R.abate_necessario(resets),
        "nutrientes": p["nutrientes"], "custo_reset": R.custo_reset(resets),
        "ganha_pontos": R.pontos_por_reset(resets), "pontos_livres": p["pontos_livres"],
        "forca": p["forca"], "agilidade": p["agilidade"], "energia": p["energia"], "vida": p["vida"],
        "abates_total": p.get("abates_total", 0), "abates_pvp": p.get("abates_pvp", 0),
        "stats": st,
    }


async def _meu(conta: dict) -> dict:
    await realtime.flush_conta(conta["id"])
    p = await personagens_col.find_one({"conta_id": conta["id"]})
    if not p:
        raise HTTPException(404, "Personagem não encontrado.")
    return p


@router.get("/personagem")
async def meu_personagem(conta: dict = Depends(conta_logada)):
    p = await _meu(conta)
    await realtime.aplicar_niveis(p)
    return _publico(await personagens_col.find_one({"id": p["id"]}))


class DistribuirIn(BaseModel):
    forca: int = Field(0, ge=0, le=100000)
    agilidade: int = Field(0, ge=0, le=100000)
    energia: int = Field(0, ge=0, le=100000)
    vida: int = Field(0, ge=0, le=100000)


@router.post("/personagem/atributos")
async def distribuir(dados: DistribuirIn, conta: dict = Depends(conta_logada)):
    p = await _meu(conta)
    total = dados.forca + dados.agilidade + dados.energia + dados.vida
    if total <= 0:
        raise HTTPException(400, "Escolha ao menos 1 ponto.")
    # filtro atômico: só aplica se ainda houver pontos suficientes (evita corrida/duplo clique)
    r = await personagens_col.update_one(
        {"id": p["id"], "pontos_livres": {"$gte": total}},
        {"$inc": {"pontos_livres": -total, "forca": dados.forca, "agilidade": dados.agilidade,
                  "energia": dados.energia, "vida": dados.vida}},
    )
    if r.modified_count != 1:
        raise HTTPException(400, "Pontos livres insuficientes.")
    await realtime.recarregar(p["id"])
    return _publico(await personagens_col.find_one({"id": p["id"]}))


@router.post("/personagem/resetar")
async def resetar(conta: dict = Depends(conta_logada)):
    p = await _meu(conta)
    await realtime.aplicar_niveis(p)
    p = await personagens_col.find_one({"id": p["id"]})
    resets = p["resets"]
    precisa, custo = R.abate_necessario(resets), R.custo_reset(resets)
    if p["pontos_abate"] < precisa:
        raise HTTPException(400, f"Faltam {precisa - p['pontos_abate']} pontos de abate.")
    if p["nutrientes"] < custo:
        raise HTTPException(400, f"Faltam {custo - p['nutrientes']} nutrientes.")
    r = await personagens_col.update_one(
        {"id": p["id"], "resets": resets, "pontos_abate": {"$gte": precisa}, "nutrientes": {"$gte": custo}},
        {"$set": {"pontos_abate": 0, "nivel": 1, "pontos_livres": R.pontos_apos_reset(resets + 1),
                  "forca": 0, "agilidade": 0, "energia": 0, "vida": 0},
         "$inc": {"resets": 1, "nutrientes": -custo}},
    )
    if r.modified_count != 1:
        raise HTTPException(409, "Não foi possível resetar agora. Tente de novo.")
    await realtime.recarregar(p["id"], vida_cheia=True)
    return _publico(await personagens_col.find_one({"id": p["id"]}))


class ClasseIn(BaseModel):
    classe: str


@router.post("/personagem/classe")
async def trocar_classe(dados: ClasseIn, conta: dict = Depends(conta_logada)):
    """Troca de classe (as avançadas liberam por resets). Os pontos distribuídos voltam para você."""
    p = await _meu(conta)
    c = R.CLASSES.get(dados.classe)
    if not c:
        raise HTTPException(404, "Classe não existe.")
    if dados.classe == p.get("classe"):
        raise HTTPException(400, "Você já é dessa classe.")
    if p["resets"] < c["req_resets"]:
        raise HTTPException(400, f"{c['nome']} libera com {c['req_resets']} resets.")
    eq = dict(p.get("equipado") or {})
    inv = list(p.get("inventario") or [])
    arma = eq.get("arma")
    if arma and I.pode_equipar(arma, "arma", dados.classe, R.poder(p["resets"], p.get("nivel", 1))):
        if len(inv) >= R.INV_MAX:
            raise HTTPException(400, "Sua arma não serve na nova classe e a bolsa está cheia.")
        inv.append(eq.pop("arma"))
    devolve = p["forca"] + p["agilidade"] + p["energia"] + p["vida"]
    filtro = {"id": p["id"], "classe": p.get("classe")}
    filtro["inv_v"] = p["inv_v"] if "inv_v" in p else {"$exists": False}
    r = await personagens_col.update_one(filtro, {
        "$set": {"classe": dados.classe, "forca": 0, "agilidade": 0, "energia": 0, "vida": 0,
                 "equipado": eq, "inventario": inv},
        "$inc": {"pontos_livres": devolve, "inv_v": 1}})
    if r.modified_count != 1:
        raise HTTPException(409, "Tente de novo.")
    await realtime.recarregar(p["id"], vida_cheia=True)
    return _publico(await personagens_col.find_one({"id": p["id"]}))


@router.get("/ranking")
async def ranking(limite: int = 20, classe: str | None = None):
    limite = max(1, min(limite, 50))
    filtro = {"classe": classe} if classe in R.CLASSES else {}
    cur = personagens_col.find(filtro, {"_id": 0, "nome": 1, "classe": 1, "resets": 1, "abates_total": 1, "nivel": 1,
                                        "abates_pvp": 1, "pontos_abate": 1, "guilda": 1}).sort(
        [("resets", -1), ("pontos_abate", -1)]).limit(limite)
    itens = await cur.to_list(limite)
    killers = await personagens_col.find(filtro, {"_id": 0, "nome": 1, "abates_pvp": 1, "classe": 1}).sort(
        "abates_pvp", -1).limit(10).to_list(10)
    return {
        "resets": [{"pos": i + 1, **x} for i, x in enumerate(itens)],
        "killers": [{"pos": i + 1, **x} for i, x in enumerate(killers) if x.get("abates_pvp", 0) > 0],
        "online": len(realtime.mundo.jogadores),
    }
