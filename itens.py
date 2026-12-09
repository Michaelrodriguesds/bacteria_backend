"""
Itens no estilo MU Online, adaptados para bactérias.

MU                      →  Bactéria
Arma                    →  Toxina (corpo), Vesícula/Cetro (magia) ou Pilus atirador (distância)
Armadura                →  Parede celular
Escudo                  →  Cápsula
Asas                    →  Flagelo (só pela Máquina do Caos)
Colar / Pendant         →  Plasmídeo (opções de ataque)
Anéis                   →  Pili (dois espaços, opções de defesa)
Item Excellent          →  Item MUTANTE (nome verde, até 2 opções especiais)
Jewel of Bless          →  Enzima de Ligação   (+1 a +6, 100%)
Jewel of Soul           →  Enzima Mutagênica   (até +9, 50%; 75% com Sorte)
Jewel of Life           →  Proteína Vital      (opção +4/+8/+12/+16, 50%)
Jewel of Chaos          →  Enzima do Caos      (combinações na Máquina do Caos)
Zen                     →  Nutrientes

Importante (ECA Digital / sem sorteio pago): as enzimas NUNCA são vendidas por créditos;
só caem dos bichos. Assim, a chance de falha nunca é algo que se compra com dinheiro.
"""
from __future__ import annotations

import random
import uuid

import regras as R

SLOTS = ("arma", "armadura", "escudo", "asas", "pendente", "anel1", "anel2", "mascote")
TIPO_DO_SLOT = {"arma": "arma", "armadura": "armadura", "escudo": "escudo", "asas": "asas", "mascote": "mascote",
                "pendente": "pendente", "anel1": "anel", "anel2": "anel"}

NOMES = {
    ("arma", "corpo"): ["Toxina Serrilhada", "Exotoxina Afiada", "Lâmina de Hemolisina", "Toxina Necrosante", "Superantígeno",
                        "Toxina Shiga", "Lâmina Tuberculosa", "Toxina KPC"],
    ("arma", "magia"): ["Vesícula Tóxica", "Bastão de Endotoxina", "Cetro de Lipopolissacarídeo", "Orbe Botulínico", "Cajado Tetânico",
                        "Cetro Entérico", "Orbe Pulmonar", "Cajado Carbapenêmico"],
    ("arma", "distancia"): ["Pilus Atirador", "Arco de Fímbria", "Lançador de Ácido", "Besta de Bacteriocina", "Arco Fágico",
                            "Arco de Flagelina", "Besta Micobacteriana", "Arco Resistente"],
    ("armadura", None): ["Membrana Simples", "Parede de Peptidoglicano", "Parede Espessa", "Parede Micólica", "Carapaça de Esporo",
                         "Parede Entérica", "Couraça de Cera", "Carapaça Multirresistente"],
    ("escudo", None): ["Cápsula Fina", "Cápsula Viscosa", "Cápsula Polissacarídica", "Biofilme Denso", "Escudo de Esporo",
                       "Biofilme Intestinal", "Cápsula Pneumocócica", "Biofilme Hospitalar"],
    ("pendente", None): ["Plasmídeo Pequeno", "Plasmídeo de Virulência", "Plasmídeo R", "Plasmídeo Conjugativo", "Megaplasmídeo",
                         "Plasmídeo Entérico", "Plasmídeo de Koch", "Plasmídeo KPC"],
    ("anel", None): ["Pili Curto", "Pili de Adesão", "Pili Tipo IV", "Pili Sexual", "Pili Ancestral",
                     "Pili Entérico", "Pili Pulmonar", "Pili Resistente"],
    ("asas", None): ["Flagelo Primitivo", "Flagelo Polar", "Flagelo Peritríquio"],
    # mascotes (os "pets" do MU: Anjo Guardião, Imp e Uniria) — o tier é a espécie
    ("mascote", None): ["Fago Guardião", "Fago Sombrio", "Fago Veloz"],
}
ESTILOS = ("corpo", "magia", "distancia")

