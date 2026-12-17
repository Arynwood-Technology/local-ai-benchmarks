#!/usr/bin/env python3
r"""PDF to text for a local knowledge base: IBM's Granite Docling V2 against pdftotext, on an RTX 3060.

A knowledge base is only as good as the text it gets out of a PDF. This measures that on PDFs whose
exact content we know: our own documentation and benchmark pages, printed to PDF by Chrome from
Markdown (--make-corpus), one of them in two columns. The truth file records every heading,
paragraph, list item, table row and code line.

Scores per document and method:
  words         share of the true words present in the output (order ignored)
  order         similarity of the output's word sequence to the true one (difflib ratio); low when
                columns or table cells come out interleaved
  headings      headings found as a line of their own
  table rows    rows whose cells all appear, in order, on one line
  code lines    code lines found exactly (spaces collapsed)
  s/page        seconds per page, model already loaded; peak VRAM from torch

Methods: pdftotext (poppler, reading order) and pdftotext -layout (poppler's layout mode, which
keeps table columns apart), and Granite Docling V2 500M and 2B through Transformers in BF16, one
page image at 144 dpi per call, DocLang converted to Markdown with docling-core.

Needs (we used Python 3.11): torch, torchvision, transformers>=5.23, pillow, docling-core, markdown;
poppler-utils (pdftotext, pdftoppm); Google Chrome or Chromium for --make-corpus.

    python3 doc_conversion.py --make-corpus
    python3 doc_conversion.py pdftotext pdftotext-layout ibm-granite/granite-docling-v2-500m \
        ibm-granite/granite-docling-v2-2b --csv results/my-doc-conversion.csv
"""
import argparse
import csv
import datetime
import difflib
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections import Counter
from html.parser import HTMLParser

# Transformers 5.x downloads and runs compiled "hub kernels" from Hugging Face repositories when the
# kernels package is installed. We run its own PyTorch code instead: same answers, nothing fetched.
os.environ.setdefault('USE_HUB_KERNELS', 'NO')

HERE = os.path.dirname(os.path.abspath(__file__))
CORPUS = os.path.join(HERE, 'fixtures', 'docs')
GITHUB = os.path.expanduser('~/GitHub')
# (name, repository-relative source, characters kept, columns). Our own documents only, so the PDFs
# can be published with this repository.
SOURCES = [
    ('benchmark-tables', 'local-ai-benchmarks/README.md', 9000, 1),
    ('install-guide', 'arynwood-mcp/docs/installation.md', 9000, 1),
    ('troubleshooting', 'arynwood-mcp/docs/troubleshooting.md', 9000, 1),
    ('tool-calling-report', 'local-ai-benchmarks/TOOL-CALLING.md', 9000, 1),
    ('features-two-column', 'arynwood-mcp/docs/features.md', 9000, 2),
]
CSS = """
body { font-family: 'DejaVu Serif', Georgia, serif; font-size: 10.5pt; line-height: 1.35; margin: 0; color: #111; }
h1 { font-size: 20pt; } h2 { font-size: 15pt; } h3 { font-size: 12pt; }
table { border-collapse: collapse; margin: 8pt 0; font-size: 9pt; } td, th { border: 1px solid #888; padding: 3pt 5pt; }
pre { font-family: 'DejaVu Sans Mono', monospace; font-size: 8.5pt; background: #f3f3f3; padding: 6pt; white-space: pre-wrap; }
code { font-family: 'DejaVu Sans Mono', monospace; font-size: 9pt; }
.cols { column-count: 2; column-gap: 18pt; }
@page { size: A4; margin: 18mm; }
"""


# ── the corpus ──────────────────────────────────────────────────────────────────────

