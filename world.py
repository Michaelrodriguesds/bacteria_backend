"""Mundo autoritativo: jogadores, monstros, combate, PvP, itens no chão. Lógica pura (sem I/O)."""
from __future__ import annotations

import math
import random
import time

import itens as I
import regras as R

TICK = 0.05  # 20 Hz
RAIO_JOGADOR = 16
CD_ATAQUE = 0.45  # padrão (itens com velocidade de ataque diminuem)
RESPAWN_JOGADOR_S = 3.0
INVULN_S = 2.0
VISAO = 750
RAIO_PEGAR = 46
DONO_S = 10.0      # só o dono pega o item nos primeiros segundos (como no MU)
SOME_S = 60.0      # item some do chão depois disso
RAIO_SKILL = 130   # compatibilidade


def _dist(ax, ay, bx, by):
    return math.hypot(ax - bx, ay - by)


def novo_pend() -> dict:
    return {"pontos": 0, "nutrientes": 0, "abates": 0, "pvp": 0, "itens": [], "cons": {}, "zonas": {}}


class Jogador:
    def __init__(self, pid: str, nome: str, doc: dict):
        self.id = pid
        self.nome = nome
        self.dx = self.dy = 0.0
        self.querAtacar = False
        self.querSkill = False
        self.querPocao = False
        self.querArr: str | None = None
        self.auto = False        # ataque automático (botão AUTO)
        self.autoS = False       # habilidade automática
        self.fol = float(R.FOLEGO_MAX)  # fôlego: atacar cansa, parar recupera
        self.esforco_t = -99.0
        self.aviso_cansado = 0.0
        self.cd_arr = 0.0
        self.lento_ate = 0.0
        self.grupo: int | None = None
        self.convite: tuple[str, float] | None = None  # (id de quem convidou, expira em)
        self.fala: tuple[str, float] | None = None  # balão do chat
        self.fx, self.fy = 1.0, 0.0
        self.cd_atk = self.cd_skill = self.cd_pocao = 0.0
        self.morto_ate = 0.0
        self.invuln_ate = 0.0
        self.pend = novo_pend()
        self.ultimo_pvp: dict[str, float] = {}
        self.eventos: list[dict] = []
        self.buffs: dict[str, tuple[float, dict]] = {}
        self.veneno: list[list] = []  # [dps, ate, proximo_tick, dono_id]
        self.aviso_bolsa = 0.0
        self.mapa = 0            # em qual mapa (camada) está
        self.combate_t = -99.0   # última vez que bateu ou apanhou (para o teleporte)
        self.atualizar(doc)
        self.hp = self.hp_max
        self.fol = float(self.st["folego_max"])
        self.x, self.y = spawn_seguro()

    def atualizar(self, doc: dict):
        self.classe = doc.get("classe", R.CLASSE_INICIAL)
        if self.classe not in R.CLASSES:
            self.classe = R.CLASSE_INICIAL
        self.c = R.CLASSES[self.classe]
        self.resets = doc.get("resets", 0)
        self.attrs = (doc.get("forca", 0), doc.get("agilidade", 0), doc.get("energia", 0), doc.get("vida", 0))
        self.base_abate = doc.get("pontos_abate", 0)
        self.nivel = R.nivel_de(self.base_abate + self.pend["pontos"], self.resets)
        self.equipado = doc.get("equipado") or {}
        self.bonus = I.bonus_total(self.equipado)
        cons = dict(doc.get("consumiveis") or {})
        for k, v in self.pend["cons"].items():
            cons[k] = cons.get(k, 0) + v
        self.cons = cons
        agora = time.time()
        self.vip = doc.get("vip_ate_ts", 0) > agora
        self.buff_abate_ate = doc.get("buff_abate_ate_ts", 0)
        self.inv_max = R.INV_MAX_VIP if self.vip else R.INV_MAX
        self.inv_count = len(doc.get("inventario") or []) + len(self.pend["itens"])
        self.guilda = doc.get("guilda")
        self.visual = doc.get("visual")
        asas = self.equipado.get("asas")
        self.asas = asas["tier"] if asas else 0
        pet = self.equipado.get("mascote")
        self.pet = pet["tier"] if pet else 0
        self.diario_dia = (doc.get("diario") or {}).get("dia")
        self.mult_abate_base = doc.get("mult_abate", 1.0)
        self._recalcular()

    def _recalcular(self):
        self.st = R.estatisticas(*self.attrs, nivel=self.nivel, classe=self.classe, bonus=self.bonus, resets=self.resets)
        self.fol = min(getattr(self, "fol", self.st["folego_max"]), self.st["folego_max"])
        self.hp_max = self.st["hp_max"]
        self.hp = min(getattr(self, "hp", self.hp_max), self.hp_max)

    @property
    def mult_abate(self) -> float:
        m = self.mult_abate_base + (R.VIP_BONUS_ABATE if self.vip else 0)
        if self.buff_abate_ate > time.time():
            m += 0.5
        return m

    @property
    def abate_atual(self) -> int:
        return self.base_abate + self.pend["pontos"]

    def buff(self, nome: str, t: float) -> dict:
        b = self.buffs.get(nome)
        return b[1] if b and b[0] > t else {}

    def ganhar_pontos(self, pts: int):
        self.pend["pontos"] += pts
        novo = R.nivel_de(self.abate_atual, self.resets)
        if novo > self.nivel:
            ganhos = novo - self.nivel
            self.nivel = novo
            self._recalcular()
            self.hp = self.hp_max
            self.eventos.append({"e": "nivel", "nv": novo, "pontos": ganhos * R.PONTOS_POR_NIVEL})

    def curar(self, v: float, fonte: str = "cura"):
        antes = self.hp
        self.hp = min(self.hp_max, self.hp + v)
        ganho = round(self.hp - antes)
        if ganho > 0:
            self.eventos.append({"e": "cura", "v": ganho, "f": fonte})
        return ganho