BASE = {  # tiers 6 a 8 só caem nos mapas novos (Intestino, Pulmão e UTI)
    "arma": [8, 22, 50, 110, 230, 340, 480, 660],
    "armadura": [5, 14, 32, 70, 140, 210, 300, 410],
    "escudo": [3, 8, 18, 40, 80, 120, 170, 230],
    "pendente": [3, 6, 9, 12, 16, 20, 25, 31],       # % de dano
    "anel": [20, 50, 120, 260, 520, 800, 1150, 1600],  # vida
}
TIER_MAX = 8
ASAS = [  # (dano%, absorção%, velocidade)
    (12, 12, 20), (20, 20, 30), (32, 28, 40),
]
REQ_PODER = {1: 0, 2: 20, 3: 100, 4: 400, 5: 900, 6: 1250, 7: 1600, 8: 2000}  # 50 = 1 reset
REQ_PODER_ASAS = {1: 100, 2: 400, 3: 900}
NV_MAX = 15  # o Ferreiro sobe até +15

# opções excelentes (as mesmas do MU)
EXC_OFENSIVAS = {
    "exc": ("Chance de dano excelente +10%", "exc_chance", 10),
    "dmg": ("Dano +4%", "dano_pct", 4),
    "vel": ("Velocidade de ataque +7%", "vel_atk", 7),
    "vida_abate": ("Recupera vida ao matar (1/8)", "hp_abate", 1),
}
EXC_DEFENSIVAS = {
    "hp": ("Vida máxima +4%", "hp_pct", 4),
    "dd": ("Redução de dano +4%", "dd", 4),
    "ref": ("Reflete dano +5%", "reflexo", 5),
    "nutr": ("Nutrientes dos bichos +30%", "nutr_pct", 30),
}
OFENSIVOS = ("arma", "pendente")

CONSUMIVEIS = {
    **{k: {"nome": v["nome"], "tipo": "pocao", "descricao": f"Recupera {v['fixa']} + {int(v['pct'] * 100)}% da vida."} for k, v in R.POCOES.items()},
    **{k: {"nome": v["nome"], "tipo": "arremesso", "descricao": v["descricao"]} for k, v in R.ARREMESSAVEIS.items()},
    "enz_lig": {"nome": "Enzima de Ligação", "tipo": "enzima", "descricao": "Sobe o item de +0 até +6. Sempre funciona. (Jewel of Bless)"},
    "enz_mut": {"nome": "Enzima Mutagênica", "tipo": "enzima", "descricao": "Sobe o item até +9 com 50% de chance (75% com Sorte). Se falhar: até +6 perde 1 nível; em +7 e +8 volta para +0. (Jewel of Soul)"},
    "enz_vit": {"nome": "Proteína Vital", "tipo": "enzima", "descricao": "Adiciona opção +4 (até +16). 50% de chance; se falhar perde 1 passo. (Jewel of Life)"},
    "enz_caos": {"nome": "Enzima do Caos", "tipo": "enzima", "descricao": "Usada nas combinações da Máquina do Caos (flagelos e +10/+11). (Jewel of Chaos)"},
}
CONSUMIVEIS["enz_lig"]["descricao"] += " No Ferreiro, protege o item: se a melhoria falhar, não perde nível."


def nome_item(it: dict) -> str:
    lista = NOMES.get((it["tipo"], it.get("estilo"))) or NOMES[(it["tipo"], None)]
    return lista[it["tier"] - 1]


def novo_item(tipo: str, tier: int, estilo: str | None = None, nv: int = 0, op: int = 0,
              sorte: bool = False, exc: list[str] | None = None) -> dict:
    if tipo == "arma" and estilo not in ESTILOS:
        estilo = random.choice(ESTILOS)
    it = {"uid": uuid.uuid4().hex[:12], "tipo": tipo, "tier": tier, "nv": nv, "op": op,
          "sorte": sorte, "exc": exc or []}
    if tipo == "arma":
        it["estilo"] = estilo
    it["nome"] = nome_item(it)
    return it


