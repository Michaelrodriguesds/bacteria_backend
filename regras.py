"""
Regras do jogo em um só lugar (fáceis de ajustar).
Inspirado no MU Online: você sobe de nível matando bichos (cada nível dá pontos),
ao chegar no nível máximo e ter nutrientes você faz RESET: volta ao nível 1,
os atributos zeram e você recebe pontos ACUMULADOS de todos os resets já feitos.
"""
from __future__ import annotations

IDADE_MINIMA_CADASTRO = 14
IDADE_MINIMA_COMPRAS = 18  # comprar créditos/itens da loja exige 18+

ATRIBUTOS = ("forca", "agilidade", "energia", "vida")
PONTOS_INICIAIS = 100

# ───────── classes (cada uma equivale a uma classe do MU) ─────────
# ataque: "corpo" (cone curto), "distancia" (tiro no alvo mais perto) ou "magia" (tiro mágico azul)
# escala: quanto cada atributo vale de dano
CLASSES: dict[str, dict] = {
    "staphylococcus": {
        "nome": "Staphylococcus", "papel": "Guerreiro", "mu": "Dark Knight", "req_resets": 0,
        "forma": "Cacho de cocos (como uva)",
        "base": {"forca": 28, "agilidade": 20, "energia": 10, "vida": 25},
        "escala": {"forca": 0.25}, "ataque": "corpo", "alcance": 70, "def_div": 3, "hp_vida": 3,
        "skill": {"nome": "Giro Estafilocócico", "tipo": "area", "raio": 130, "mult": 1.9, "cd": 9},
        "descricao": "Luta de perto, aguenta muito dano. Força = dano.",
    },
    "clostridium": {
        "nome": "Clostridium", "papel": "Mago", "mu": "Dark Wizard", "req_resets": 0,
        "forma": "Bastão com esporo na ponta (baqueta)",
        "base": {"forca": 18, "agilidade": 18, "energia": 30, "vida": 15},
        "escala": {"energia": 0.32}, "ataque": "magia", "alcance": 220, "def_div": 4, "hp_vida": 2,
        "skill": {"nome": "Toxina Botulínica", "tipo": "veneno", "raio": 150, "mult": 0.8, "dps": 0.45, "dur": 5, "cd": 8},
        "descricao": "Ataca de longe com magia (azul) e envenena grupos (verde). Energia = dano.",
    },
    "lactobacillus": {
        "nome": "Lactobacillus", "papel": "Arqueiro / Suporte", "mu": "Fairy Elf", "req_resets": 0,
        "forma": "Bastões longos em corrente",
        "base": {"forca": 22, "agilidade": 25, "energia": 15, "vida": 20},
        "escala": {"agilidade": 0.22, "forca": 0.06}, "ataque": "distancia", "alcance": 240, "def_div": 4, "hp_vida": 2,
        "skill": {"nome": "Ácido Lático", "tipo": "cura", "raio": 220, "cd": 10},
        "descricao": "Atira de longe e cura você e os aliados por perto. Agilidade = dano.",
    },
    "pseudomonas": {
        "nome": "Pseudomonas", "papel": "Caçador", "mu": "Magic Gladiator", "req_resets": 5,
        "forma": "Bastão com um flagelo longo",
        "base": {"forca": 24, "agilidade": 26, "energia": 15, "vida": 18},
        "escala": {"agilidade": 0.17, "forca": 0.15}, "ataque": "distancia", "alcance": 220, "def_div": 4, "hp_vida": 2.5,
        "skill": {"nome": "Biofilme", "tipo": "escudo", "dur": 6, "dd": 30, "reflexo": 25, "cd": 14},
        "descricao": "Atirador resistente: o Biofilme reduz e reflete o dano. Libera com 5 resets.",
    },
    "myxococcus": {
        "nome": "Myxococcus", "papel": "Gladiador", "mu": "Dark Lord", "req_resets": 10,
        "forma": "Bastão fino com corpo de frutificação",
        "base": {"forca": 26, "agilidade": 24, "energia": 26, "vida": 22},
        "escala": {"forca": 0.17, "energia": 0.18}, "ataque": "corpo", "alcance": 80, "def_div": 3.5, "hp_vida": 2.5,
        "skill": {"nome": "Enxame", "tipo": "enxame", "raio": 190, "mult": 2.6, "cd": 8},
        "descricao": "Corpo a corpo com magia em área enorme (Enxame). Libera com 10 resets.",
    },
    "bacillus": {
        "nome": "Bacillus", "papel": "Lorde", "mu": "Rage Fighter", "req_resets": 15,
        "forma": "Corrente de bastões quadrados (vagão)",
        "base": {"forca": 32, "agilidade": 24, "energia": 15, "vida": 26},
        "escala": {"forca": 0.3}, "ataque": "corpo", "alcance": 75, "def_div": 3, "hp_vida": 3,
        "skill": {"nome": "Esporulação", "tipo": "explosao", "raio": 170, "mult": 3.0, "invuln": 1.5, "cd": 12},
        "descricao": "Vira esporo (fica invulnerável) e explode em área. Libera com 15 resets.",
    },
}
CLASSES_INICIAIS = ("staphylococcus", "clostridium", "lactobacillus")
CLASSE_INICIAL = "staphylococcus"
ATRIBUTO_BASE = CLASSES[CLASSE_INICIAL]["base"]  # compatibilidade