class _Truth(HTMLParser):
    """Collect headings, paragraphs, list items, table rows and code lines from rendered Markdown."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocks, self.stack, self.buf, self.row = [], [], [], None

    def handle_starttag(self, tag, attrs):
        if tag in ('h1', 'h2', 'h3', 'h4', 'p', 'li', 'pre'):
            self.stack.append(tag)
            self.buf = []
        elif tag == 'tr':
            self.row = []
        elif tag in ('td', 'th'):
            self.buf = []

    def handle_endtag(self, tag):
        text = ''.join(self.buf)
        if tag in ('td', 'th') and self.row is not None:
            self.row.append(' '.join(text.split()))
        elif tag == 'tr' and self.row is not None:
            self.blocks.append({'type': 'row', 'cells': [c for c in self.row if c]})
            self.row = None
        elif self.stack and tag == self.stack[-1]:
            self.stack.pop()
            if tag == 'pre':
                self.blocks += [{'type': 'code', 'text': ln} for ln in text.splitlines() if ln.strip()]
            elif text.strip():
                kind = 'heading' if tag.startswith('h') else 'list' if tag == 'li' else 'para'
                self.blocks.append({'type': kind, 'text': ' '.join(text.split())})
            self.buf = []

    def handle_data(self, data):
        self.buf.append(data)


def make_corpus(chrome):
    import markdown

    os.makedirs(CORPUS, exist_ok=True)
    for name, rel, keep, columns in SOURCES:
        md = open(os.path.join(GITHUB, rel), encoding='utf-8').read()
        md = re.sub(r'!\[[^\]]*\]\([^)]*\)', '', md)              # images
        md = md[:keep].rsplit('\n\n', 1)[0]                       # whole paragraphs only
        body = markdown.markdown(md, extensions=['tables', 'fenced_code'])
        body = re.sub(r'<a [^>]*>(.*?)</a>', r'\1', body, flags=re.S)  # links print as their text
        page = (f"<!doctype html><html><head><meta charset='utf-8'><style>{CSS}</style></head>"
                f"<body><div class='{'cols' if columns == 2 else ''}'>{body}</div></body></html>")
        truth = _Truth()
        truth.feed(page)
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, 'page.html')
            open(src, 'w', encoding='utf-8').write(page)
            pdf = os.path.join(CORPUS, f'{name}.pdf')
            subprocess.run([chrome, '--headless', '--disable-gpu', '--no-pdf-header-footer',
                            f'--print-to-pdf={pdf}', f'file://{src}'], check=True, capture_output=True)
        pages = int(re.search(r'Pages:\s+(\d+)', subprocess.run(['pdfinfo', pdf], capture_output=True,
                                                                text=True).stdout).group(1))
        json.dump({'source': f'github:{rel}', 'columns': columns, 'pages': pages, 'blocks': truth.blocks},
                  open(os.path.join(CORPUS, f'{name}.truth.json'), 'w'), indent=1, ensure_ascii=False)
        print(f'{name}: {pages} pages, {len(truth.blocks)} blocks')


# ── scoring ─────────────────────────────────────────────────────────────────────────

def norm(text):
    """One line of text as the scores compare it, the same for the source and every output: entities
    decoded, Markdown escapes, emphasis, heading marks and table pipes removed, quotes, dashes and
    ellipses written plainly, spaces collapsed, lower case."""
    text = html.unescape(text)
    text = re.sub(r'\\([\\`*_{}\[\]()#+\-.!|<>~])', r'\1', text)
    text = re.sub(r'^\s*#+\s*', '', text)
    text = re.sub(r'[*_`|]', ' ', text)
    for a, b in (('’', "'"), ('‘', "'"), ('“', '"'), ('”', '"'), ('…', '...'), ('—', '-'), ('–', '-')):
        text = text.replace(a, b)
    return ' '.join(text.split()).lower()


def words(text):
    return re.findall(r"[a-z0-9][a-z0-9'._/-]*[a-z0-9]|[a-z0-9]", norm(text))


def score(output, truth):
    blocks = truth['blocks']
    tw = words(' '.join(b.get('text') or ' '.join(b['cells']) for b in blocks))
    ow = [w for ln in output.splitlines() for w in words(ln)]
    have = Counter(ow)
    found = sum(min(n, have[w]) for w, n in Counter(tw).items())
    order = difflib.SequenceMatcher(None, tw, ow, autojunk=False).ratio() if ow else 0.0
    lines = [x for x in (norm(ln) for ln in output.splitlines()) if x]
    # A heading counts if it is a line of its own, or two or three consecutive lines (a long heading wraps).
    spans = set(lines) | {' '.join(lines[i:i + k]) for k in (2, 3) for i in range(len(lines))}
    heads = [norm(b['text']) for b in blocks if b['type'] == 'heading']
    head_ok = sum(1 for h in heads if h in spans)

    def row_found(cells):
        pattern = r'.*?'.join(re.escape(norm(c)) for c in cells)
        return any(re.search(pattern, ln) for ln in lines)
    rows = [b['cells'] for b in blocks if b['type'] == 'row' and b['cells']]
    rows_ok = sum(1 for r in rows if row_found(r))
    # A code line counts if it appears in order; a long one may wrap onto the next line.
    flowing = ' '.join(lines)
    code = [norm(b['text']) for b in blocks if b['type'] == 'code']
    code_ok = sum(1 for c in code if c in flowing)
    return {'words': round(found / len(tw), 4) if tw else '', 'order': round(order, 4),
            'headings': f'{head_ok}/{len(heads)}', 'table_rows': f'{rows_ok}/{len(rows)}',
            'code_lines': f'{code_ok}/{len(code)}'}


def rescore(csv_path, outputs):
    """Score saved conversions again (after a change to the scoring) without converting again."""
    rows = list(csv.DictReader(open(csv_path, newline='')))
    for r in rows:
        text = open(os.path.join(outputs, f"{r['method'].split('/')[-1]}__{r['document']}.md")).read()
        r.update(score(text, json.load(open(os.path.join(CORPUS, f"{r['document']}.truth.json")))))
    with open(csv_path, 'w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    for r in rows:
        print(f"{r['method'].split('/')[-1]:26} {r['document']:22} words {float(r['words']):.3f}  order {float(r['order']):.3f}  "
              f"headings {r['headings']:>6}  rows {r['table_rows']:>6}  code {r['code_lines']:>6}  {r['s_per_page']:>6} s/page")


# ── methods ─────────────────────────────────────────────────────────────────────────

def pdftotext(pdf, layout):
    args = ['pdftotext', '-enc', 'UTF-8'] + (['-layout'] if layout else []) + [pdf, '-']
    started = time.monotonic()
    out = subprocess.run(args, capture_output=True, check=True).stdout.decode('utf-8', errors='replace')
    return out, time.monotonic() - started, ''


class Docling:
    def __init__(self, model_id, dpi=144):
        import torch
        from transformers import AutoModelForImageTextToText, AutoProcessor

        self.torch, self.dpi = torch, dpi
        started = time.monotonic()
        self.processor = AutoProcessor.from_pretrained(model_id)
        self.model = AutoModelForImageTextToText.from_pretrained(model_id, dtype=torch.bfloat16, device_map='cuda')
        self.load_seconds = time.monotonic() - started

    def page_markdown(self, image):
        from docling_core.transforms.deserializer.doclang import DocLangDocDeserializer

        torch = self.torch
        messages = [{'role': 'user', 'content': [{'type': 'image', 'image': image}, {'type': 'text', 'text': '<doclang>'}]}]
        inputs = self.processor.apply_chat_template(messages, add_generation_prompt=True, tokenize=True,
                                                    return_dict=True, return_tensors='pt').to(self.model.device, dtype=torch.bfloat16)
        with torch.no_grad():
            output = self.model.generate(**inputs, max_new_tokens=8192, do_sample=False)
        doclang = self.processor.decode(output[0, inputs['input_ids'].shape[1]:], skip_special_tokens=False)
        doclang = doclang.removesuffix(self.processor.tokenizer.eos_token)
        try:
            return DocLangDocDeserializer().deserialize_str(doclang).export_to_markdown(), ''
        except Exception as exc:  # a page whose DocLang doesn't parse still counts, as nothing
            return '', f'{type(exc).__name__}: {str(exc)[:120]}'

    def convert(self, pdf):
        from PIL import Image

        torch = self.torch
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(['pdftoppm', '-r', str(self.dpi), '-png', pdf, os.path.join(tmp, 'p')], check=True)
            pages = sorted(f for f in os.listdir(tmp) if f.endswith('.png'))
            texts, errors = [], []
            torch.cuda.synchronize()
            started = time.monotonic()
            for f in pages:
                md, err = self.page_markdown(Image.open(os.path.join(tmp, f)).convert('RGB'))
                texts.append(md)
                if err:
                    errors.append(f'{f}: {err}')
            torch.cuda.synchronize()
            return '\n\n'.join(texts), time.monotonic() - started, '; '.join(errors)


def free_ollama(host='http://localhost:11434'):
    """Unload whatever Ollama holds, so the card is measured with nothing else on it."""
    import urllib.request
    try:
        loaded = json.loads(urllib.request.urlopen(host + '/api/ps', timeout=5).read()).get('models', [])
        for m in loaded:
            req = urllib.request.Request(host + '/api/generate', data=json.dumps({'model': m['name'], 'keep_alive': 0}).encode(),
                                         headers={'Content-Type': 'application/json'})
            urllib.request.urlopen(req, timeout=60).read()
    except OSError:
        pass


def main():
    ap = argparse.ArgumentParser(description='PDF-to-text quality and speed for a local knowledge base.')
    ap.add_argument('methods', nargs='*', help='pdftotext, pdftotext-layout, or a Docling model id')
    ap.add_argument('--make-corpus', action='store_true')
    ap.add_argument('--chrome', default=shutil.which('google-chrome') or shutil.which('chromium') or 'chromium')
    ap.add_argument('--csv')
    ap.add_argument('--save-outputs', help='write each conversion to this folder')
    ap.add_argument('--rescore', help='score the conversions saved in this folder again, updating --csv')
    args = ap.parse_args()
    if args.make_corpus:
        return make_corpus(args.chrome)
    if args.rescore:
        return rescore(args.csv, args.rescore)

    docs = sorted(f[:-4] for f in os.listdir(CORPUS) if f.endswith('.pdf'))
    fields = ['date', 'gpu', 'method', 'document', 'pages', 'columns', 'seconds', 's_per_page', 'peak_vram_gb',
              'load_seconds', 'words', 'order', 'headings', 'table_rows', 'code_lines', 'errors']
    out = open(args.csv, 'a', newline='') if args.csv else None
    writer = csv.DictWriter(out, fieldnames=fields) if out else None
    if out and out.tell() == 0:
        writer.writeheader()
    gpu = subprocess.run(['nvidia-smi', '--query-gpu=name', '--format=csv,noheader'], capture_output=True,
                         text=True).stdout.strip() if shutil.which('nvidia-smi') else ''
    try:
        for method in args.methods:
            engine, load_s = None, ''
            if method not in ('pdftotext', 'pdftotext-layout'):
                free_ollama()
                engine = Docling(method)
                load_s = round(engine.load_seconds, 1)
                engine.torch.cuda.reset_peak_memory_stats()
            for doc in docs:
                pdf = os.path.join(CORPUS, f'{doc}.pdf')
                truth = json.load(open(os.path.join(CORPUS, f'{doc}.truth.json')))
                if engine:
                    text, seconds, errors = engine.convert(pdf)
                else:
                    text, seconds, errors = pdftotext(pdf, method.endswith('layout'))
                if args.save_outputs:
                    os.makedirs(args.save_outputs, exist_ok=True)
                    open(os.path.join(args.save_outputs, f"{method.split('/')[-1]}__{doc}.md"), 'w').write(text)
                s = score(text, truth)
                row = {'date': datetime.date.today().isoformat(), 'gpu': gpu, 'method': method, 'document': doc,
                       'pages': truth['pages'], 'columns': truth['columns'], 'seconds': round(seconds, 2),
                       's_per_page': round(seconds / truth['pages'], 2), 'load_seconds': load_s,
                       'peak_vram_gb': round(engine.torch.cuda.max_memory_allocated() / 1e9, 2) if engine else '',
                       'errors': errors, **s}
                if writer:
                    writer.writerow(row)
                    out.flush()
                print(f"{method.split('/')[-1]:26} {doc:22} words {s['words']:.3f}  order {s['order']:.3f}  "
                      f"headings {s['headings']:>6}  rows {s['table_rows']:>6}  code {s['code_lines']:>6}  "
                      f"{row['s_per_page']:>6} s/page{'  ERR ' + errors[:60] if errors else ''}", flush=True)
            if engine:
                del engine
    finally:
        if out:
            out.close()


if __name__ == '__main__':
    sys.exit(main())