class Monstro:
    def __init__(self, mid: int, tipo: int, dourado: bool = False):
        self.id = mid
        self.tipo = tipo
        self.dourado = dourado
        self.d = R.MONSTROS[tipo]
        if dourado:  # Invasão Dourada: mais forte e dá muito mais
            self.d = {**self.d, "nome": self.d["nome"] + " Dourado", "hp": self.d["hp"] * 6, "def": round(self.d["def"] * 1.2),
                      "pontos": self.d["pontos"] * 5, "nutrientes": self.d["nutrientes"] * 10, "r": round(self.d["r"] * 1.3), "regen": 0.0}
        self.zona = self.d["zona"]
        self.tier = self.zona  # compatibilidade
        self.mapa = R.mapa_da_zona(self.zona)
        self.hp_max = self.d["hp"]
        self.hp = self.d["hp"]
        self.morto_ate = 0.0
        self.cd = 0.0
        self.contrib: set[str] = set()
        self.veneno: list[list] = []
        self.congelado_ate = 0.0
        self.x, self.y = ponto_na_zona(self.zona)
        self.casa = (self.x, self.y)


def spawn_seguro():
    a = random.uniform(0, math.tau)
    r = random.uniform(30, R.ZONA_SEGURA["r"] - 60)
    return R.ZONA_SEGURA["x"] + math.cos(a) * r, R.ZONA_SEGURA["y"] + math.sin(a) * r


def distancia_centro(x, y):
    return _dist(x, y, R.ZONA_SEGURA["x"], R.ZONA_SEGURA["y"])


def tier_em(x, y, mapa: int = 0) -> int:
    d = distancia_centro(x, y)
    zonas = R.MAPAS[mapa]["zonas"]
    for raio, tier in zonas:
        if d <= raio:
            return tier
    return zonas[-1][1]


def ponto_na_zona(zona: int):
    zonas = R.MAPAS[R.mapa_da_zona(zona)]["zonas"]
    i = next(k for k, (_, z) in enumerate(zonas) if z == zona)
    interno = R.ZONA_SEGURA["r"] + 60 if i == 0 else zonas[i - 1][0] + 20
    externo = zonas[i][0] - 20
    for _ in range(300):
        x = random.uniform(60, R.MUNDO_L - 60)
        y = random.uniform(60, R.MUNDO_A - 60)
        if interno <= distancia_centro(x, y) <= externo:
            return x, y
    return R.ZONA_SEGURA["x"] + interno, R.ZONA_SEGURA["y"]


def na_zona_segura(x, y) -> bool:
    return distancia_centro(x, y) <= R.ZONA_SEGURA["r"]


def npc_pos(codigo: str) -> tuple[float, float]:
    n = I.NPCS[codigo]
    return R.ZONA_SEGURA["x"] + n["dx"], R.ZONA_SEGURA["y"] + n["dy"]