def bonus_item(it: dict) -> dict:
    """Quanto um item soma às estatísticas."""
    b: dict[str, float] = {}
    t, op, tipo = it["tier"], it.get("op", 0), it["tipo"]
    nv = it.get("nv", 0) + max(0, it.get("nv", 0) - 9)  # de +10 a +15 cada nível vale em dobro (como no MU)
    mult = 1.25 if it.get("exc") else 1.0  # mutante tem base maior (como o Excellent)
    if tipo == "arma":
        b["dano"] = BASE["arma"][t - 1] * mult + nv * (2 + t) + op * 4 * t
    elif tipo == "armadura":
        b["defesa"] = BASE["armadura"][t - 1] * mult + nv * 1.5 * t + op * 2 * t
    elif tipo == "escudo":
        b["defesa"] = BASE["escudo"][t - 1] * mult + nv * t + op * 2 * t
        b["dd"] = 2 + t
    elif tipo == "pendente":
        b["dano_pct"] = BASE["pendente"][t - 1] * mult + nv + op
    elif tipo == "anel":
        b["hp"] = BASE["anel"][t - 1] * mult + nv * 8 * t + op * 10 * t
    elif tipo == "mascote":
        b.update(MASCOTES[t]["bonus"])
    elif tipo == "asas":
        d, a, v = ASAS[t - 1]
        b["dano_pct"] = d + nv
        b["absorcao"] = a + nv * 0.5
        b["velocidade"] = v
        b["defesa"] = op * 4 * t
    if it.get("sorte"):
        b["crit_chance"] = b.get("crit_chance", 0) + 5
    for code in it.get("exc", []):
        tabela = EXC_OFENSIVAS if code in EXC_OFENSIVAS else EXC_DEFENSIVAS
        if code in tabela:
            _, campo, valor = tabela[code]
            b[campo] = b.get(campo, 0) + valor
    return b


def bonus_total(equipado: dict) -> dict:
    tot: dict[str, float] = {}
    for it in (equipado or {}).values():
        if it:
            for k, v in bonus_item(it).items():
                tot[k] = tot.get(k, 0) + v
    return tot


MASCOTES = {
    1: {"bonus": {"hp": 50, "absorcao": 20}, "preco": 3000, "descricao": "Vida +50 e absorve 20% do dano (como o Anjo Guardião do MU)."},
    2: {"bonus": {"dano_pct": 20}, "preco": 5000, "descricao": "Dano +20% (como o Imp do MU)."},
    3: {"bonus": {"velocidade": 40, "defesa": 15}, "preco": 2500, "descricao": "Velocidade +40 e defesa +15 (como a Uniria do MU)."},
}


def requisito(it: dict) -> int:
    if it["tipo"] == "mascote":
        return 0
    return REQ_PODER_ASAS[it["tier"]] if it["tipo"] == "asas" else REQ_PODER[it["tier"]]


def pode_equipar(it: dict, slot: str, classe: str, poder: int) -> str | None:
    """Retorna None se pode, ou o motivo."""
    if TIPO_DO_SLOT.get(slot) != it["tipo"]:
        return "Esse item não vai nesse espaço."
    if poder < requisito(it):
        return f"Requer poder {requisito(it)} (cada reset vale 50 níveis)."
    if it["tipo"] == "arma":
        estilo_classe = R.CLASSES[classe]["ataque"]
        permitidos = {estilo_classe}
        if classe == "myxococcus":
            permitidos = {"corpo", "magia"}
        if it.get("estilo") not in permitidos:
            return f"Sua classe não usa armas de {it.get('estilo')}."
    return None


def slot_para(it: dict, equipado: dict) -> str:
    if it["tipo"] == "anel":
        return "anel1" if not equipado.get("anel1") else "anel2"
    return it["tipo"]


def valor_venda(it: dict) -> int:
    if it["tipo"] == "mascote":
        return MASCOTES[it["tier"]]["preco"] // 4
    v = 30 * it["tier"] ** 2 * (1 + it.get("nv", 0) * 0.35 + it.get("op", 0) * 0.25)
    if it.get("exc"):
        v *= 2.5
    if it["tipo"] == "asas":
        v *= 10
    return int(v)


def descricao(it: dict) -> list[str]:
    linhas = []
    for k, v in bonus_item(it).items():
        rot = {"dano": "Dano", "defesa": "Defesa", "hp": "Vida", "dano_pct": "Dano %", "dd": "Redução de dano %",
               "absorcao": "Absorção %", "velocidade": "Velocidade", "crit_chance": "Chance de crítico %",
               "exc_chance": "Chance de excelente %", "vel_atk": "Velocidade de ataque %", "hp_abate": "Vida ao matar",
               "reflexo": "Reflexo %", "nutr_pct": "Nutrientes %", "hp_pct": "Vida %"}.get(k, k)
        linhas.append(f"{rot} +{round(v, 1)}")
    return linhas


