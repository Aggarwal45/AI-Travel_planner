# The memory of the graph: after every step, LangGraph saves the state here.
# With DATABASE_URL in .env it is Postgres, so a trip survives a restart.
# Without it, the memory is gone when the program ends.

import asyncio
import sys
from contextlib import asynccontextmanager

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

from app import config


@asynccontextmanager
async def open_memory():
    if not config.DATABASE_URL:
        print("DATABASE_URL is empty, so this trip is forgotten when the program ends.")
        yield InMemorySaver()
        return

    async with AsyncPostgresSaver.from_conn_string(config.DATABASE_URL) as memory:
        await memory.setup()  # Creates the tables the first time. Later it changes nothing.
        yield memory


def run(coroutine):
    """Like asyncio.run, but also works with Postgres on Windows.

    The Postgres library cannot use the normal event loop of Windows.
    """
    loop = asyncio.SelectorEventLoop if sys.platform == "win32" else None
    return asyncio.run(coroutine, loop_factory=loop)