class Mundo:
    def __init__(self):
        self.t = 0.0
        self.jogadores: dict[str, Jogador] = {}
        self.monstros: list[Monstro] = []
        self.chao: dict[int, dict] = {}
        self._prox_chao = 1
        self.efeitos: list[dict] = []   # visíveis para todos (tiros, áreas); limpos pelo realtime após enviar
        self.grupos: dict[int, list[str]] = {}  # party: id -> membros (o primeiro é o líder)
        self._prox_grupo = 1
        self.mult_evento = 1.0           # "abate dobrado" = 2.0
        self.evento_nome = ""
        n = 0
        for tipo, qtd in R.MONSTROS_QTD.items():
            for _ in range(qtd):
                self.monstros.append(Monstro(n, tipo))
                n += 1

    # ───────── entrada/saída ─────────
    def entrar(self, pid, nome, doc) -> Jogador:
        j = Jogador(pid, nome, doc)
        j.invuln_ate = self.t + INVULN_S
        self.jogadores[pid] = j
        return j

    def sair(self, pid):
        j = self.jogadores.get(pid)
        if j:
            self._sair_grupo(j, "saiu do jogo")
        return self.jogadores.pop(pid, None)

    def entrada(self, pid, dx, dy, atk, skill, pocao=False, auto=None, autoS=None, arr=None):
        j = self.jogadores.get(pid)
        if not j:
            return
        if not (math.isfinite(dx) and math.isfinite(dy)):
            dx, dy = 0.0, 0.0
        n = math.hypot(dx, dy)
        if n > 1:
            dx, dy = dx / n, dy / n
            n = 1.0
        j.dx, j.dy = dx, dy
        if n > 0.15:
            j.fx, j.fy = dx / n, dy / n
        j.querAtacar = bool(atk)
        if skill:
            j.querSkill = True
        if pocao:
            j.querPocao = True
        if auto is not None:
            j.auto = bool(auto)
        if autoS is not None:
            j.autoS = bool(autoS)
        if arr in R.ARREMESSAVEIS:
            j.querArr = arr

    def invasao_dourada(self) -> int:
        """Bactérias douradas: uma por zona da Placa e uma em cada mapa novo (Golden Invasion do MU)."""
        self.fim_invasao()
        prox = max((m.id for m in self.monstros), default=0) + 1000
        zonas = [1, 2, 3, 4, 5, 6, 8, 10]
        for zona in zonas:
            tipo = next(k for k, v in R.MONSTROS.items() if v["zona"] == zona and not v.get("chefe"))
            self.monstros.append(Monstro(prox + zona, tipo, dourado=True))
        return len(zonas)

    # ───────── teleporte entre mapas (o /move do MU) ─────────
    def teleportar(self, pid: str, mapa) -> str | None:
        """Leva o jogador para a zona segura de outro mapa. Retorna o motivo se não puder."""
        j = self.jogadores.get(pid)
        if not j:
            return "Você não está no jogo."
        try:
            mapa = int(mapa)
        except (TypeError, ValueError):
            return "Mapa inválido."
        if mapa not in R.MAPAS:
            return "Mapa inválido."
        m = R.MAPAS[mapa]
        if j.resets < m["req"]:
            return f"{m['nome']} abre com {m['req']} resets (você tem {j.resets})."
        if j.morto_ate:
            return "Espere renascer."
        if mapa == j.mapa:
            return f"Você já está em {m['nome']}."
        espera = R.TELEPORTE_CD_S - (self.t - j.combate_t)
        if espera > 0:
            return f"Você está em luta. Fique {math.ceil(espera)} s sem lutar para viajar."
        j.mapa = mapa
        j.x, j.y = spawn_seguro()
        j.invuln_ate = self.t + INVULN_S
        j.veneno = []
        j.eventos.append({"e": "mapa", "mp": mapa, "nome": m["nome"]})
        return None

    def _efeito(self, j: Jogador, fx: dict):
        fx["mp"] = j.mapa
        self.efeitos.append(fx)

    def fim_invasao(self):
        self.monstros = [m for m in self.monstros if not m.dourado]

    def forcar_chefe(self):
        for m in self.monstros:
            if m.d.get("chefe") and m.morto_ate:
                m.morto_ate = self.t

    # ───────── simulação ─────────
    def passo(self, dt=TICK):
        self.t += dt
        for j in list(self.jogadores.values()):
            self._jogador(j, dt)
        for m in list(self.monstros):  # cópia: um dourado pode sair da lista ao morrer
            self._monstro(m, dt)
        self._separar()
        self._chao()

    def _jogador(self, j: Jogador, dt):
        if j.morto_ate:
            if self.t >= j.morto_ate:
                j.morto_ate = 0.0
                j.hp = j.hp_max
                j.veneno = []
                j.x, j.y = spawn_seguro()
                j.invuln_ate = self.t + INVULN_S
                j.eventos.append({"e": "renasceu"})
            return
        v = j.st["velocidade"] * (0.5 if self.t < j.lento_ate else 1.0)
        j.x = min(R.MUNDO_L - 10, max(10, j.x + j.dx * v * dt))
        j.y = min(R.MUNDO_A - 10, max(10, j.y + j.dy * v * dt))
        j.cd_atk = max(0.0, j.cd_atk - dt)
        j.cd_skill = max(0.0, j.cd_skill - dt)
        j.cd_pocao = max(0.0, j.cd_pocao - dt)
        j.cd_arr = max(0.0, j.cd_arr - dt)
        parado = self.t - j.esforco_t > R.FOLEGO_ESPERA_S
        fmax = j.st["folego_max"]
        j.fol = min(fmax, j.fol + (R.FOLEGO_REGEN_PARADO if parado else R.FOLEGO_REGEN_ATIVO) * fmax / 100 * dt)
        if j.convite and self.t > j.convite[1]:
            j.convite = None
        seguro = na_zona_segura(j.x, j.y)
        j.hp = min(j.hp_max, j.hp + (j.hp_max * 0.15 if seguro else j.st["regen"]) * dt)
        # veneno em mim
        for vz in list(j.veneno):
            if self.t >= vz[2]:
                vz[2] += 1.0
                dono = self.jogadores.get(vz[3])
                if seguro:
                    continue
                self._ferir_jogador(dono, j, vz[0], "veneno", sem_defesa=True, sem_reflexo=True)
                if j.morto_ate:
                    return
            if self.t >= vz[1]:
                j.veneno.remove(vz)
        if j.querPocao:
            j.querPocao = False
            self._pocao(j)
        if j.querArr:
            cod, j.querArr = j.querArr, None
            self._arremessar(j, cod, seguro)
        if j.cd_atk <= 0 and not seguro:
            quer = j.querAtacar
            if not quer and j.auto:  # automático: só bate se tiver inimigo no alcance
                quer = self._mais_perto(j, j.c["alcance"] + (30 if j.c["ataque"] == "corpo" else 0)) is not None
            if quer:
                if self._gastar(j, R.CUSTO_ATAQUE[j.c["ataque"]]):
                    j.cd_atk = j.st["cd_ataque"]
                    self._atacar(j)
                else:
                    j.cd_atk = 0.3
        querS, j.querSkill = j.querSkill, False
        if j.cd_skill <= 0 and not seguro:
            if not querS and j.autoS:
                querS = self._skill_util(j)
            if querS and self._gastar(j, R.CUSTO_SKILL):
                j.cd_skill = j.st["skill_cd"]
                self._skill(j)

    def _gastar(self, j: Jogador, custo: float) -> bool:
        """Gasta fôlego. Sem fôlego suficiente, o personagem fica cansado e não ataca."""
        if j.fol < custo:
            if self.t > j.aviso_cansado:
                j.aviso_cansado = self.t + 3
                j.eventos.append({"e": "cansado"})
            return False
        j.fol -= custo
        j.esforco_t = self.t
        return True

    def _skill_util(self, j: Jogador) -> bool:
        """Para a habilidade automática: só usa quando faz sentido."""
        sk = j.c["skill"]
        if sk["tipo"] == "cura":
            if j.hp < j.hp_max * 0.7:
                return True
            return any(o.hp < o.hp_max * 0.7 for o in self._membros(j) if _dist(j.x, j.y, o.x, o.y) <= sk["raio"])
        if sk["tipo"] == "escudo":
            return self._mais_perto(j, 220) is not None
        return bool(self._na_area(j, sk.get("raio", 150)))

    def _arremessar(self, j: Jogador, cod: str, seguro: bool):
        a = R.ARREMESSAVEIS[cod]
        if j.cons.get(cod, 0) <= 0:
            j.eventos.append({"e": "aviso", "msg": f"Sem {a['nome']}. Compre no Mercador."})
            return
        if j.cd_arr > 0:
            return
        if cod == "arr_protecao":
            j.buffs["protecao"] = (self.t + a["dur"], {"dd": a["dd"]})
            self._efeito(j, {"f": "protecao", "x": round(j.x), "y": round(j.y), "r": 45})
            j.eventos.append({"e": "aviso", "msg": f"Proteção: -{a['dd']}% de dano por {a['dur']} s"})
        else:
            if seguro:
                j.eventos.append({"e": "aviso", "msg": "Não dá para atacar na zona segura."})
                return
            perto = self._mais_perto(j, a["alcance"])
            if not perto:
                j.eventos.append({"e": "aviso", "msg": "Nenhum inimigo por perto."})
                return
            if not self._gastar(j, R.CUSTO_ARREMESSO):
                return
            alvo, x, y, _ = perto
            self._efeito(j, {"f": "frasco", "x": round(j.x), "y": round(j.y), "x2": round(x), "y2": round(y),
                                 "m": 1 if cod == "arr_gelo" else 0})
            if cod == "arr_veneno":
                alvo.veneno.append([15 + j.st["dano"] * 0.5, self.t + a["dur"], self.t + 1.0, j.id])
                j.eventos.append({"e": "status", "x": round(x), "y": round(y), "txt": "ENVENENADO", "cor": "veneno"})
            else:
                if isinstance(alvo, Monstro):
                    alvo.congelado_ate = self.t + a["dur"]
                else:
                    alvo.lento_ate = self.t + a["dur"]
                    alvo.eventos.append({"e": "aviso", "msg": f"{j.nome} te congelou!"})
                j.eventos.append({"e": "status", "x": round(x), "y": round(y), "txt": "CONGELADO", "cor": "gelo"})
        j.cons[cod] -= 1
        j.pend["cons"][cod] = j.pend["cons"].get(cod, 0) - 1
        j.cd_arr = R.CD_ARREMESSO

    # ───────── party (grupo) ─────────
    def _membros(self, j: Jogador) -> list[Jogador]:
        if not j.grupo or j.grupo not in self.grupos:
            return [j]
        return [self.jogadores[p] for p in self.grupos[j.grupo] if p in self.jogadores]

    def mesmo_grupo(self, a: Jogador, b: Jogador) -> bool:
        return bool(a.grupo) and a.grupo == b.grupo

    def _avisar_grupo(self, gid: int, msg: str):
        for p in self.grupos.get(gid, []):
            if p in self.jogadores:
                self.jogadores[p].eventos.append({"e": "aviso", "msg": msg})

    def _sair_grupo(self, j: Jogador, motivo: str = "saiu do grupo"):
        gid = j.grupo
        if not gid or gid not in self.grupos:
            j.grupo = None
            return
        membros = self.grupos[gid]
        if j.id in membros:
            membros.remove(j.id)
        j.grupo = None
        self._avisar_grupo(gid, f"{j.nome} {motivo}.")
        if len(membros) <= 1:  # grupo de uma pessoa só acaba
            for p in membros:
                if p in self.jogadores:
                    self.jogadores[p].grupo = None
            del self.grupos[gid]

    def party(self, pid: str, acao: str, alvo: str | None = None):
        """Ações do grupo vindas do celular: convidar, aceitar, recusar, sair, expulsar."""
        j = self.jogadores.get(pid)
        if not j:
            return
        aviso = lambda msg: j.eventos.append({"e": "aviso", "msg": msg})  # noqa: E731
        if acao == "convidar":
            o = self.jogadores.get(alvo or "") or next((x for x in self.jogadores.values() if x.nome.lower() == (alvo or "").lower()), None)
            if not o or o is j:
                return aviso("Jogador não encontrado (precisa estar online).")
            if o.grupo:
                return aviso(f"{o.nome} já está em um grupo.")
            if len(self._membros(j)) >= R.PARTY_MAX:
                return aviso("Seu grupo está cheio.")
            o.convite = (j.id, self.t + R.PARTY_CONVITE_S)
            o.eventos.append({"e": "convite", "de": j.nome, "id": j.id})
            return aviso(f"Convite enviado para {o.nome}.")
        if acao == "aceitar":
            if not j.convite or j.convite[0] not in self.jogadores:
                j.convite = None
                return aviso("O convite expirou.")
            lider = self.jogadores[j.convite[0]]
            j.convite = None
            if j.grupo:
                self._sair_grupo(j)
            if not lider.grupo:
                gid = self._prox_grupo
                self._prox_grupo += 1
                self.grupos[gid] = [lider.id]
                lider.grupo = gid
            if len(self.grupos[lider.grupo]) >= R.PARTY_MAX:
                return aviso("O grupo está cheio.")
            self.grupos[lider.grupo].append(j.id)
            j.grupo = lider.grupo
            self._avisar_grupo(j.grupo, f"{j.nome} entrou no grupo!")
            return
        if acao == "recusar":
            if j.convite and j.convite[0] in self.jogadores:
                self.jogadores[j.convite[0]].eventos.append({"e": "aviso", "msg": f"{j.nome} recusou o convite."})
            j.convite = None
            return
        if acao == "sair":
            return self._sair_grupo(j)
        if acao == "expulsar":
            if not j.grupo or self.grupos.get(j.grupo, [None])[0] != j.id:
                return aviso("Só o líder pode tirar alguém do grupo.")
            o = self.jogadores.get(alvo or "")
            if o and o.grupo == j.grupo and o is not j:
                o.eventos.append({"e": "aviso", "msg": "Você foi removido do grupo."})
                self._sair_grupo(o, "foi removido do grupo")

    def _pocao(self, j: Jogador):
        if j.cd_pocao > 0 or j.hp >= j.hp_max:
            return
        for cod in ("pocao_g", "pocao_m", "pocao_p"):
            if j.cons.get(cod, 0) > 0:
                p = R.POCOES[cod]
                j.cons[cod] -= 1
                j.pend["cons"][cod] = j.pend["cons"].get(cod, 0) - 1
                j.cd_pocao = R.CD_POCAO
                j.curar(p["fixa"] + j.hp_max * p["pct"], "pocao")
                return
        j.eventos.append({"e": "aviso", "msg": "Sem poções! Compre no Mercador."})

    # ───────── alvos ─────────
    def _inimigos(self, j: Jogador):
        for m in self.monstros:
            if not m.morto_ate and m.hp > 0 and m.mapa == j.mapa:
                yield m, m.x, m.y, m.d["r"]
        for o in self.jogadores.values():
            if o is j or o.mapa != j.mapa or o.morto_ate or self.t < o.invuln_ate or na_zona_segura(o.x, o.y):
                continue
            if (j.guilda and o.guilda == j.guilda) or self.mesmo_grupo(j, o):
                continue  # mesma guilda ou mesmo grupo não se ataca
            yield o, o.x, o.y, RAIO_JOGADOR

    def _mais_perto(self, j: Jogador, alcance: float):
        melhor, md = None, 1e9
        for alvo, x, y, r in self._inimigos(j):
            d = _dist(j.x, j.y, x, y) - r
            if d <= alcance and d < md:
                melhor, md = (alvo, x, y, r), d
        return melhor

    def _rolar(self, j: Jogador, base: float) -> tuple[float, str]:
        """Rola o dano como no MU: normal, crítico (azul claro) ou excelente (verde-água)."""
        padrao = "magia" if j.c["ataque"] == "magia" else "normal"
        if random.random() * 100 < j.st["exc"]:
            return base * 1.3, "exc"
        if random.random() * 100 < j.st["crit"]:
            return base * 1.15, "crit"
        return base * random.uniform(0.85, 1.0), padrao

    def _acertar(self, j: Jogador, alvo, base: float, tp: str | None = None):
        dano, tipo = self._rolar(j, base)
        if tp:
            tipo = tp if tipo in ("normal", "magia") else tipo
        if isinstance(alvo, Monstro):
            self._dano_monstro(j, alvo, dano, tipo)
        else:
            self._ferir_jogador(j, alvo, dano, tipo)

    # ───────── ataque básico ─────────
    def _atacar(self, j: Jogador):
        if na_zona_segura(j.x, j.y):
            return
        alcance = j.c["alcance"]
        perto = self._mais_perto(j, alcance + (30 if j.c["ataque"] == "corpo" else 0))
        if perto:  # mira automática (bom para celular)
            _, x, y, _ = perto
            d = _dist(j.x, j.y, x, y) or 1
            j.fx, j.fy = (x - j.x) / d, (y - j.y) / d
        if j.c["ataque"] == "corpo":
            self._efeito(j, {"f": "corte", "x": round(j.x), "y": round(j.y), "a": round(math.atan2(j.fy, j.fx), 2), "r": alcance})
            for alvo, x, y, r in list(self._inimigos(j)):
                if self._no_cone(j, x, y, r, alcance):
                    self._acertar(j, alvo, j.st["dano"])
        elif perto:
            alvo, x, y, _ = perto
            self._efeito(j, {"f": "tiro", "x": round(j.x), "y": round(j.y), "x2": round(x), "y2": round(y),
                                 "m": 1 if j.c["ataque"] == "magia" else 0})
            self._acertar(j, alvo, j.st["dano"])

    @staticmethod
    def _no_cone(j, x, y, r, alcance):
        d = _dist(j.x, j.y, x, y)
        if d > alcance + r:
            return False
        if d < 1:
            return True
        return ((x - j.x) * j.fx + (y - j.y) * j.fy) / d > 0.2

    def _na_area(self, j: Jogador, raio: float):
        return [(a, x, y, r) for a, x, y, r in self._inimigos(j) if _dist(j.x, j.y, x, y) <= raio + r]

    # ───────── habilidades ─────────
    def _skill(self, j: Jogador):
        sk = j.c["skill"]
        tipo = sk["tipo"]
        base = j.st["dano"] * j.st["skill_mult"]
        fx = {"x": round(j.x), "y": round(j.y), "r": sk.get("raio", 0)}
        if tipo in ("area", "enxame", "explosao"):
            if tipo == "explosao":
                j.invuln_ate = self.t + sk["invuln"]
            self._efeito(j, {"f": tipo, **fx})
            tp = "magia" if tipo == "enxame" else None
            for alvo, *_ in self._na_area(j, sk["raio"]):
                self._acertar(j, alvo, base, tp)
        elif tipo == "veneno":
            self._efeito(j, {"f": "veneno", **fx})
            dps = j.st["dano"] * sk["dps"]
            for alvo, *_ in self._na_area(j, sk["raio"]):
                self._acertar(j, alvo, j.st["dano"] * sk["mult"], "magia")
                alvo.veneno.append([dps, self.t + sk["dur"], self.t + 1.0, j.id])
        elif tipo == "cura":
            self._efeito(j, {"f": "cura", **fx})
            valor = 20 + j.st["energia_total"] * 0.6 + j.hp_max * 0.08
            for o in self.jogadores.values():  # cura você e todos os jogadores por perto
                if not o.morto_ate and o.mapa == j.mapa and _dist(j.x, j.y, o.x, o.y) <= sk["raio"]:
                    o.curar(valor, "skill")
        elif tipo == "escudo":
            j.buffs["escudo"] = (self.t + sk["dur"], {"dd": sk["dd"], "reflexo": sk["reflexo"]})
            self._efeito(j, {"f": "escudo", **fx, "r": 40})
            j.eventos.append({"e": "aviso", "msg": f"{sk['nome']}: -{sk['dd']}% de dano e reflete {sk['reflexo']}%"})

    # ───────── dano em monstro ─────────
    def _dano_monstro(self, j: Jogador | None, m: Monstro, dano: float, tipo: str = "normal", sem_defesa=False):
        if m.morto_ate or m.hp <= 0:
            return
        d = m.d
        if not sem_defesa:
            dano = R.dano_final(dano, d["def"])
        m.hp -= dano
        if j:
            m.contrib.add(j.id)
            j.eventos.append({"e": "dano", "x": round(m.x), "y": round(m.y), "v": max(1, round(dano)), "tp": tipo})
        if m.hp <= 0:
            self._matar_monstro(j, m)

    def _matar_monstro(self, j: Jogador | None, m: Monstro):
        d = m.d
        m.hp = 0
        m.morto_ate = self.t + d["respawn"]
        m.veneno = []
        chefe = bool(d.get("chefe"))
        fator = 1.0
        if chefe:
            ganhadores = [self.jogadores[p] for p in m.contrib if p in self.jogadores]
        elif j and j.id in self.jogadores:
            # party: o abate é dividido entre quem está perto, com bônus por membro (como no MU)
            ganhadores = [g for g in self._membros(j) if not g.morto_ate and g.mapa == m.mapa
                          and _dist(g.x, g.y, m.x, m.y) <= R.PARTY_RAIO]
            if j not in ganhadores:
                ganhadores.append(j)
            n = len(ganhadores)
            fator = (1 + R.PARTY_BONUS * (n - 1)) / n
        else:
            ganhadores = []
        m.contrib = set()
        for g in ganhadores:
            matador = chefe or g is j
            pts = max(1, round(d["pontos"] * g.mult_abate * self.mult_evento * fator))
            nut = round(d["nutrientes"] * (1 + g.st["nutr_pct"] / 100 + (R.VIP_BONUS_NUTR if g.vip else 0))) if matador else 0
            if matador:
                g.pend["nutrientes"] += nut
                g.pend["abates"] += 1
            chave = "chefe" if chefe else f"z{d['zona']}"
            g.pend["zonas"][chave] = g.pend["zonas"].get(chave, 0) + 1
            g.eventos.append({"e": "abate", "pontos": pts, "nutrientes": nut, "chefe": 1 if chefe else 0,
                              "grupo": 0 if matador else 1})
            g.ganhar_pontos(pts)
            if matador and g.st["hp_abate"]:
                g.curar(g.hp_max / 8 * g.st["hp_abate"], "abate")
        dono = None if chefe else (j.id if j else None)
        if m.dourado:
            if m in self.monstros:
                self.monstros.remove(m)  # dourado não renasce
            for drop in I.gerar_drops_dourado(R.tier_do_monstro(m.tipo)):
                self.soltar(m.x + random.uniform(-30, 30), m.y + random.uniform(-30, 30), drop, dono, m.mapa)
            for o in self.jogadores.values():
                o.eventos.append({"e": "aviso", "msg": f"★ {j.nome if j else 'Alguém'} derrotou o {d['nome']}!"})
            return
        for drop in I.gerar_drops(m.tipo):
            self.soltar(m.x + random.uniform(-25, 25), m.y + random.uniform(-25, 25), drop, dono, m.mapa)

    # ───────── dano em jogador ─────────
    def _ferir_jogador(self, atacante: Jogador | None, o: Jogador, dano: float, tipo: str = "normal",
                       monstro: Monstro | None = None, sem_defesa=False, sem_reflexo=False):
        if o.morto_ate or self.t < o.invuln_ate:
            return
        o.combate_t = self.t
        if atacante:
            atacante.combate_t = self.t
        if not sem_defesa:
            dano = R.dano_final(dano, o.st["defesa"])
        esc = o.buff("escudo", self.t)
        dd = min(70, o.st["dd"] + esc.get("dd", 0) + o.buff("protecao", self.t).get("dd", 0))
        reducao = dd + o.st["absorcao"] * (1 - dd / 100)
        dano = max(1.0, dano * (1 - min(85, reducao) / 100))
        o.hp -= dano
        if atacante:
            atacante.eventos.append({"e": "dano", "x": round(o.x), "y": round(o.y), "v": round(dano), "tp": tipo})
        o.eventos.append({"e": "atingido", "v": round(dano), "tp": tipo})
        # reflexo (roxo) — o dano refletido não reflete de novo
        ref = o.st["reflexo"] + esc.get("reflexo", 0)
        if ref > 0 and not sem_reflexo and (atacante or monstro):
            refl = dano * min(80, ref) / 100
            if monstro:  # quem refletiu leva o crédito se o bicho morrer
                self._dano_monstro(o, monstro, refl, "reflexo", sem_defesa=True)
            elif atacante and not atacante.morto_ate:
                o.eventos.append({"e": "dano", "x": round(atacante.x), "y": round(atacante.y), "v": round(refl), "tp": "reflexo"})
                self._ferir_jogador(o, atacante, refl, "reflexo", sem_defesa=True, sem_reflexo=True)
        if o.hp <= 0:
            self._matar_jogador(o, atacante, monstro)

    def _matar_jogador(self, o: Jogador, atacante: Jogador | None, monstro: Monstro | None):
        o.hp = 0
        o.morto_ate = self.t + RESPAWN_JOGADOR_S
        o.veneno = []
        o.eventos.append({"e": "morreu", "por": atacante.nome if atacante else (monstro.d["nome"] if monstro else "veneno")})
        if atacante and atacante is not o:
            ult = atacante.ultimo_pvp.get(o.id, -1e9)
            if self.t - ult >= R.PVP_COOLDOWN_MESMA_VITIMA_S:
                atacante.ultimo_pvp[o.id] = self.t
                pts = max(1, round(R.PONTOS_ABATE_PVP * atacante.mult_abate))
                atacante.pend["pvp"] += 1
                atacante.eventos.append({"e": "abate_pvp", "nome": o.nome, "pontos": pts})
                atacante.ganhar_pontos(pts)
            else:
                atacante.eventos.append({"e": "abate_pvp", "nome": o.nome, "pontos": 0})

    # compatibilidade com testes antigos
    def _dano_jogador(self, j, o, dano):
        self._ferir_jogador(j, o, dano)

    # ───────── monstros ─────────
    def _monstro(self, m: Monstro, dt):
        if m.morto_ate:
            if self.t >= m.morto_ate:
                m.morto_ate = 0.0
                m.hp = m.hp_max
                m.congelado_ate = 0.0
                m.x, m.y = ponto_na_zona(m.zona)
                m.casa = (m.x, m.y)
            return
        d = m.d
        for vz in list(m.veneno):
            if self.t >= vz[2]:
                vz[2] += 1.0
                self._dano_monstro(self.jogadores.get(vz[3]), m, vz[0], "veneno", sem_defesa=True)
                if m.morto_ate:
                    return
            if self.t >= vz[1]:
                m.veneno.remove(vz)
        if self.t < m.congelado_ate:  # congelado: não anda nem ataca
            return
        m.cd = max(0.0, m.cd - dt)
        alvo, melhor = None, 260.0 + d["r"]
        for j in self.jogadores.values():
            if j.mapa != m.mapa or j.morto_ate or self.t < j.invuln_ate or na_zona_segura(j.x, j.y):
                continue
            dd = _dist(m.x, m.y, j.x, j.y)
            if dd < melhor:
                alvo, melhor = j, dd
        if alvo:
            if melhor > d["r"] + RAIO_JOGADOR:
                nx = m.x + (alvo.x - m.x) / melhor * d["vel"] * dt
                ny = m.y + (alvo.y - m.y) / melhor * d["vel"] * dt
                if not na_zona_segura(nx, ny):
                    m.x, m.y = nx, ny
            elif m.cd <= 0:
                m.cd = 1.0
                self._ferir_jogador(None, alvo, d["dano"], "normal", monstro=m)
        else:
            cx, cy = m.casa
            dd = _dist(m.x, m.y, cx, cy)
            if dd > 4:
                m.x += (cx - m.x) / dd * d["vel"] * 0.5 * dt
                m.y += (cy - m.y) / dd * d["vel"] * 0.5 * dt
            m.hp = min(m.hp_max, m.hp + m.hp_max * d["regen"] * dt)
            if m.hp >= m.hp_max:
                m.contrib = set()

    def _separar(self):
        vivos = [m for m in self.monstros if not m.morto_ate]
        for i, a in enumerate(vivos):
            for b in vivos[i + 1:]:
                if a.mapa != b.mapa:
                    continue
                dx, dy = b.x - a.x, b.y - a.y
                minimo = (a.d["r"] + b.d["r"]) * 0.85
                if abs(dx) > minimo or abs(dy) > minimo:
                    continue
                d = math.hypot(dx, dy)
                if d >= minimo:
                    continue
                if d < 0.01:
                    dx, dy, d = 1.0, 0.0, 1.0
                empurra = (minimo - d) / 2
                a.x -= dx / d * empurra; a.y -= dy / d * empurra
                b.x += dx / d * empurra; b.y += dy / d * empurra

    # ───────── itens no chão ─────────
    def soltar(self, x, y, drop: dict, dono: str | None, mapa: int = 0):
        cid = self._prox_chao
        self._prox_chao += 1
        if "item" in drop:
            it = drop["item"]
            nome = ("Mutante " if it.get("exc") else "") + it["nome"] + (f" +{it['nv']}" if it.get("nv") else "")
            cor = "exc" if it.get("exc") else ("asas" if it["tipo"] == "asas" else "item")
        else:
            nome = I.CONSUMIVEIS[drop["cons"]]["nome"]
            cor = "enz" if drop["cons"].startswith("enz") else "pocao"
        self.chao[cid] = {"id": cid, "x": x, "y": y, "mapa": mapa, **drop, "nome": nome, "cor": cor, "dono": dono,
                          "dono_ate": self.t + DONO_S, "some_ate": self.t + SOME_S}
        return cid

    def _chao(self):
        if not self.chao:
            return
        for cid, c in list(self.chao.items()):
            if self.t >= c["some_ate"]:
                del self.chao[cid]
                continue
            for j in self.jogadores.values():
                if j.morto_ate or j.mapa != c["mapa"] or _dist(j.x, j.y, c["x"], c["y"]) > RAIO_PEGAR:
                    continue
                if c["dono"] and c["dono"] != j.id and self.t < c["dono_ate"]:
                    dono = self.jogadores.get(c["dono"])
                    if not (dono and self.mesmo_grupo(dono, j)):
                        continue
                if "item" in c:
                    if j.inv_count >= j.inv_max:
                        if self.t > j.aviso_bolsa:
                            j.aviso_bolsa = self.t + 5
                            j.eventos.append({"e": "aviso", "msg": "Bolsa cheia! Venda ou descarte itens."})
                        continue
                    j.pend["itens"].append(c["item"])
                    j.inv_count += 1
                else:
                    j.pend["cons"][c["cons"]] = j.pend["cons"].get(c["cons"], 0) + c.get("qtd", 1)
                    j.cons[c["cons"]] = j.cons.get(c["cons"], 0) + c.get("qtd", 1)
                j.eventos.append({"e": "pegou", "nome": c["nome"], "cor": c["cor"]})
                del self.chao[cid]
                break

    # ───────── snapshot ─────────
    def snapshot(self, pid) -> dict | None:
        j = self.jogadores.get(pid)
        if not j:
            return None
        perto = lambda x, y, mp=0: mp == j.mapa and abs(j.x - x) <= VISAO and abs(j.y - y) <= VISAO * 0.75  # noqa: E731
        outros = [
            {"id": o.id, "n": o.nome, "x": round(o.x), "y": round(o.y), "hp": round(o.hp), "hm": o.hp_max,
             "r": o.resets, "nv": o.nivel, "m": 1 if o.morto_ate else 0, "cl": o.classe, "as": o.asas,
             "g": o.guilda or "", "vis": o.visual or "", "esc": 1 if o.buff("escudo", self.t) else 0,
             "pt": 1 if self.mesmo_grupo(j, o) else 0, "pe": o.pet, "fl": o.fala[0] if o.fala and o.fala[1] > self.t else ""}
            for o in self.jogadores.values() if o is not j and perto(o.x, o.y, o.mapa)
        ]
        mons = [
            {"id": m.id, "k": m.tipo, "x": round(m.x), "y": round(m.y), "hp": round(m.hp), "hm": m.hp_max,
             "v": 1 if m.veneno else 0, "g": 1 if self.t < m.congelado_ate else 0, "gd": 1 if m.dourado else 0,
             **({"r": m.d["r"], "n": m.d["nome"]} if m.dourado else {})}
            for m in self.monstros if not m.morto_ate and perto(m.x, m.y, m.mapa)
        ]
        chao = [{"id": c["id"], "x": round(c["x"]), "y": round(c["y"]), "n": c["nome"], "c": c["cor"],
                 "meu": 1 if (not c["dono"] or c["dono"] == j.id or self.t >= c["dono_ate"]) else 0}
                for c in self.chao.values() if perto(c["x"], c["y"], c["mapa"])]
        efs = [e for e in self.efeitos if perto(e["x"], e["y"], e.get("mp", 0))]
        ev, j.eventos = j.eventos, []
        return {
            "t": "snap",
            "eu": {"x": round(j.x), "y": round(j.y), "hp": round(j.hp), "hm": j.hp_max, "mp": j.mapa,
                   "cdS": round(j.cd_skill, 1), "cdSm": j.st["skill_cd"],
                   "morto": 1 if j.morto_ate else 0, "inv": 1 if self.t < j.invuln_ate else 0,
                   "seg": 1 if na_zona_segura(j.x, j.y) else 0,
                   "pts": j.pend["pontos"], "nut": j.pend["nutrientes"],
                   "nv": j.nivel, "nvm": R.NIVEL_MAX, "r": j.resets,
                   "ab": j.abate_atual, "abn": R.abate_necessario(j.resets),
                   "cl": j.classe, "as": j.asas, "pe": j.pet, "vis": j.visual or "", "g": j.guilda or "",
                   "pot": {k: j.cons.get(k, 0) for k in R.POCOES}, "bolsa": [j.inv_count, j.inv_max],
                   "esc": 1 if j.buff("escudo", self.t) else 0, "ven": 1 if j.veneno else 0,
                   "fol": round(j.fol), "folm": j.st["folego_max"], "auto": 1 if j.auto else 0, "autoS": 1 if j.autoS else 0,
                   "arr": {k: j.cons.get(k, 0) for k in R.ARREMESSAVEIS},
                   "prot": 1 if j.buff("protecao", self.t) else 0, "lento": 1 if self.t < j.lento_ate else 0,
                   "pt": [{"id": o.id, "n": o.nome, "hp": round(o.hp), "hm": o.hp_max, "nv": o.nivel, "r": o.resets,
                           "l": 1 if self.grupos.get(j.grupo, [None])[0] == o.id else 0, "m": 1 if o.morto_ate else 0}
                          for o in self._membros(j)] if j.grupo else [],
                   "fl": j.fala[0] if j.fala and j.fala[1] > self.t else "",
                   "cv": (self.jogadores[j.convite[0]].nome if j.convite and j.convite[0] in self.jogadores else "")},
            "jog": outros,
            "mon": mons,
            "chao": chao,
            "fx": efs,
            "ev": ev,
            "evt": self.evento_nome,
            "online": len(self.jogadores),
        }