def publico(it: dict) -> dict:
    """Item pronto para a tela (com descrição e requisito)."""
    nome = it["nome"] + (f" +{it['nv']}" if it.get("nv") else "")
    extra = []
    if it.get("op"):
        extra.append(f"Opção +{it['op'] * 4}")
    if it.get("sorte"):
        extra.append("Sorte (crítico +5%, Enzima Mutagênica +25%)")
    for code in it.get("exc", []):
        tabela = EXC_OFENSIVAS if code in EXC_OFENSIVAS else EXC_DEFENSIVAS
        extra.append(tabela[code][0])
    prefixo = "Full " if it.get("full") else ("Mutante " if it.get("exc") else "")
    return {**it, "titulo": prefixo + nome, "linhas": descricao(it), "extras": extra,
            "req": requisito(it), "venda": valor_venda(it)}


# ───────── enzimas (joias) ─────────
def aplicar_enzima(it: dict, enz: str, rng: random.Random | None = None) -> tuple[bool, str]:
    """Muda o item no lugar. Retorna (sucesso, mensagem). Lança ValueError se não pode usar."""
    rng = rng or random
    if it["tipo"] == "mascote":
        raise ValueError("Mascotes não recebem enzimas.")
    nv = it.get("nv", 0)
    if enz == "enz_lig":
        if nv >= 6:
            raise ValueError("A Enzima de Ligação só sobe até +6.")
        it["nv"] = nv + 1
        return True, f"Sucesso! Item agora +{it['nv']}."
    if enz == "enz_mut":
        if nv >= 9:
            raise ValueError("A Enzima Mutagênica só sobe até +9. Para +10 e +11 use a Máquina do Caos.")
        chance = 0.75 if it.get("sorte") else 0.5
        if rng.random() < chance:
            it["nv"] = nv + 1
            return True, f"Sucesso! Item agora +{it['nv']}."
        it["nv"] = 0 if nv >= 7 else max(0, nv - 1)
        return False, f"Falhou… o item ficou +{it['nv']}."
    if enz == "enz_vit":
        op = it.get("op", 0)
        if op >= 4:
            raise ValueError("A opção já está no máximo (+16).")
        if rng.random() < 0.5:
            it["op"] = op + 1
            return True, f"Sucesso! Opção +{it['op'] * 4}."
        it["op"] = max(0, op - 1)
        return False, f"Falhou… opção ficou +{it['op'] * 4}."
    raise ValueError("Essa enzima não se usa direto no item (use na Máquina do Caos).")


# ───────── Ferreiro: melhorar o item de +0 até +15 (pago com nutrientes) ─────────
CHANCE_MELHORAR = {7: 85, 8: 75, 9: 65, 10: 55, 11: 50, 12: 45, 13: 40, 14: 35, 15: 30}  # até +6 é 100%


def custo_melhorar(it: dict) -> int:
    """Nutrientes para levar o item ao próximo nível. Itens melhores custam mais."""
    nv = it.get("nv", 0)
    return int(round(150 * it["tier"] ** 1.3 * (nv + 1) ** 1.6, -1))


def chance_melhorar(it: dict) -> int:
    alvo = it.get("nv", 0) + 1
    return min(100, CHANCE_MELHORAR.get(alvo, 100) + (10 if it.get("sorte") and alvo > 6 else 0))


def info_melhorar(it: dict) -> dict | None:
    """O que a tela do Ferreiro mostra. None = esse item não melhora."""
    if it["tipo"] == "mascote" or it.get("nv", 0) >= NV_MAX:
        return None
    alvo = it.get("nv", 0) + 1
    return {"de": it.get("nv", 0), "para": alvo, "custo": custo_melhorar(it), "chance": chance_melhorar(it),
            "perde": alvo > 6}


def melhorar(it: dict, proteger: bool = False, rng: random.Random | None = None) -> tuple[bool, str]:
    """Muda o item no lugar. Até +6 sempre funciona. Do +7 em diante pode falhar: perde 1 nível,
    a não ser que use 1 Enzima de Ligação como proteção. Lança ValueError se não pode."""
    rng = rng or random
    if it["tipo"] == "mascote":
        raise ValueError("Mascotes não melhoram no Ferreiro.")
    nv = it.get("nv", 0)
    if nv >= NV_MAX:
        raise ValueError(f"O item já está no máximo (+{NV_MAX}).")
    chance = chance_melhorar(it)
    if rng.random() * 100 < chance:
        it["nv"] = nv + 1
        return True, f"Sucesso! Item agora +{it['nv']}."
    if proteger:
        return False, f"Falhou… mas a Enzima de Ligação protegeu: continua +{nv}."
    it["nv"] = max(0, nv - 1)
    return False, f"Falhou… o item caiu para +{it['nv']}."


