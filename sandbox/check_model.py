"""Real CPU inference smoke test. Standard library only; no model/provider SDK.

Starts and stops its own server on a free loopback port. Tests transport and a
forced named tool call, not autonomous tool-choice quality or the future agent.
"""

import argparse
import json
import resource
import socket
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

from run_model import ROOT, server_command, stop_process


def post(base_url: str, body: dict, *, stream: bool = False):
    request = urllib.request.Request(
        f"{base_url}/v1/chat/completions",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=180) as response:
        if not stream:
            return json.load(response)
        chunks = []
        for line in response:
            if not line.startswith(b"data: "):
                continue
            data = line[6:].strip()
            if data == b"[DONE]":
                break
            event = json.loads(data)
            choices = event.get("choices", [])
            if choices:
                chunks.append(choices[0].get("delta", {}).get("content") or "")
        return "".join(chunks)


def check(output: Path, *, with_agent: bool = False) -> dict:
    output.mkdir(parents=True, exist_ok=True)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    base_url = f"http://127.0.0.1:{port}"
    started = time.monotonic()
    with (output / "model.log").open("w") as log:
        process = subprocess.Popen(
            server_command(port),
            cwd=ROOT,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        try:
            deadline = time.monotonic() + 120
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    raise RuntimeError(f"Model server exited. Inspect {output / 'model.log'}")
                try:
                    with urllib.request.urlopen(f"{base_url}/health", timeout=1) as response:
                        if response.status == 200:
                            break
                except (urllib.error.URLError, TimeoutError):
                    time.sleep(0.2)
            else:
                raise TimeoutError("CPU model did not become healthy within 120 seconds")
            common = {"model": "davinci-local", "temperature": 0, "max_tokens": 128}
            text = post(
                base_url,
                {
                    **common,
                    "messages": [{"role": "user", "content": "Reply with the word READY."}],
                },
            )
            answer = text["choices"][0]["message"]["content"]
            assert answer and "READY" in answer.upper(), f"Unexpected model response: {answer!r}"
            streaming = post(
                base_url,
                {
                    **common,
                    "stream": True,
                    "messages": [{"role": "user", "content": "Reply with the word READY."}],
                },
                stream=True,
            )
            assert streaming.strip(), "No streaming text received"
            messages = [{"role": "user", "content": "Use add_numbers to add 2 and 3."}]
            tools = [
                {
                    "type": "function",
                    "function": {
                        "name": "add_numbers",
                        "description": "Add two integers.",
                        "parameters": {
                            "type": "object",
                            "properties": {
                                "a": {"type": "integer"},
                                "b": {"type": "integer"},
                            },
                            "required": ["a", "b"],
                            "additionalProperties": False,
                        },
                    },
                }
            ]
            result = post(
                base_url,
                {
                    **common,
                    "messages": messages,
                    "tools": tools,
                    "tool_choice": {"type": "function", "function": {"name": "add_numbers"}},
                },
            )
            message = result["choices"][0]["message"]
            call = message["tool_calls"][0]
            assert call["function"]["name"] == "add_numbers"
            arguments = json.loads(call["function"]["arguments"])
            assert arguments == {"a": 2, "b": 3}, arguments
            tool_result = arguments["a"] + arguments["b"]
            messages.extend(
                [message, {"role": "tool", "tool_call_id": call["id"], "content": str(tool_result)}]
            )
            final = post(
                base_url, {**common, "messages": messages, "tools": tools, "tool_choice": "none"}
            )
            final_text = final["choices"][0]["message"]["content"]
            assert final_text and "5" in final_text, final_text
            if with_agent:
                from pydantic_ai import Agent
                from pydantic_ai.models.openai import OpenAIChatModel
                from pydantic_ai.providers.openai import OpenAIProvider

                provider = OpenAIProvider(base_url=f"{base_url}/v1", api_key="local-only")
                agent = Agent(OpenAIChatModel("davinci-local", provider=provider))
                reply = agent.run_sync(
                    "Reply with the word READY.",
                    model_settings={"temperature": 0, "max_tokens": 64, "timeout": 120},
                )
                assert "READY" in reply.output.upper(), reply.output
            report = {
                "status": "passed",
                "model": "Qwen3-0.6B-Q4_K_M",
                "gpu_layers": 0,
                "context_tokens": 2048,
                "threads": 2,
                "checks": [
                    "health",
                    "text inference",
                    "SSE streaming",
                    "forced named tool call",
                    "tool-result continuation",
                ],
                "seconds": round(time.monotonic() - started, 2),
                "pydantic_ai_smoke": with_agent,
                "limitation": "Not a test of autonomous tool choice or the future app agent.",
            }
        finally:
            stop_process(process)
    report["server_peak_rss_mib"] = round(
        resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / 1024, 1
    )
    (output / "model-check.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=ROOT / "test-results/local-model")
    parser.add_argument("--with-agent", action="store_true", help="Also test the Pydantic AI SDK")
    args = parser.parse_args()
    check(args.output, with_agent=args.with_agent)
