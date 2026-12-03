"""Conta: cadastro, login, recuperação e troca de senha."""
from __future__ import annotations

import asyncio
import hashlib
import os
import re
import secrets
import smtplib
import time
import uuid
from datetime import date, datetime, timedelta, timezone
from email.message import EmailMessage

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, EmailStr, Field

import itens
import regras
from database import contas_col, personagens_col
from security import gerar_hash_senha, verificar_senha

router = APIRouter(prefix="/auth", tags=["conta"])

USUARIO_RE = re.compile(r"^[A-Za-z0-9_]{3,16}$")
_pedidos_recuperacao: dict[str, list[float]] = {}  # e-mail -> instantes (limite simples)


def agora() -> datetime:
    return datetime.now(timezone.utc)


class CadastroIn(BaseModel):
    usuario: str = Field(min_length=3, max_length=16)
    email: EmailStr
    senha: str = Field(min_length=8, max_length=128)
    nascimento: date
    classe: str = regras.CLASSE_INICIAL


class LoginIn(BaseModel):
    email: EmailStr
    senha: str = Field(min_length=1, max_length=128)


class EsqueciIn(BaseModel):
    email: EmailStr


class RedefinirIn(BaseModel):
    token: str = Field(min_length=10, max_length=200)
    senha: str = Field(min_length=8, max_length=128)


class TrocarSenhaIn(BaseModel):
    senha_atual: str = Field(min_length=1, max_length=128)
    senha_nova: str = Field(min_length=8, max_length=128)


class ContaOut(BaseModel):
    id: str
    usuario: str
    email: str
    token: str | None = None


def _idade(nasc: date) -> int:
    hoje = date.today()
    return hoje.year - nasc.year - ((hoje.month, hoje.day) < (nasc.month, nasc.day))


def _novo_personagem(conta_id: str, nome: str, classe: str = regras.CLASSE_INICIAL) -> dict:
    estilo = regras.CLASSES[classe]["ataque"]
    # como no MU, começa com uma arma e uma armadura básicas + algumas poções
    equipado = {"arma": itens.novo_item("arma", 1, estilo), "armadura": itens.novo_item("armadura", 1)}
    return {
        "id": str(uuid.uuid4()),
        "conta_id": conta_id,
        "nome": nome,
        "classe": classe,
        "inventario": [],
        "equipado": equipado,
        "consumiveis": {"pocao_p": 10},
        "inv_v": 0,
        "guilda": None,
        "resets": 0,
        "pontos_abate": 0,
        "nutrientes": 0,
        "pontos_livres": regras.PONTOS_INICIAIS,
        "nivel": 1,
        "forca": 0,
        "agilidade": 0,
        "energia": 0,
        "vida": 0,
        "abates_total": 0,
        "abates_pvp": 0,
        "criado_em": agora(),
    }


async def conta_logada(x_token: str | None = Header(default=None, alias="x-token")) -> dict:
    if not x_token:
        raise HTTPException(401, "Entre na sua conta.")
    conta = await contas_col.find_one({"token": x_token})
    if not conta:
        raise HTTPException(401, "Sessão expirada. Entre novamente.")
    if conta.get("banido"):
        raise HTTPException(403, "Conta suspensa.")
    return conta


@router.post("/cadastro", response_model=ContaOut)
async def cadastro(dados: CadastroIn):
    if not USUARIO_RE.match(dados.usuario):
        raise HTTPException(400, "O usuário deve ter 3 a 16 letras, números ou _.")
    if dados.classe not in regras.CLASSES_INICIAIS:
        raise HTTPException(400, "Escolha uma das classes iniciais.")
    if _idade(dados.nascimento) < regras.IDADE_MINIMA_CADASTRO:
        raise HTTPException(400, f"Idade mínima para jogar: {regras.IDADE_MINIMA_CADASTRO} anos.")
    email = dados.email.lower()
    if await contas_col.find_one({"email": email}):
        raise HTTPException(409, "Este e-mail já tem conta.")
    if await contas_col.find_one({"usuario_lower": dados.usuario.lower()}):
        raise HTTPException(409, "Este nome de usuário já existe.")

    conta = {
        "id": str(uuid.uuid4()),
        "usuario": dados.usuario,
        "usuario_lower": dados.usuario.lower(),
        "email": email,
        "senha_hash": gerar_hash_senha(dados.senha),
        "token": secrets.token_urlsafe(32),
        "nascimento": datetime(dados.nascimento.year, dados.nascimento.month, dados.nascimento.day),
        "criada_em": agora(),
        "banido": False,
        "creditos": 0,
    }
    await contas_col.insert_one(conta)
    await personagens_col.insert_one(_novo_personagem(conta["id"], dados.usuario, dados.classe))
    return ContaOut(id=conta["id"], usuario=conta["usuario"], email=email, token=conta["token"])