# ───────── drops ─────────
def gerar_drops(tipo_monstro: int, rng: random.Random | None = None) -> list[dict]:
    """O que cai quando o bicho morre: lista de {'item': {...}} ou {'cons': codigo, 'qtd': n}."""
    rng = rng or random
    m = R.MONSTROS[tipo_monstro]
    tier = R.tier_do_monstro(tipo_monstro)
    zona = min(m["zona"], 8)  # as chances crescem com a zona, até um limite
    chefe = m.get("chefe")
    saida: list[dict] = []
    rolagens = 6 if chefe else 1
    forte = chefe or zona >= 4  # bichos difíceis e chefe dão coisa melhor (mas nunca "Full" como a loja)
    for _ in range(rolagens):
        if rng.random() < (1.0 if chefe else 0.05 + 0.01 * min(zona, 7)):
            tipo = rng.choice(["arma", "arma", "armadura", "escudo", "pendente", "anel"])
            exc = []
            if rng.random() < (0.5 if chefe else 0.04 + 0.01 * zona):
                pool = list(EXC_OFENSIVAS if tipo in OFENSIVOS else EXC_DEFENSIVAS)
                exc = rng.sample(pool, 2 if rng.random() < (0.5 if chefe else 0.25) else 1)  # no máximo 2 opções
            nv = rng.choice([3, 4, 5, 6]) if chefe else rng.choice([0, 0, 1, 2, 3, 4] if forte else [0, 0, 0, 1, 2, 3])
            op = rng.choice([1, 2]) if chefe else (1 if rng.random() < (0.3 if forte else 0.15) else 0)
            saida.append({"item": novo_item(tipo, tier, nv=nv, op=op, sorte=rng.random() < (0.3 if chefe else 0.08), exc=exc)})
        tabela = [("pocao_p", 0.10 if zona <= 2 else 0.04), ("pocao_m", 0.02 + 0.015 * zona), ("pocao_g", 0.01 * max(0, zona - 2)),
                  ("arr_veneno", 0.02), ("arr_gelo", 0.015), ("arr_protecao", 0.01),
                  ("enz_lig", 0.008 * zona), ("enz_mut", 0.004 * zona), ("enz_vit", 0.003 * zona), ("enz_caos", 0.005 * zona)]
        for code, chance in tabela:
            if rng.random() < (min(1.0, chance * 25) if chefe else chance):
                saida.append({"cons": code, "qtd": 1})
    return saida


# ───────── NPCs ─────────
NPCS = {
    "mercador": {"nome": "Mercador Ribossomo", "icone": "🧪", "dx": -150, "dy": -70,
                 "fala": "Poções fresquinhas! Também compro o que você não quer."},
    "ferreiro": {"nome": "Ferreira Membrana", "icone": "⚒️", "dx": 150, "dy": -70,
                 "fala": "Melhoro seus itens até +15. Também vendo equipamentos para quem está começando."},
    "caos": {"nome": "Máquina do Caos", "icone": "🌀", "dx": 0, "dy": 135,
             "fala": "Combine itens e enzimas. Cuidado: pode falhar!"},
    "cientista": {"nome": "Cientista Pasteur", "icone": "📜", "dx": -150, "dy": 80,
                  "fala": "Tenho missões diárias para você."},
}
DIST_NPC = 110


def loja_npc(npc: str) -> list[dict]:
    if npc == "mercador":
        lista = [{"codigo": k, "nome": v["nome"], "preco": v["preco"], "tipo": "cons",
                  "descricao": CONSUMIVEIS[k]["descricao"]} for k, v in {**R.POCOES, **R.ARREMESSAVEIS}.items()]
        for t, m in MASCOTES.items():
            it = novo_item("mascote", t)
            lista.append({"codigo": f"mascote:{t}", "nome": it["nome"], "preco": m["preco"], "tipo": "item",
                          "descricao": m["descricao"], "item": publico(it)})
        return lista
    if npc == "ferreiro":
        lista = []
        for tier in (1, 2, 3, 4, 5):  # o Ferreiro só faz itens comuns até o nível 5
            for tipo, estilo in [("arma", "corpo"), ("arma", "magia"), ("arma", "distancia"), ("armadura", None),
                                 ("escudo", None), ("pendente", None), ("anel", None)]:
                it = novo_item(tipo, tier, estilo)
                lista.append({"codigo": f"{tipo}:{estilo or '-'}:{tier}", "nome": it["nome"], "tipo": "item",
                              "preco": valor_venda(it) * 4, "item": publico(it)})
        return lista
    return []


