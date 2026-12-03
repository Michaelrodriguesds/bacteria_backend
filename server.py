from dotenv import load_dotenv

load_dotenv()

import os
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware

import eventos
import realtime
from database import garantir_indices
from routers import auth, inventario, personagem, social


@asynccontextmanager
async def lifespan(app: FastAPI):
    await garantir_indices()
    await realtime.garantir_loop()
    yield


app = FastAPI(title="Bacteria MMO", lifespan=lifespan)

origens = [o.strip().rstrip("/") for o in os.environ.get("CORS_ORIGINS", "http://localhost:5173").split(",") if o.strip()]
app.add_middleware(CORSMiddleware, allow_origins=origens, allow_credentials=False,
                   allow_methods=["*"], allow_headers=["*"])

api_router = APIRouter(prefix="/api")


@api_router.get("/saude")
async def saude():
    return {"ok": True, "online": len(realtime.mundo.jogadores)}


api_router.include_router(auth.router)
api_router.include_router(personagem.router)
api_router.include_router(inventario.router)
api_router.include_router(social.router)
api_router.include_router(eventos.router)
api_router.include_router(realtime.router)
app.include_router(api_router)