@router.post("/login", response_model=ContaOut)
async def login(dados: LoginIn):
    conta = await contas_col.find_one({"email": dados.email.lower()})
    # mesma mensagem para e-mail inexistente e senha errada (não revela quem tem conta)
    if not conta or not verificar_senha(dados.senha, conta["senha_hash"]):
        raise HTTPException(401, "E-mail ou senha incorretos.")
    if conta.get("banido"):
        raise HTTPException(403, "Conta suspensa.")
    token = secrets.token_urlsafe(32)  # novo token a cada login
    await contas_col.update_one({"id": conta["id"]}, {"$set": {"token": token}})
    return ContaOut(id=conta["id"], usuario=conta["usuario"], email=conta["email"], token=token)


@router.get("/eu", response_model=ContaOut)
async def eu(conta: dict = Depends(conta_logada)):
    return ContaOut(id=conta["id"], usuario=conta["usuario"], email=conta["email"])


@router.post("/trocar-senha")
async def trocar_senha(dados: TrocarSenhaIn, conta: dict = Depends(conta_logada)):
    if not verificar_senha(dados.senha_atual, conta["senha_hash"]):
        raise HTTPException(400, "Senha atual incorreta.")
    await contas_col.update_one(
        {"id": conta["id"]},
        {"$set": {"senha_hash": gerar_hash_senha(dados.senha_nova), "token": secrets.token_urlsafe(32)}},
    )
    return {"ok": True}


def _enviar_email(destino: str, link: str):
    host = os.environ.get("SMTP_HOST")
    if not host:
        print(f"\n🔑 [recuperação de senha] link para {destino}: {link}\n")
        return
    msg = EmailMessage()
    msg["Subject"] = "Recuperação de senha — Bacteria"
    msg["From"] = os.environ.get("SMTP_FROM", os.environ.get("SMTP_USER", "nao-responda@localhost"))
    msg["To"] = destino
    msg.set_content(
        f"Você pediu para redefinir sua senha.\n\nAbra o link (vale por 1 hora):\n{link}\n\n"
        "Se não foi você, ignore esta mensagem."
    )
    try:
        with smtplib.SMTP(host, int(os.environ.get("SMTP_PORT", "587")), timeout=15) as s:
            s.starttls()
            if os.environ.get("SMTP_USER"):
                s.login(os.environ["SMTP_USER"], os.environ.get("SMTP_PASSWORD", ""))
            s.send_message(msg)
    except Exception as exc:
        print(f"⚠️  Falha ao enviar e-mail de recuperação: {exc!r}")


@router.post("/esqueci-senha")
async def esqueci_senha(dados: EsqueciIn):
    email = dados.email.lower()
    # limite: 3 pedidos por hora por e-mail
    agora_s = time.time()
    historico = [t for t in _pedidos_recuperacao.get(email, []) if agora_s - t < 3600]
    if len(historico) >= 3:
        raise HTTPException(429, "Muitos pedidos. Tente novamente em uma hora.")
    historico.append(agora_s)
    _pedidos_recuperacao[email] = historico

    conta = await contas_col.find_one({"email": email})
    if conta:
        bruto = secrets.token_urlsafe(32)
        await contas_col.update_one(
            {"id": conta["id"]},
            {"$set": {
                "reset_hash": hashlib.sha256(bruto.encode()).hexdigest(),
                "reset_expira": agora() + timedelta(hours=1),
            }},
        )
        base = os.environ.get("FRONTEND_URL", "http://localhost:5173").rstrip("/")
        await asyncio.to_thread(_enviar_email, email, f"{base}/redefinir?token={bruto}")
    # resposta igual exista a conta ou não
    return {"ok": True, "mensagem": "Se o e-mail tiver conta, enviamos um link para redefinir a senha."}


@router.post("/redefinir-senha")
async def redefinir_senha(dados: RedefinirIn):
    h = hashlib.sha256(dados.token.encode()).hexdigest()
    conta = await contas_col.find_one({"reset_hash": h})
    if not conta:
        raise HTTPException(400, "Link inválido ou já usado.")
    expira = conta.get("reset_expira")
    if expira is not None and expira.tzinfo is None:
        expira = expira.replace(tzinfo=timezone.utc)
    if not expira or expira < agora():
        raise HTTPException(400, "Link expirado. Peça um novo.")
    await contas_col.update_one(
        {"id": conta["id"]},
        {"$set": {"senha_hash": gerar_hash_senha(dados.senha), "token": secrets.token_urlsafe(32)},
         "$unset": {"reset_hash": "", "reset_expira": ""}},
    )
    return {"ok": True}