# ───────── nível dentro do reset (como no MU) ─────────
NIVEL_MAX = 50
PONTOS_POR_NIVEL = 5


def abate_necessario(resets: int) -> int:
    return 200 + 20 * resets


def nivel_de(pontos_abate: int, resets: int) -> int:
    necessario = abate_necessario(resets)
    if pontos_abate >= necessario:
        return NIVEL_MAX
    return 1 + int((NIVEL_MAX - 1) * max(0, pontos_abate) / necessario)


def poder(resets: int, nivel: int) -> int:
    """Número usado nos requisitos de itens: cada reset vale 50 níveis."""
    return resets * 50 + nivel


def _faixa(proximo_reset: int, valores: tuple[int, int, int, int]) -> int:
    if proximo_reset <= 5:
        return valores[0]
    if proximo_reset <= 10:
        return valores[1]
    if proximo_reset <= 20:
        return valores[2]
    return valores[3]


def custo_reset(resets: int) -> int:
    return _faixa(resets + 1, (500, 1500, 4000, 10000))


def pontos_por_reset(resets: int) -> int:
    return _faixa(resets + 1, (120, 140, 170, 200))


def pontos_apos_reset(resets_totais: int) -> int:
    return PONTOS_INICIAIS + sum(pontos_por_reset(i) for i in range(resets_totais))


# ───────── atributos + itens -> estatísticas ─────────
BONUS_VAZIO = {"dano": 0, "defesa": 0, "hp": 0, "dano_pct": 0, "hp_pct": 0, "dd": 0, "reflexo": 0,
               "exc_chance": 0, "crit_chance": 0, "vel_atk": 0, "hp_abate": 0, "nutr_pct": 0,
               "absorcao": 0, "velocidade": 0}


