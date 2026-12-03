import os

from motor.motor_asyncio import AsyncIOMotorClient

MONGO_URL = os.environ.get("MONGO_URL", "mongodb://localhost:27017")
DB_NAME = os.environ.get("DB_NAME", "bacteria_mmo")

client = AsyncIOMotorClient(MONGO_URL)
db = client[DB_NAME]

contas_col = db["contas"]
personagens_col = db["personagens"]
guildas_col = db["guildas"]
movimentos_col = db["movimentos"]  # histórico de créditos (auditoria)
pedidos_col = db["pedidos"]        # pedidos de compra de créditos (aprovados pelo dono)


async def garantir_indices():
    for coluna, campo, unico in [
        (contas_col, "id", True),
        (contas_col, "token", True),
        (contas_col, "email", True),
        (contas_col, "usuario_lower", True),
        (personagens_col, "id", True),
        (personagens_col, "conta_id", True),
        (personagens_col, "resets", False),
        (personagens_col, "guilda", False),
        (guildas_col, "nome_lower", True),
    ]:
        try:
            await coluna.create_index(campo, unique=unico)
        except Exception as exc:  # não derruba o servidor por causa de dados antigos
            print(f"⚠️  Não foi possível criar índice em {campo}: {exc}")


def configurar(novo_db):
    """Troca o banco inteiro (usado nos testes e no modo sem MongoDB). Chame antes de importar o server."""
    global db, contas_col, personagens_col, guildas_col, movimentos_col, pedidos_col
    db = novo_db
    contas_col = db["contas"]
    personagens_col = db["personagens"]
    guildas_col = db["guildas"]
    movimentos_col = db["movimentos"]
    pedidos_col = db["pedidos"]
    global CONFIGURADO
    CONFIGURADO = True


CONFIGURADO = False
