#!/usr/bin/env python3
r"""Serve a Transformers decision model on /v1/systemone, quantized to fit a 12 GB card.

NVIDIA's Nemotron 3.5 Decision 8B ships as BF16 (about 17 GB) and NVFP4 (Blackwell GPUs only), and
`transformers serve` loads it in BF16. On an RTX 3060 12 GB it has to be loaded in 8-bit or 4-bit
with bitsandbytes, which this server does; the answers then differ a little from NVIDIA's own numbers.
It speaks the same /v1/systemone request and answer shapes as Ollama and llama-server, so
decision_routing.py and research_brief.py run against it unchanged.

The model's repository runs its own code (trust_remote_code). Read modeling_nemotron_decision.py,
decision_utils.py and decision_attention.py in the repository before you start it; at revision
cb83b36 they import only PyTorch, Transformers and the standard library.

Needs: torch, transformers>=5.23, accelerate, bitsandbytes (versions we used: DECISION.md).

decision_routing.py starts it with --serve, which measures the cold start and peak VRAM as it does
for llama-server:

    python3 decision_routing.py nemotron-3.5-decision-8b --host http://127.0.0.1:8090 --runs 3 --vram \
        --serve 'venv/bin/python systemone_server.py nvidia/NVIDIA-Nemotron-3.5-Decision-8B-BF16 --bits 8 --port 8090'
"""
import argparse
import json
import os
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock


# Transformers 5.x downloads and runs compiled "hub kernels" from Hugging Face repositories when the
# kernels package is installed. We run its own PyTorch code instead: same answers, nothing fetched.
os.environ.setdefault('USE_HUB_KERNELS', 'NO')

def load(model_id, bits, revision):
    import torch
    from transformers import BitsAndBytesConfig, pipeline

    quant = (BitsAndBytesConfig(load_in_8bit=True) if bits == 8 else
             BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type='nf4', bnb_4bit_compute_dtype=torch.bfloat16)
             if bits == 4 else None)
    kwargs = {'quantization_config': quant} if quant else {}
    started = time.monotonic()
    decide = pipeline('decision', model=model_id, revision=revision, trust_remote_code=True, device_map='cuda:0',
                      dtype=torch.bfloat16, model_kwargs=kwargs)
    decide.model.eval()
    print(f'loaded {model_id} ({bits}-bit) in {time.monotonic() - started:.1f} s, '
          f'{torch.cuda.memory_allocated() / 2**30:.2f} GiB allocated', flush=True)
    return decide


def versions():
    from importlib.metadata import version
    return ', '.join(f'{name} {version(name)}' for name in ('transformers', 'torch', 'bitsandbytes'))


def main():
    if '--version' in sys.argv:  # before loading anything; decision_routing.py --serve records this
        print(f'systemone_server.py ({versions()})')
        return 0
    ap = argparse.ArgumentParser(description='Serve a Transformers decision model on /v1/systemone.')
    ap.add_argument('model')
    ap.add_argument('--bits', type=int, choices=(4, 8, 16), default=8)
    ap.add_argument('--revision', default=None, help='pin a repository revision')
    ap.add_argument('--host', default='127.0.0.1')
    ap.add_argument('--port', type=int, default=8090)
    args = ap.parse_args()
    decide = load(args.model, args.bits, args.revision)
    quant_label = {8: 'bitsandbytes int8', 4: 'bitsandbytes nf4', 16: 'BF16'}[args.bits]
    lock = Lock()  # one decision at a time on one card

    class Handler(BaseHTTPRequestHandler):
        def _send(self, code, body):
            data = json.dumps(body).encode()
            self.send_response(code)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):  # llama-server's names, so decision_routing.py --serve can start and read it
            if self.path == '/health':
                return self._send(200, {'status': 'ok'})
            if self.path == '/props':
                return self._send(200, {'model_ftype': quant_label})
            self._send(404, {'error': 'not found'})

        def do_POST(self):
            if self.path != '/v1/systemone':
                return self._send(404, {'error': 'not found'})
            try:
                request = json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0)))
                request.pop('model', None)
                with lock:
                    result = decide.model.system_one(**request, tokenizer=decide.tokenizer)
                self._send(200, result if isinstance(result, dict) and 'answers' in result else {'answers': result})
            except Exception as exc:  # report, keep serving
                self._send(400, {'error': f'{type(exc).__name__}: {exc}'})

        def log_message(self, *_):
            pass

    print(f'serving on http://{args.host}:{args.port}/v1/systemone', flush=True)
    ThreadingHTTPServer((args.host, args.port), Handler).serve_forever()


if __name__ == '__main__':
    sys.exit(main())