def estatisticas(forca: int, agilidade: int, energia: int, vida: int, nivel: int = 1,
                 classe: str = CLASSE_INICIAL, bonus: dict | None = None, resets: int = 0) -> dict:
    c = CLASSES.get(classe, CLASSES[CLASSE_INICIAL])
    b = {**BONUS_VAZIO, **(bonus or {})}
    tot = {"forca": c["base"]["forca"] + forca, "agilidade": c["base"]["agilidade"] + agilidade,
           "energia": c["base"]["energia"] + energia, "vida": c["base"]["vida"] + vida}
    dano = (4 + sum(tot[k] * w for k, w in c["escala"].items()) + b["dano"]) * (1 + b["dano_pct"] / 100)
    sk = c["skill"]
    # Agilidade acelera o ataque (como no MU): cada ponto acima da base deixa o golpe um pouco mais rápido
    cd_atk = max(0.22, 0.45 / (1 + max(0, tot["agilidade"] - 20) * 0.002) * (1 - b["vel_atk"] / 100))
    return {
        "hp_max": round((60 + tot["vida"] * c["hp_vida"] + nivel * 2 + b["hp"]) * (1 + b["hp_pct"] / 100)),
        "dano": round(dano, 1),
        "defesa": round(tot["agilidade"] / c["def_div"] + b["defesa"], 1),
        "velocidade": round(min(340.0, min(300.0, 160 + tot["agilidade"] * 0.4) + b["velocidade"]), 1),
        "cd_ataque": round(cd_atk, 3),
        "ataques_por_s": round(1 / cd_atk, 2),
        # fôlego cresce com Vida, Agilidade e resets: quanto mais evoluído, mais tempo aguenta atacando
        "folego_max": round(85 + tot["vida"] * 0.4 + tot["agilidade"] * 0.2 + min(resets, 40) * 3),
        "skill_cd": round(max(sk["cd"] * 0.35, sk["cd"] - tot["energia"] * 0.015), 2),
        "skill_mult": round(sk.get("mult", 1) + tot["energia"] * 0.004, 2),
        "regen": round(1 + tot["vida"] * 0.03, 2),
        "crit": min(60, b["crit_chance"]),
        "exc": min(60, b["exc_chance"]),
        "dd": min(50, b["dd"]),
        "reflexo": min(60, b["reflexo"]),
        "absorcao": min(45, b["absorcao"]),
        "hp_abate": b["hp_abate"],
        "nutr_pct": b["nutr_pct"],
        "energia_total": tot["energia"],
    }


def dano_final(dano: float, defesa: float) -> float:
    """Como no MU, a defesa é subtraída do dano; sempre passa pelo menos 20% do golpe."""
    return max(dano * 0.2, dano - defesa)


# ───────── tipos de dano (cor do número na tela, igual ao MU) ─────────
# normal = branco · crítico = azul claro · excelente = verde-água · magia = azul
# veneno = verde · reflexo = roxo · cura/poção = rosa · dano recebido = vermelho
TIPOS_DANO = ("normal", "crit", "exc", "magia", "veneno", "reflexo")

# ───────── mundo ─────────
MUNDO_L = 3600
MUNDO_A = 2400
ZONA_SEGURA = {"x": MUNDO_L / 2, "y": MUNDO_A / 2, "r": 240}
ZONAS = [(560, 1), (900, 2), (1250, 3), (1650, 4), (2300, 5)]

# 10 tipos de bactéria (2 por zona) + o chefe. Formatos reais:
# cocos em par / corrente / tétrade, bacilo com flagelos, espirilo, corinebactéria (clava em V),
# estafilococo (cacho), estreptobacilo (bastões em fila), vibrião (vírgula), espiroqueta (mola fina)
MONSTROS: dict[int, dict] = {
    1: {"nome": "Diplococo", "zona": 1, "hp": 40, "dano": 8, "def": 2, "vel": 70, "pontos": 2, "nutrientes": 3, "r": 16, "respawn": 6, "regen": 0.1},
    2: {"nome": "Estreptococo", "zona": 1, "hp": 34, "dano": 9, "def": 1, "vel": 85, "pontos": 2, "nutrientes": 3, "r": 18, "respawn": 6, "regen": 0.1},
    3: {"nome": "Bacilo flagelado", "zona": 2, "hp": 160, "dano": 22, "def": 12, "vel": 85, "pontos": 3, "nutrientes": 8, "r": 22, "respawn": 7, "regen": 0.1},
    4: {"nome": "Sarcina", "zona": 2, "hp": 200, "dano": 18, "def": 16, "vel": 65, "pontos": 3, "nutrientes": 9, "r": 22, "respawn": 7, "regen": 0.1},
    5: {"nome": "Espirilo", "zona": 3, "hp": 600, "dano": 55, "def": 40, "vel": 95, "pontos": 5, "nutrientes": 20, "r": 30, "respawn": 8, "regen": 0.08},
    6: {"nome": "Corinebactéria", "zona": 3, "hp": 680, "dano": 50, "def": 45, "vel": 80, "pontos": 5, "nutrientes": 21, "r": 30, "respawn": 8, "regen": 0.08},
    7: {"nome": "Estafilococo selvagem", "zona": 4, "hp": 2000, "dano": 130, "def": 90, "vel": 80, "pontos": 8, "nutrientes": 50, "r": 40, "respawn": 10, "regen": 0.06},
    8: {"nome": "Estreptobacilo", "zona": 4, "hp": 1800, "dano": 140, "def": 85, "vel": 95, "pontos": 8, "nutrientes": 50, "r": 40, "respawn": 10, "regen": 0.06},
    9: {"nome": "Vibrião brutal", "zona": 5, "hp": 6000, "dano": 300, "def": 200, "vel": 110, "pontos": 12, "nutrientes": 120, "r": 50, "respawn": 12, "regen": 0.05},
    10: {"nome": "Espiroqueta", "zona": 5, "hp": 5200, "dano": 330, "def": 190, "vel": 125, "pontos": 12, "nutrientes": 120, "r": 50, "respawn": 12, "regen": 0.05},
    11: {"nome": "Superbactéria", "zona": 5, "hp": 60000, "dano": 500, "def": 250, "vel": 70, "pontos": 100, "nutrientes": 2000, "r": 80, "respawn": 300, "regen": 0.01, "chefe": True},
}
MONSTROS_QTD = {1: 15, 2: 15, 3: 13, 4: 13, 5: 11, 6: 11, 7: 9, 8: 9, 9: 7, 10: 7, 11: 1}
MONSTROS_TIER = MONSTROS  # compatibilidade
PONTOS_ABATE_PVP = 15
PVP_COOLDOWN_MESMA_VITIMA_S = 90

