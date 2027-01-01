"""Read task titles from stdin and submit them over a local Freefall WebSocket."""
import asyncio
import json
import sys

from websockets.asyncio.server import serve
from websockets.asyncio.client import connect

from freefall.config import Config
from freefall.server import Hub


async def submit(titles):
    hub = Hub(Config(provider="ollama:qwen2.5:3b", decider="local", stt="off"))
    async with serve(hub.websocket, "127.0.0.1", 0) as listener:
        port = listener.sockets[0].getsockname()[1]
        async with connect(f"ws://127.0.0.1:{port}/v1/session", proxy=None) as ws:
            async def send(kind, **fields):
                await ws.send(json.dumps(dict(type=kind, data=fields)))

            async def until(*kinds):
                async with asyncio.timeout(12):
                    while True:
                        event = json.loads(await ws.recv())
                        if event["type"] in kinds:
                            return event

            await send("session.create", platform="windows", mode="dry-run")
            print("Local WebSocket connected:", (await until("session.created"))["data"]["brain"])
            await until("computer.label.updated")
            session, = hub.sessions
            for limit in [80, None]:
                lines = []
                for i, title in enumerate(titles, 1):
                    if limit:
                        title = title.encode("utf-16-le")[:2 * limit].decode("utf-16-le", "surrogatepass")
                    lines.append(f"{i}. {title}")
                print("Import with 80 UTF-16 units per title" if limit else "Retry with complete issue titles")
                await send("input.text.append", text="\n".join(lines))
                reply = await until("error", "task.updated")
                print("  Server:", reply["data"].get("code",reply["type"]))
                tasks = await session.call("tasks")
                print("  Stored tasks:", len(tasks))
                for row in tasks:
                    print(f"  {row['state']:8s} {row['title'].split(' ',3)[2]}", row["title"].split(" ",3)[3][:46])
            await session.stop()


if __name__ == "__main__":
    asyncio.run(submit(json.load(sys.stdin)))
