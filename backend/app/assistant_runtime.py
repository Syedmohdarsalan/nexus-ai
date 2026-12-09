"""Start a local, offline llama.cpp worker for the NEXUS assistant."""
import argparse
import os
from pathlib import Path
import subprocess
import sys

from .assistant_local import MODEL_ALIAS


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    cache = Path(os.getenv("LOCALAPPDATA", Path.home() / ".local" / "share")) / "NexusAI" / "assistant"
    executable = "llama-server.exe" if sys.platform == "win32" else "llama-server"
    parser.add_argument("--server", type=Path, default=cache / "llama-b13033" / executable,
                        help="Path to the llama.cpp server executable")
    parser.add_argument("--weights", type=Path, default=cache / "qwen2.5-0.5b-instruct-q4_k_m.gguf",
                        help="Path to Qwen2.5-0.5B-Instruct GGUF model weights")
    args = parser.parse_args()
    if not args.server.is_file() or not args.weights.is_file():
        parser.error("Supply an installed llama.cpp executable and local GGUF weights using --server and --weights.")
    port = int(os.getenv("NEXUS_LLM_PORT", "18426"))
    if not 1 <= port <= 65535:
        parser.error("NEXUS_LLM_PORT must be between 1 and 65535.")
    command = [str(args.server.resolve()), "-m", str(args.weights.resolve()), "--alias", MODEL_ALIAS, "--host",
               "127.0.0.1", "--port", str(port), "-c", "2048", "-ngl", "0", "-t", "4", "-np", "1",
               "--offline", "--cache-ram", "0", "--log-disable"]
    return subprocess.call(command)


if __name__ == "__main__":
    raise SystemExit(main())
