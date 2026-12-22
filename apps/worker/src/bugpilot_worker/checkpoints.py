"""Checkpoints of the agent in PostgreSQL."""
import asyncio

from langgraph.checkpoint.postgres import PostgresSaver


class ThreadedSaver(PostgresSaver):
    """Saves from a thread. The async saver needs another event loop on Windows than the browser does,
    and one run cannot have both."""

    async def aget_tuple(self, config):
        return await asyncio.to_thread(self.get_tuple, config)

    async def alist(self, config, *, filter=None, before=None, limit=None):
        for item in await asyncio.to_thread(
                lambda: list(self.list(config, filter=filter, before=before, limit=limit))):
            yield item

    async def aput(self, config, checkpoint, metadata, new_versions):
        return await asyncio.to_thread(self.put, config, checkpoint, metadata, new_versions)

    async def aput_writes(self, config, writes, task_id, task_path=""):
        await asyncio.to_thread(self.put_writes, config, writes, task_id, task_path)
