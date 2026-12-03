"""Servidor de teste local com banco em memória (sem MongoDB)."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from mongomock_motor import AsyncMongoMockClient
import database
d = AsyncMongoMockClient()["t"]
database.configurar(d)
import uvicorn, server
uvicorn.run(server.app, host="127.0.0.1", port=8000, log_level="warning")
