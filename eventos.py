"""Eventos com horário (funcionam de verdade no mundo), notícias e dados do Guia do site."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter

import itens as I
import regras as R

router = APIRouter(tags=["site"])
BR = timezone(timedelta(hours=-3))

# horários de Brasília
AGENDA = [
    {"codigo": "abate_dobrado", "nome": "Abate dobrado", "descricao": "Pontos de abate x2 em todo o mapa.",
     "horas": [12, 18, 21], "minuto": 0, "duracao": 15},
    {"codigo": "invasao", "nome": "Invasão Dourada", "descricao": "5 bactérias douradas aparecem, uma em cada zona. São fortes, dão 5x mais abate e sempre deixam itens bons e enzimas. Somem quando o evento acaba.",
     "horas": [10, 15, 23], "minuto": 0, "duracao": 15},
    {"codigo": "cacada", "nome": "Caçada à Superbactéria", "descricao": "O chefe renasce na Zona 5. Todos que causarem dano ganham a recompensa e os itens caem para quem pegar primeiro.",
     "horas": [20], "minuto": 30, "duracao": 20},
]

NOTICIAS = [
    {"data": "07/12/2026", "titulo": "Invasão Dourada, mascotes e seta de comparação",
     "texto": "Às 10h, 15h e 23h, 5 bactérias douradas invadem o mapa com prêmios melhores. O Mercador agora vende mascotes (Fago Guardião, Sombrio e Veloz). E ao tocar num item, uma seta mostra se ele é melhor ou pior que o seu."},
    {"data": "30/11/2026", "titulo": "Grande atualização: classes, itens e NPCs",
     "texto": "Chegaram as classes Clostridium (mago) e Lactobacillus (arqueiro/suporte), além de Pseudomonas, Myxococcus e Bacillus liberadas por resets. Itens com nível +11, itens Mutantes, enzimas, Máquina do Caos, flagelos (asas), poções, missões diárias e guildas."},
    {"data": "30/11/2026", "titulo": "10 tipos de bactéria pelo mapa",
     "texto": "Cada zona agora tem duas bactérias diferentes, com formatos reais: diplococos, estreptococos, sarcinas, espirilos, corinebactérias, vibriões, espiroquetas e mais."},
    {"data": "29/11/2026", "titulo": "Abertura do servidor",
     "texto": "Bem-vindo ao Bacteria! Mate bichos, suba até o nível 50, resete e volte mais forte."},
]


def _hoje_horario(ev, base: datetime) -> list[tuple[datetime, datetime]]:
    janelas = []
    for dia in (-1, 0, 1):
        for h in ev["horas"]:
            ini = (base + timedelta(days=dia)).replace(hour=h, minute=ev["minuto"], second=0, microsecond=0)
            janelas.append((ini, ini + timedelta(minutes=ev["duracao"])))
    return janelas


def evento_ativo(agora: datetime | None = None) -> dict | None:
    agora = agora or datetime.now(BR)
    for ev in AGENDA:
        for ini, fim in _hoje_horario(ev, agora):
            if ini <= agora < fim:
                return {**ev, "termina": fim.strftime("%H:%M")}
    return None


@router.get("/eventos")
async def eventos():
    agora = datetime.now(BR)
    saida = []
    for ev in AGENDA:
        prox = min(ini for ini, _ in _hoje_horario(ev, agora) if ini > agora)
        saida.append({"codigo": ev["codigo"], "nome": ev["nome"], "descricao": ev["descricao"], "duracao": ev["duracao"],
                      "proximo": prox.strftime("%H:%M"), "em_minutos": int((prox - agora).total_seconds() // 60)})
    ativo = evento_ativo(agora)
    return {"eventos": sorted(saida, key=lambda e: e["em_minutos"]), "fuso": "Brasília",
            "ativo": {"nome": ativo["nome"], "termina": ativo["termina"]} if ativo else None}


@router.get("/noticias")
async def noticias():
    return {"noticias": NOTICIAS}


@router.get("/como-resetar")
async def como_resetar():
    return {
        "passos": [
            f"Mate bichos (e jogadores fora da zona segura) para ganhar pontos de abate e subir de nível. Cada nível dá +{R.PONTOS_POR_NIVEL} pontos de atributo.",
            "Quanto mais longe do centro, mais fortes os bichos — e mais pontos, nutrientes e itens eles dão.",
            f"Chegue ao nível {R.NIVEL_MAX} (barra cheia) e junte os nutrientes do custo.",
            "Aperte Resetar: você volta ao nível 1 e os atributos zeram, mas recomeça com os pontos de TODOS os resets somados.",
            "Seus itens continuam com você. Morrer não perde nada.",
        ],
        "tabela": [{"resets": f"{a} a {b}" if b else f"{a}+",
                    "abate": R.abate_necessario(a - 1), "custo": R.custo_reset(a - 1),
                    "pontos": R.pontos_por_reset(a - 1)}
                   for a, b in [(1, 5), (6, 10), (11, 20), (21, None)]],
        "nivel_max": R.NIVEL_MAX, "pontos_por_nivel": R.PONTOS_POR_NIVEL,
    }


@router.get("/guia")
async def guia():
    """Tudo o que o site precisa para a página Guia (vem das regras, então nunca fica desatualizado)."""
    return {
        "classes": [{"codigo": k, "nome": c["nome"], "papel": c["papel"], "mu": c["mu"], "req_resets": c["req_resets"],
                     "forma": c["forma"], "descricao": c["descricao"], "ataque": c["ataque"],
                     "skill": c["skill"]["nome"], "base": c["base"]} for k, c in R.CLASSES.items()],
        "zonas": [{"zona": z, "bichos": [{"codigo": k, "nome": m["nome"], "hp": m["hp"], "dano": m["dano"], "defesa": m["def"],
                                          "pontos": m["pontos"], "nutrientes": m["nutrientes"], "chefe": bool(m.get("chefe"))}
                                         for k, m in R.MONSTROS.items() if m["zona"] == z]}
                  for _, z in R.ZONAS],
        "itens": [{"tipo": t, "estilo": e, "nomes": n, "req": [I.REQ_PODER_ASAS[i + 1] if t == "asas" else I.REQ_PODER[i + 1] for i in range(len(n))]}
                  for (t, e), n in I.NOMES.items()],
        "excelentes": {"ofensivas": [v[0] for v in I.EXC_OFENSIVAS.values()], "defensivas": [v[0] for v in I.EXC_DEFENSIVAS.values()]},
        "consumiveis": [{"codigo": k, **v} for k, v in I.CONSUMIVEIS.items()],
        "caos": [{"codigo": k, **v} for k, v in I.RECEITAS_CAOS.items()],
        "npcs": [{"codigo": k, "nome": v["nome"], "icone": v["icone"], "fala": v["fala"]} for k, v in I.NPCS.items()],
        "cores_dano": [
            {"tipo": "Normal", "cor": "#ffffff"}, {"tipo": "Crítico", "cor": "#7fd4ff"}, {"tipo": "Excelente", "cor": "#3dffb0"},
            {"tipo": "Magia", "cor": "#5b8cff"}, {"tipo": "Veneno", "cor": "#a6ff3c"}, {"tipo": "Reflexo", "cor": "#c77dff"},
            {"tipo": "Cura / poção", "cor": "#ff8fc8"}, {"tipo": "Dano recebido", "cor": "#ff4f5e"},
        ],
        "eventos": [{"nome": e["nome"], "descricao": e["descricao"], "horas": [f"{h:02d}:{e['minuto']:02d}" for h in e["horas"]],
                     "duracao": e["duracao"]} for e in AGENDA],
        "poder": "Poder = resets × 50 + nível. Itens melhores pedem mais poder.",
    }