# ───────── poções (Mercador) ─────────
POCOES = {
    "pocao_p": {"nome": "Poção de Vida Pequena", "fixa": 40, "pct": 0.10, "preco": 20},
    "pocao_m": {"nome": "Poção de Vida Média", "fixa": 90, "pct": 0.20, "preco": 70},
    "pocao_g": {"nome": "Poção de Vida Grande", "fixa": 200, "pct": 0.35, "preco": 180},
}
CD_POCAO = 1.0

# ───────── VIP / loja de créditos (preço fixo, sem sorteio) ─────────
VIP_BONUS_ABATE = 0.2
VIP_BONUS_NUTR = 0.2
INV_MAX = 48
INV_MAX_VIP = 64

# ───────── fôlego (cansaço): atacar gasta, ficar sem atacar recarrega ─────────
FOLEGO_MAX = 100
FOLEGO_REGEN_PARADO = 30.0   # por segundo, depois de um tempinho sem atacar
FOLEGO_REGEN_ATIVO = 4.0     # por segundo enquanto continua atacando
FOLEGO_ESPERA_S = 0.8        # tempo sem atacar para começar a recarregar rápido
CUSTO_ATAQUE = {"corpo": 6, "distancia": 5, "magia": 5}
CUSTO_SKILL = 30
CUSTO_ARREMESSO = 10

# ───────── poções de arremesso (Mercador, pagas com nutrientes) ─────────
ARREMESSAVEIS = {
    "arr_veneno": {"nome": "Frasco de Veneno", "preco": 60, "alcance": 240, "dur": 6,
                   "descricao": "Joga no inimigo mais perto: veneno (verde) por 6 s."},
    "arr_gelo": {"nome": "Frasco Congelante", "preco": 80, "alcance": 240, "dur": 3,
                 "descricao": "Congela o inimigo mais perto por 3 s (bicho para; jogador fica 50% mais lento)."},
    "arr_protecao": {"nome": "Poção de Proteção", "preco": 100, "dur": 15, "dd": 30,
                     "descricao": "Em você: -30% de dano recebido por 15 s."},
}
CD_ARREMESSO = 2.0

# ───────── party (grupo) ─────────
PARTY_MAX = 5
PARTY_RAIO = 800          # precisa estar perto para dividir o abate
PARTY_BONUS = 0.15        # +15% por membro extra (como o bônus de party do MU)
PARTY_CONVITE_S = 30
