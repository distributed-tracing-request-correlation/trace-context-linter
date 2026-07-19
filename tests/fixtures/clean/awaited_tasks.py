"""Every task is awaited before the enclosing span can end."""

import asyncio


async def audit(event):
    await asyncio.sleep(0)


async def handle_request(event):
    task = asyncio.create_task(audit(event))
    await task
    return "ok"