# ───────── Máquina do Caos ─────────
RECEITAS_CAOS = {
    "flagelo1": {"nome": "Flagelo Primitivo (asas nível 1)",
                 "pede": "1 Enzima do Caos + 1 item +4 (ou mais) com opção + 10.000 nutrientes",
                 "nutrientes": 10000},
    "flagelo2": {"nome": "Flagelo Polar (asas nível 2)",
                 "pede": "Flagelo Primitivo +4 + 1 item Mutante +7 com opção + 1 Enzima do Caos + 50.000 nutrientes. Chance 40%",
                 "nutrientes": 50000},
    "flagelo3": {"nome": "Flagelo Peritríquio (asas nível 3)",
                 "pede": "Flagelo Polar +9 + 1 item Mutante tier 4+ +9 com opção + 2 Caos + 3 Ligação + 3 Mutagênica + 150.000 nutrientes. Chance 35%",
                 "nutrientes": 150000},
    "mais10": {"nome": "Item +10 / +11",
               "pede": "1 item +9 (ou +10) + 1 Caos + 1 Ligação + 1 Mutagênica + 25.000 nutrientes. Chance 60% (Mutante 50%); se falhar volta para +0",
               "nutrientes": 25000},
}


def chance_flagelo1(it: dict) -> int:
    return int(min(80, 20 + 8 * it.get("nv", 0) + 8 * it.get("op", 0) + (15 if it.get("exc") else 0) + 4 * it["tier"]))


def combinar(receita: str, itens: list[dict], cons: dict, nutrientes: int, rng: random.Random | None = None) -> dict:
    """Valida e executa uma combinação. Não grava nada: devolve o que muda.
    Retorno: {"ok": bool, "msg": str, "remover": [uids], "adicionar": [item], "alterar": {uid: item},
              "gastar_cons": {codigo: n}, "gastar_nutrientes": n, "chance": %}"""
    rng = rng or random
    r = RECEITAS_CAOS.get(receita)
    if not r:
        raise ValueError("Receita desconhecida.")
    if nutrientes < r["nutrientes"]:
        raise ValueError(f"Faltam nutrientes ({r['nutrientes']} necessários).")

    def precisa(cod, n):
        if cons.get(cod, 0) < n:
            raise ValueError(f"Falta {n}x {CONSUMIVEIS[cod]['nome']}.")

    out = {"remover": [], "adicionar": [], "alterar": {}, "gastar_nutrientes": r["nutrientes"], "gastar_cons": {}}
    if receita == "flagelo1":
        precisa("enz_caos", 1)
        alvo = next((i for i in itens if i["tipo"] != "asas" and i.get("nv", 0) >= 4 and i.get("op", 0) >= 1), None)
        if not alvo:
            raise ValueError("Coloque um item +4 (ou mais) com opção (use Proteína Vital).")
        chance = chance_flagelo1(alvo)
        out["gastar_cons"] = {"enz_caos": 1}
        if rng.random() * 100 < chance:
            out["remover"] = [alvo["uid"]]
            out["adicionar"] = [novo_item("asas", 1)]
            return {**out, "ok": True, "chance": chance, "msg": "Sucesso! Você criou um Flagelo Primitivo."}
        alvo = {**alvo, "nv": max(0, alvo["nv"] - 2)}
        out["alterar"] = {alvo["uid"]: alvo}
        return {**out, "ok": False, "chance": chance, "msg": "Falhou… a enzima se perdeu e o item caiu 2 níveis."}
    if receita in ("flagelo2", "flagelo3"):
        nivel_asa, req_nv, req_mut_nv, req_tier, chance = (1, 4, 7, 1, 40) if receita == "flagelo2" else (2, 9, 9, 4, 35)
        asa = next((i for i in itens if i["tipo"] == "asas" and i["tier"] == nivel_asa and i.get("nv", 0) >= req_nv), None)
        mut = next((i for i in itens if i["tipo"] != "asas" and i.get("exc") and i.get("nv", 0) >= req_mut_nv
                    and i.get("op", 0) >= 1 and i["tier"] >= req_tier), None)
        if not asa:
            raise ValueError(f"Coloque um {NOMES[('asas', None)][nivel_asa - 1]} +{req_nv} (ou mais).")
        if not mut:
            raise ValueError(f"Coloque um item Mutante tier {req_tier}+ +{req_mut_nv} com opção.")
        gasto = {"enz_caos": 1} if receita == "flagelo2" else {"enz_caos": 2, "enz_lig": 3, "enz_mut": 3}
        for k, n in gasto.items():
            precisa(k, n)
        out["gastar_cons"] = gasto
        out["remover"] = [mut["uid"]]
        if rng.random() * 100 < chance:
            out["remover"].append(asa["uid"])
            out["adicionar"] = [novo_item("asas", nivel_asa + 1)]
            return {**out, "ok": True, "chance": chance, "msg": f"Sucesso! Você criou um {NOMES[('asas', None)][nivel_asa]}."}
        return {**out, "ok": False, "chance": chance, "msg": "Falhou… o item Mutante e as enzimas se perderam (o flagelo ficou)."}
    if receita == "mais10":
        alvo = next((i for i in itens if i.get("nv", 0) in (9, 10)), None)
        if not alvo:
            raise ValueError("Coloque um item +9 ou +10.")
        for k in ("enz_caos", "enz_lig", "enz_mut"):
            precisa(k, 1)
        out["gastar_cons"] = {"enz_caos": 1, "enz_lig": 1, "enz_mut": 1}
        chance = (50 if alvo.get("exc") else 60) - (5 if alvo["nv"] == 10 else 0)
        novo = {**alvo}
        if rng.random() * 100 < chance:
            novo["nv"] = alvo["nv"] + 1
            out["alterar"] = {alvo["uid"]: novo}
            return {**out, "ok": True, "chance": chance, "msg": f"Sucesso! Item agora +{novo['nv']}."}
        novo["nv"] = 0
        out["alterar"] = {alvo["uid"]: novo}
        return {**out, "ok": False, "chance": chance, "msg": "Falhou… o item voltou para +0."}
    raise ValueError("Receita desconhecida.")


