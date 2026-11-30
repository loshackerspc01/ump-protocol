"""Durably drain the outbox and retry failed publication without losing its identity."""

import asyncio
from datetime import timedelta
import logging
from pathlib import Path
from random import uniform

from nats.errors import Error as NATSError
import psycopg

from services.common import connect, json_bytes
from .transport import JetStreamTransport
from .wire import now

log = logging.getLogger(__name__)


async def dispatch(transport) -> bool:
    with connect("ump_dispatcher") as db:
        row = db.execute("""
            SELECT sequence, message_id, subject, body, failures FROM distributed.outbox
            WHERE sent_at IS NULL AND retry_at <= now() ORDER BY sequence LIMIT 1 FOR UPDATE SKIP LOCKED
        """).fetchone()
        if row is None:
            return False
        try:
            await transport.publish(row["subject"], json_bytes(row["body"]), message_id=str(row["message_id"]), timeout=1)
        except (NATSError, OSError, asyncio.TimeoutError):
            delay = min(10, 0.25 * 2 ** min(row["failures"], 6))
            db.execute("""
                UPDATE distributed.outbox SET failures = failures + 1, retry_at = %s WHERE sequence = %s
            """, (now() + timedelta(seconds=uniform(delay / 2, delay)), row["sequence"]))
        else:
            db.execute("UPDATE distributed.outbox SET sent_at = now() WHERE sequence = %s", (row["sequence"],))
    return True


async def run():
    transport = JetStreamTransport("dispatcher")
    await transport.connect()
    try:
        while True:
            try:
                active = await dispatch(transport) if transport.connected else False
                if transport.connected:
                    Path("/tmp/dispatcher-ready").touch()
            except psycopg.OperationalError:
                log.warning("Outbox waiting for database")
                active = False
            if not active:
                await asyncio.sleep(0.2)
    finally:
        await transport.disconnect()


if __name__ == "__main__":
    asyncio.run(run())
