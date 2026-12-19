import asyncio
import hashlib
import os
import re
import shutil
import signal
import socket
import subprocess
import tempfile
from pathlib import Path

import httpx

from .provider import MANAGED_MODEL_PREFIX

HOST = "127.0.0.1"
STARTER_MODEL = "qwen2.5-1.5b-instruct-q4_k_m.gguf"
STARTER_URL = (
    "https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/resolve/dd26da440ef0330c47919d1ecae0966d24022222/"
    + STARTER_MODEL
)
STARTER_SIZE = 1_117_320_736
STARTER_SHA256 = "6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e"
MODEL_FILENAME = re.compile(r"[\w][\w .+-]{0,174}\.gguf", re.IGNORECASE)


class LocalLLMError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def _free_port(preferred: int = 8089) -> int:
    with socket.socket() as listener:
        # Windows otherwise allows binding some in-use addresses.
        if os.name == "nt":
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            listener.bind((HOST, preferred))
        except OSError:
            listener.bind((HOST, 0))
        return listener.getsockname()[1]


class LocalLLM:
    def __init__(self, data: Path):
        self.data = data
        self.models_dir = data / "models"
        self.process: subprocess.Popen | None = None
        self.active_model: str | None = None
        self.port: int | None = None
        self.preferred_port = 8089
        self.state = "stopped"
        self.error: str | None = None
        self.start_task: asyncio.Task | None = None
        self.download_task: asyncio.Task | None = None
        self.download = {
            "state": "idle", "model": STARTER_MODEL, "downloaded_bytes": 0,
            "total_bytes": None, "error": None,
        }
        self.lock = asyncio.Lock()

    def binary(self) -> Path | None:
        name = "llama-server.exe" if os.name == "nt" else "llama-server"
        bundled = self.data / "bin" / name
        if bundled.is_file() and os.access(bundled, os.X_OK):
            return bundled
        found = shutil.which(name)
        return Path(found).resolve() if found else None

    def model_path(self, name: str) -> Path:
        is_reserved = getattr(os.path, "isreserved", None)
        if not MODEL_FILENAME.fullmatch(name) or (is_reserved and is_reserved(name)):
            raise LocalLLMError(422, "Choose a GGUF filename from data/models.")
        model = self.models_dir / name
        if model.is_symlink() or model.resolve().parent != self.models_dir.resolve():
            raise LocalLLMError(422, "The model must be a file inside data/models.")
        return model

    def _models(self) -> list[str]:
        if not self.models_dir.is_dir():
            return []
        models = []
        for path in self.models_dir.iterdir():
            try:
                if self.model_path(path.name).is_file():
                    models.append(path.name)
            except LocalLLMError:
                continue
        return sorted(models, key=str.casefold)

    def status(self) -> dict:
        if self.state == "running" and self.process.poll() is not None:
            self.error = f"llama-server exited with code {self.process.returncode}. See data/llama-server.log."
            self._clear_process()
        binary = self.binary()
        return {
            "binary_available": binary is not None,
            "models": self._models(),
            "state": self.state,
            "active_model": self.active_model,
            "model_id": MANAGED_MODEL_PREFIX + self.active_model if self.active_model else None,
            "port": self.port,
            "pid": self.process.pid if self.process and self.process.poll() is None else None,
            "error": self.error,
        }

    def _clear_process(self):
        self.process = None
        self.active_model = None
        self.port = None
        self.state = "stopped"

    async def start(self, name: str) -> dict:
        async with self.lock:
            status = self.status()
            if status["state"] != "stopped":
                if self.active_model != name:
                    raise LocalLLMError(409, "Stop the current model before starting another.")
                if self.state == "running":
                    return status
            else:
                model = self.model_path(name)
                if not model.is_file():
                    raise LocalLLMError(404, "The selected GGUF model is not installed.")
                binary = self.binary()
                if binary is None:
                    raise LocalLLMError(503, "llama-server was not found on PATH or in data/bin.")
                self.error = None
                self.active_model = name
                self.state = "starting"
                self.start_task = asyncio.create_task(self._launch(binary, model))
            task = self.start_task
        try:
            # The process belongs to the app even if the HTTP client disconnects.
            await asyncio.shield(task)
        except asyncio.CancelledError:
            if not task.cancelled():
                raise
            raise LocalLLMError(409, "Model startup was stopped.") from None
        status = self.status()
        if status["state"] != "running":
            raise LocalLLMError(502, status["error"] or "llama-server did not start.")
        return status

    async def _launch(self, binary: Path, model: Path):
        try:
            self.data.mkdir(parents=True, exist_ok=True)
            # Keep external llama.cpp configuration from changing the local server.
            env = {key: value for key, value in os.environ.items()
                   if not key.startswith("LLAMA_ARG_") and key != "LLAMA_API_KEY"}
            flags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
            for gpu_layers in (99, 0):
                self.port = _free_port(self.preferred_port)
                args = [
                    str(binary), "--host", HOST, "--port", str(self.port), "-m", str(model),
                    "--alias", MANAGED_MODEL_PREFIX + model.name, "-c", "4096", "-np", "1",
                    "-ngl", str(gpu_layers),
                ]
                with (self.data / "llama-server.log").open("ab") as log:
                    self.process = subprocess.Popen(
                        args, cwd=binary.parent, env=env, creationflags=flags,
                        stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                    )
                if await self._wait_for_health():
                    self.state = "running"
                    self.preferred_port = self.port
                    return
                await self._terminate()
            self.error = "llama-server could not load the model with GPU or CPU settings. See data/llama-server.log."
        except OSError:
            self.error = "Could not launch llama-server. Check the executable and data/llama-server.log."
        if self.process:
            await self._terminate()
        self._clear_process()

    async def _wait_for_health(self) -> bool:
        deadline = asyncio.get_running_loop().time() + 90
        async with httpx.AsyncClient(timeout=1, trust_env=False) as client:
            while self.process.poll() is None and asyncio.get_running_loop().time() < deadline:
                try:
                    response = await client.get(f"http://{HOST}:{self.port}/health")
                    if response.is_success and response.json().get("status") == "ok":
                        models = await client.get(f"http://{HOST}:{self.port}/v1/models")
                        if models.is_success and any(
                            item.get("id") == MANAGED_MODEL_PREFIX + self.active_model
                            for item in models.json().get("data", [])
                        ) and self.process.poll() is None:
                            return True
                except (httpx.RequestError, ValueError, AttributeError, TypeError):
                    pass
                await asyncio.sleep(0.25)
        return False

    async def _terminate(self):
        process = self.process
        if process is None or process.poll() is not None:
            return
        try:
            if os.name == "nt":
                process.send_signal(signal.CTRL_BREAK_EVENT)
            else:
                process.terminate()
        except OSError:
            if process.poll() is None:
                process.terminate()
        try:
            await asyncio.to_thread(process.wait, 5)
        except subprocess.TimeoutExpired:
            process.kill()
            await asyncio.to_thread(process.wait)

    async def stop(self) -> dict:
        async with self.lock:
            if self.start_task and not self.start_task.done():
                self.start_task.cancel()
                await asyncio.gather(self.start_task, return_exceptions=True)
            await self._terminate()
            self._clear_process()
            self.error = None
            return self.status()

    async def start_download(self) -> dict:
        async with self.lock:
            if self.download_task and not self.download_task.done():
                return dict(self.download)
            model = self.model_path(STARTER_MODEL)
            if model.is_file():
                size = model.stat().st_size
                self.download.update(state="complete", downloaded_bytes=size, total_bytes=size, error=None)
            else:
                self.download.update(state="downloading", downloaded_bytes=0, total_bytes=None, error=None)
                self.download_task = asyncio.create_task(self._download_model(model))
            return dict(self.download)

    async def _download_model(self, model: Path):
        temporary = None
        try:
            self.models_dir.mkdir(parents=True, exist_ok=True)
            checksum = hashlib.sha256()
            async with httpx.AsyncClient(follow_redirects=True, timeout=30) as client:
                async with client.stream("GET", STARTER_URL, headers={"Accept-Encoding": "identity"}) as response:
                    response.raise_for_status()
                    self.download["total_bytes"] = STARTER_SIZE
                    with tempfile.NamedTemporaryFile(dir=self.models_dir, suffix=".part", delete=False) as file:
                        temporary = Path(file.name)
                        async for chunk in response.aiter_bytes(1024 * 1024):
                            downloaded = self.download["downloaded_bytes"] + len(chunk)
                            if downloaded > STARTER_SIZE:
                                raise ValueError("The starter model exceeded its expected size.")
                            file.write(chunk)
                            checksum.update(chunk)
                            self.download["downloaded_bytes"] = downloaded
            if self.download["downloaded_bytes"] != STARTER_SIZE or checksum.hexdigest() != STARTER_SHA256:
                raise ValueError("The starter model checksum did not match.")
            if not model.exists() and not model.is_symlink():
                temporary.replace(model)
            self.download.update(state="complete", total_bytes=self.download["downloaded_bytes"])
        except (httpx.HTTPError, OSError, ValueError):
            self.download.update(state="error", error="Could not download or verify the starter model. Check your connection and disk space, then retry.")
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    async def close(self):
        if self.download_task and not self.download_task.done():
            self.download_task.cancel()
            await asyncio.gather(self.download_task, return_exceptions=True)
        await self.stop()