# ───────── loja de créditos (dinheiro de verdade, liberado pelo dono) ─────────
# Itens "Full": todas as 4 opções Mutantes + Sorte + opção +16 e já vêm +9.
# Regra: um Full SEMPRE é melhor que qualquer drop do mesmo nível (drops vêm no máximo +7
# e com no máximo 2 opções). Preço fixo, sem sorteio.
FULL_NV = 9
PRECO_FULL = {1: 60, 2: 100, 3: 160, 4: 250, 5: 400, 6: 600, 7: 850, 8: 1200}
PRECO_FLAGELO = {1: 300, 2: 600, 3: 1000}


def item_full(tipo: str, tier: int, estilo: str | None = None) -> dict:
    pool = list(EXC_OFENSIVAS if tipo in OFENSIVOS else EXC_DEFENSIVAS)
    it = novo_item(tipo, tier, estilo, nv=FULL_NV, op=4, sorte=True, exc=pool)
    it["full"] = True
    return it


def catalogo_creditos() -> list[dict]:
    lista = []
    for tier in range(1, TIER_MAX + 1):
        for tipo, estilo in [("arma", "corpo"), ("arma", "magia"), ("arma", "distancia"), ("armadura", None),
                             ("escudo", None), ("pendente", None), ("anel", None)]:
            it = item_full(tipo, tier, estilo)
            lista.append({"codigo": f"full:{tipo}:{estilo or '-'}:{tier}", "categoria": "full", "tier": tier,
                          "nome": f"{it['nome']} Full", "preco": PRECO_FULL[tier], "item": publico(it)})
    for tier, preco in PRECO_FLAGELO.items():
        it = novo_item("asas", tier, op=2)
        lista.append({"codigo": f"flagelo:{tier}", "categoria": "raro", "tier": tier, "nome": it["nome"],
                      "preco": preco, "item": publico(it)})
    return lista


def criar_do_catalogo(codigo: str) -> tuple[dict, int]:
    """Cria o item comprado com créditos. Retorna (item, preço)."""
    partes = codigo.split(":")
    if partes[0] == "full" and len(partes) == 4:
        tipo, estilo, tier = partes[1], partes[2], int(partes[3])
        if tipo not in ("arma", "armadura", "escudo", "pendente", "anel") or tier not in PRECO_FULL:
            raise ValueError("Item inválido.")
        if tipo == "arma" and estilo not in ESTILOS:
            raise ValueError("Item inválido.")
        return item_full(tipo, tier, estilo if tipo == "arma" else None), PRECO_FULL[tier]
    if partes[0] == "flagelo" and len(partes) == 2 and int(partes[1]) in PRECO_FLAGELO:
        t = int(partes[1])
        return novo_item("asas", t, op=2), PRECO_FLAGELO[t]
    raise ValueError("Item inválido.")


