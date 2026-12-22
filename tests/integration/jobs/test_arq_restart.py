"""On real Redis (M6_REDIS_URL): the connection goes away under a running Arq worker, comes
back, and the worker picks jobs up again. A small TCP proxy in front of Redis is what fails."""

import asyncio
import signal
import threading
import time
import uuid
from urllib.parse import urlsplit

from arq.worker import Worker, func
from pydantic import SecretStr

from app.adapters.queue.arq_queue import ArqQueue
from app.config.queue_settings import RedisSettings
from app.config.settings import AppSettings
from app.workers import restart
from app.workers.worker import worker_kwargs
from tests.contract.ports_env import needs_redis, scratch_url

pytestmark = needs_redis


class Proxy:
    """A TCP proxy on its own loop and thread; `down()` drops and refuses every connection."""

    def __init__(self, host: str, port: int) -> None:
        self._target = (host, port)
        self._writers: list[asyncio.StreamWriter] = []
        self.loop = asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_forever, daemon=True).start()
        self.port = 0
        self.up()

    def _call(self, coro):
        return asyncio.run_coroutine_threadsafe(coro, self.loop).result(10)

    def up(self) -> None:
        self._call(self._listen())

    def down(self) -> None:
        self._call(self._drop())

    async def _listen(self) -> None:
        self._server = await asyncio.start_server(self._pipe, "127.0.0.1", self.port)
        self.port = self._server.sockets[0].getsockname()[1]

    async def _drop(self) -> None:
        self._server.close()
        for writer in self._writers:
            writer.close()
        self._writers.clear()

    async def _pipe(self, reader, writer) -> None:
        up_reader, up_writer = await asyncio.open_connection(*self._target)
        self._writers += [writer, up_writer]

        async def copy(src, dst) -> None:
            try:
                while data := await src.read(65536):
                    dst.write(data)
                    await dst.drain()
            except OSError:
                pass
            finally:
                dst.close()

        await asyncio.gather(copy(reader, up_writer), copy(up_reader, writer))


def test_a_lost_redis_does_not_stop_the_worker_for_good(monkeypatch):
    url = scratch_url()
    parts = urlsplit(url.get_secret_value())
    proxy = Proxy(parts.hostname or "127.0.0.1", parts.port or 6379)
    name = f"m6restart:{uuid.uuid4().hex[:8]}"
    ran: list[str] = []
    workers: list[Worker] = []
    failures: list[BaseException] = []

    async def generate(ctx, job_id: str, enqueue_seq: int) -> None:
        ran.append(job_id)

    class Recorded(Worker):
        def __init__(self, **kwargs) -> None:
            super().__init__(**kwargs)
            workers.append(self)

    monkeypatch.setattr(restart, "Worker", Recorded)
    through = SecretStr(f"redis://127.0.0.1:{proxy.port}{parts.path}")
    settings = AppSettings(_env_file=None, env="test", redis=RedisSettings(url=through))

    def run_once() -> None:
        kw = worker_kwargs(settings, queue_name=name)
        kw.update(functions=[func(generate, name="generate")], poll_delay=0.05, cron_jobs=[])
        restart.run_worker(kw)

    def enqueue(job_id: str) -> None:
        async def go() -> None:
            queue = ArqQueue(url, queue_name=name)  # past the proxy: only the worker is cut off
            await queue.enqueue("generate", job_id, enqueue_seq=1)
            await queue.aclose()

        asyncio.run(go())

    def until(predicate) -> None:
        deadline = time.monotonic() + 20
        while not predicate():
            assert time.monotonic() < deadline, "timed out"
            time.sleep(0.05)

    def story() -> None:
        try:
            enqueue("before")
            until(lambda: ran == ["before"])
            proxy.down()
            enqueue("during")
            time.sleep(1.5)
            assert ran == ["before"]
            proxy.up()
            until(lambda: ran == ["before", "during"])
        except BaseException as exc:  # noqa: BLE001 - raised again on the test's thread
            failures.append(exc)
        finally:
            last = workers[-1]
            last.loop.call_soon_threadsafe(last.handle_sig, signal.SIGTERM)

    side = threading.Thread(target=story)
    side.start()
    restart.keep_running(run_once)  # on the main thread, as in production; ends with the signal
    side.join()
    proxy.down()
    assert failures == []
    assert len(workers) >= 2
