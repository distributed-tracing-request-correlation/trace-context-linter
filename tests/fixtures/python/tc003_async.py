"""Fire-and-forget async work."""

import asyncio


async def audit(event):
    await asyncio.sleep(0)


async def handle_request(event):
    asyncio.create_task(audit(event))
    pending = asyncio.ensure_future(audit(event))
    loop = asyncio.get_running_loop()
    loop.run_in_executor(None, print, "done")
    return "ok"