# ───────── Invasão Dourada (Golden Invasion do MU) ─────────
def gerar_drops_dourado(zona: int, rng: random.Random | None = None) -> list[dict]:
    """Bactéria dourada: sempre dá itens bons e enzimas — mas nunca "Full" (no máximo 2 opções)."""
    rng = rng or random
    saida = []
    for _ in range(2):
        tipo = rng.choice(["arma", "armadura", "escudo", "pendente", "anel"])
        pool = list(EXC_OFENSIVAS if tipo in OFENSIVOS else EXC_DEFENSIVAS)
        exc = rng.sample(pool, rng.choice([1, 2])) if rng.random() < 0.6 else []
        saida.append({"item": novo_item(tipo, zona, nv=rng.randint(3, 7), op=rng.choice([1, 2]), sorte=rng.random() < 0.3, exc=exc)})
    saida.append({"cons": rng.choice(["enz_lig", "enz_mut", "enz_vit", "enz_caos"]), "qtd": 1})
    saida.append({"cons": "enz_lig", "qtd": 1})
    return saida


# ───────── comparação com o equipado (seta ▲ / ▼) ─────────
def _forca(st: dict) -> tuple[float, float]:
    """Resume as estatísticas em duas notas: ataque (dano por segundo esperado) e resistência."""
    ataque = st["dano"] * (1 + st["crit"] * 0.0015 + st["exc"] * 0.003) * st["ataques_por_s"]
    reducao = min(0.85, (st["dd"] + st["absorcao"] * (1 - st["dd"] / 100)) / 100)
    resist = (st["hp_max"] + st["defesa"] * 6) / (1 - reducao) * (1 + st["reflexo"] / 200)
    return ataque, resist


ROTULO_STAT = {"dano": "Dano", "defesa": "Defesa", "hp_max": "Vida", "crit": "Crítico %", "exc": "Excelente %",
               "dd": "Redução %", "reflexo": "Reflexo %", "absorcao": "Absorção %", "velocidade": "Velocidade",
               "ataques_por_s": "Ataques/s", "nutr_pct": "Nutrientes %"}


def comparar(it: dict, p: dict) -> dict:
    """Simula equipar o item e diz se fica melhor ou pior do que hoje (com as diferenças reais)."""
    eq = dict(p.get("equipado") or {})
    classe = p.get("classe", R.CLASSE_INICIAL)
    pod = R.poder(p.get("resets", 0), p.get("nivel", 1))
    if it["tipo"] == "anel":  # compara com o pior dos dois pili (ou com o espaço vazio)
        if not eq.get("anel1") or not eq.get("anel2"):
            slot = "anel1" if not eq.get("anel1") else "anel2"
        else:
            slot = min(("anel1", "anel2"), key=lambda s_: bonus_item(eq[s_]).get("hp", 0) + sum(bonus_item(eq[s_]).values()) * 0.01)
    else:
        slot = it["tipo"]
    motivo = pode_equipar(it, slot, classe, pod)
    attrs = (p.get("forca", 0), p.get("agilidade", 0), p.get("energia", 0), p.get("vida", 0))
    kw = {"nivel": p.get("nivel", 1), "classe": classe, "resets": p.get("resets", 0)}
    antes = R.estatisticas(*attrs, bonus=bonus_total(eq), **kw)
    novo_eq = {**eq, slot: it}
    depois = R.estatisticas(*attrs, bonus=bonus_total(novo_eq), **kw)
    deltas = {}
    for k in ROTULO_STAT:
        d = round(depois[k] - antes[k], 2)
        if abs(d) >= 0.05:
            deltas[ROTULO_STAT[k]] = d
    a0, r0 = _forca(antes)
    a1, r1 = _forca(depois)
    nota = (a1 - a0) / max(a0, 1) + (r1 - r0) / max(r0, 1)
    if motivo:
        veredito = "nao_pode"
    elif not eq.get(slot):
        veredito = "melhor"
    elif nota > 0.005:
        veredito = "melhor"
    elif nota < -0.005:
        veredito = "pior"
    else:
        veredito = "igual"
    return {"veredito": veredito, "slot": slot, "deltas": deltas, "motivo": motivo,
            "vazio": not eq.get(slot), "nota": round(nota * 100, 1)}
