#!/usr/bin/env python3
r"""Can a decision model judging relevance, paired with a small chat model writing the lines, do
the daily security brief better than one 8B model, on one 12 GB card?

Everything the brief does is the same as research_brief.py's pipeline on December 17, 2026: the
frozen fixture (fixtures/kev-2026-12-17.json), the example stack, the decision model's yes/no
question (research_brief.systemone_relevant), and the writer's prompt, retry and checker
(daily_brief.write_line: temperature 0, seed 42, 4,096-token context). Lines are written for the
19 advisories the stack file's patterns match, as they were for Hermes 3.

The run, in order, on one GPU:

  1. Baseline: GPU memory in use with no model loaded (the desktop's share).
  2. The decision model's server starts (--decision-serve) and answers all 50 advisories alone.
  3. For each writer: it's loaded beside the decision model at the same context, then each
     advisory goes to the decision model and, if the patterns match it, to the writer. Peak VRAM
     is measured with both loaded, not added up from separate runs.
  4. The decision server stops, and the control (--control, one chat model doing both jobs, as
     research_brief.py's pipeline does) runs alone.

nvidia-smi samples the card every 200 ms; once a second the processes on the card and the models
Ollama has loaded are recorded, so each phase has its own peak and a model something else loads
during a phase is caught (other_models_seen in the summary).

Needs Python 3.8+, Ollama, and bench.py, daily_brief.py and research_brief.py next to it; the
decision server needs what systemone_server.py needs. Standard library only.

    python3 brief_pair.py --decision-host http://127.0.0.1:8090 \
        --decision-serve 'venv/bin/python systemone_server.py nvidia/NVIDIA-Nemotron-3.5-Decision-8B-BF16 \
            --bits 4 --port 8090 --revision cb83b363e8cbef0b2345a5f656eee0c5fc820146' \
        --writers llama3.2:3b,phi4-mini:3.8b,gemma3:4b --control hermes3:8b \
        --csv my-pair.csv --summary my-pair-summary.csv

    python3 brief_pair.py --report my-pair-summary.csv --review my-meaning-review.csv

--writers hermes3:8b puts the control model beside the decision model the same way, to measure
whether the two fit together.
"""
import argparse
import csv
import datetime
import json
import os
import shlex
import statistics
import subprocess
import sys
import threading
import time
import urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import bench  # noqa: E402
import daily_brief as brief  # noqa: E402
import research_brief as rb  # noqa: E402

USABLE_GB = 11.6     # what this RTX 3060 12 GB has for models with the desktop running (SECURITY-BRIEF.md)
NEAR = (0.35, 0.65)  # probabilities a threshold policy would have to handle
NUM_CTX = 4096       # daily_brief.chat()'s context, which every writer and the control get


class GpuWatch:
    """Timestamped GPU memory (MiB) every 200 ms; once a second, memory per process and Ollama's loaded models."""

    def __init__(self, host):
        self.host, self.mem, self.apps, self.loaded, self.running = host, [], [], [], True
        self.proc = subprocess.Popen(['nvidia-smi', '--query-gpu=memory.used', '--format=csv,noheader,nounits',
                                      '-lms', '200'], stdout=subprocess.PIPE, text=True)
        threading.Thread(target=self._read, daemon=True).start()
        threading.Thread(target=self._poll, daemon=True).start()

    def _read(self):
        for line in self.proc.stdout:
            try:
                self.mem.append((time.monotonic(), int(line.split(',')[0])))
            except ValueError:
                pass

    def _poll(self):
        while self.running:
            now = time.monotonic()
            out = subprocess.run(['nvidia-smi', '--query-compute-apps=pid,used_memory', '--format=csv,noheader,nounits'],
                                 capture_output=True, text=True).stdout
            per = {}
            for line in out.strip().splitlines():
                try:
                    pid, mib = (x.strip() for x in line.split(','))
                    per[role(int(pid))] = per.get(role(int(pid)), 0) + int(mib)
                except ValueError:
                    pass
            self.apps.append((now, per))
            try:
                self.loaded.append((now, {m['name'] for m in bench.api(self.host, '/api/ps', timeout=5).get('models', [])}))
            except (urllib.error.URLError, OSError, ValueError):
                pass
            time.sleep(1)

    def peak(self, t0, t1):
        values = [m for t, m in self.mem if t0 <= t <= t1]
        return max(values) if values else None

    def level(self, seconds=2.0):
        """Median reading over the next few seconds."""
        t0 = time.monotonic()
        time.sleep(seconds)
        values = [m for t, m in self.mem if t >= t0]
        return int(statistics.median(values)) if values else None

    def process_peak(self, t0, t1, name):
        values = [per.get(name, 0) for t, per in self.apps if t0 <= t <= t1]
        return max(values) if values else None

    def models_seen(self, t0, t1):
        return set().union(*[names for t, names in self.loaded if t0 <= t <= t1] or [set()])

    def stop(self):
        self.running = False
        self.proc.terminate()
        self.proc.wait()


def role(pid):
    try:
        with open(f'/proc/{pid}/cmdline', 'rb') as f:
            cmd = f.read().replace(b'\0', b' ').decode(errors='replace')
    except OSError:
        return 'other'
    return 'decision' if 'systemone_server' in cmd else 'ollama' if 'ollama' in cmd else 'other'


class DecisionServer:
    """The --decision-serve command, ready once /health says ok. Its output goes to --serve-log."""

    def __init__(self, command, host, log):
        self.log = open(log, 'a')
        env = dict(os.environ, HF_HUB_OFFLINE='1')  # the weights are already downloaded; fetch nothing
        self.proc = subprocess.Popen(shlex.split(command), stdout=self.log, stderr=subprocess.STDOUT, env=env)
        for _ in range(2400):
            if self.proc.poll() is not None:
                sys.exit(f'the decision server exited with code {self.proc.returncode}; see {log}')
            try:
                if bench.api(host, '/health', timeout=2).get('status') == 'ok':
                    return
            except (urllib.error.URLError, OSError, ValueError):
                pass
            time.sleep(0.25)
        sys.exit('the decision server was not ready after 10 minutes')

    def stop(self):
        if self.proc.poll() is None:
            self.proc.terminate()
            self.proc.wait()
        self.log.close()


def unload_all(host):
    for m in bench.api(host, '/api/ps').get('models', []):
        bench.unload(host, m['name'])
    for _ in range(60):
        if not bench.api(host, '/api/ps').get('models'):
            return
        time.sleep(0.5)


def load(host, model):
    """Load a chat model at the brief's context. Returns (seconds, /api/ps entry)."""
    started = time.monotonic()
    bench.api(host, '/api/generate', {'model': model, 'prompt': '', 'stream': False, 'options': {'num_ctx': NUM_CTX}})
    seconds = time.monotonic() - started
    entry = next((m for m in bench.api(host, '/api/ps').get('models', []) if m['name'] == model), {})
    return seconds, entry


def model_facts(host, model):
    show = bench.api(host, '/api/show', {'model': model})
    tags = {m['name']: m for m in bench.api(host, '/api/tags').get('models', [])}
    details = show.get('details', {})
    return {'quantization': details.get('quantization_level', ''), 'parameters': details.get('parameter_size', ''),
            'model_id': tags.get(model, {}).get('digest', '')[:12],
            'download_gb': round(tags.get(model, {}).get('size', 0) / 1e9, 2)}


def tally(rows, decider_probabilities=False):
    if not rows:  # the writer never loaded
        return {}
    out = {'relevance_right': sum(r['said_relevant'] is r['label'] for r in rows),
           'costly_misses': sum(r['label'] and r['said_relevant'] is False for r in rows),
           'false_alarms': sum((not r['label']) and r['said_relevant'] is True for r in rows),
           'unanswered': sum(r['said_relevant'] is None for r in rows)}
    for g in ('stack', 'near_miss', 'unrelated'):
        out[f'right_{g}'] = sum(r['said_relevant'] is r['label'] for r in rows if r['group'] == g)
    if decider_probabilities:
        out['near_threshold'] = sum(NEAR[0] <= float(r['probability']) <= NEAR[1] for r in rows if r['probability'] != '')
    decide = [r['decide_seconds'] for r in rows]
    written = [r for r in rows if r.get('outcome')]
    out.update(median_decide_s=round(statistics.median(decide), 3), max_decide_s=round(max(decide), 3),
               decide_total_s=round(sum(decide), 2), lines=len(written))
    if written:
        for o in ('first', 'retry', 'fallback'):
            out[o] = sum(r['outcome'] == o for r in written)
        out['median_write_s'] = round(statistics.median(r['write_seconds'] for r in written), 2)
        out['write_total_s'] = round(sum(r['write_seconds'] for r in written), 2)
    out['warm_total_s'] = round(out['decide_total_s'] + out.get('write_total_s', 0), 2)
    return out


def run(args):
    fixture = json.load(open(args.fixture))
    stack = json.load(open(os.path.join(HERE, fixture['stack'])))
    items = fixture['items']
    hw = bench.hardware()
    version = bench.api(args.host, '/api/version').get('version', '')
    machine = {'date': datetime.date.today().isoformat(), 'gpu': hw['gpu'], 'os': hw['os'], 'ollama_version': version,
               'fixture': os.path.basename(args.fixture)}
    row_fields = list(machine) + ['phase', 'decider', 'writer', 'case', 'group', 'label', 'said_relevant', 'probability',
                                  'decide_seconds', 'outcome', 'write_seconds', 'first_try_problems', 'first_try', 'reply']
    out = open(args.csv, 'w', newline='')
    rows_csv = csv.DictWriter(out, fieldnames=row_fields)
    rows_csv.writeheader()
    summaries = []
    print(f"{hw['gpu']} · {hw['os']} · Ollama {version} · {len(items)} advisories, catalog {fixture['catalogVersion']}")

    watch = GpuWatch(args.host)
    server = None
    try:
        unload_all(args.host)
        baseline = watch.level()
        print(f'baseline: {baseline} MiB in use with no model loaded', flush=True)

        def summary(phase, decider, writer, rows, t0, t1, **extra):
            peak = watch.peak(t0, t1)
            s = {**machine, 'phase': phase, 'decider': decider, 'writer': writer, **tally(rows, decider == args.decision_model),
                 'vram_baseline_mib': baseline, 'vram_peak_mib': peak, 'vram_peak_gb': round(peak / 1024, 2) if peak else '',
                 'vram_peak_delta_gb': round((peak - baseline) / 1024, 2) if peak else '',
                 'decision_process_peak_mib': watch.process_peak(t0, t1, 'decision'),
                 'ollama_process_peak_mib': watch.process_peak(t0, t1, 'ollama'),
                 'other_process_peak_mib': watch.process_peak(t0, t1, 'other'),
                 'other_models_seen': ' '.join(sorted(watch.models_seen(t0, t1) - {writer})), **extra}
            s['fits_usable'] = bool(peak and peak / 1024 <= USABLE_GB and s.get('writer_gpu_share_pct', 100) == 100)
            summaries.append(s)
            return s

        def record(phase, decider, writer, v, said, p, decide_s, line=None):
            row = {'phase': phase, 'decider': decider, 'writer': writer, 'case': v['cveID'], 'group': v['group'],
                   'label': v['label'], 'said_relevant': said, 'probability': '' if p is None else p,
                   'decide_seconds': round(decide_s, 3)}
            if line:
                text, outcome, seconds, first_try = line
                row.update(outcome=outcome, write_seconds=round(seconds, 2), first_try=first_try, reply=text,
                           first_try_problems='; '.join(brief.problems(first_try, v)))
            rows_csv.writerow({**machine, **row})
            out.flush()
            return row

        # 1-2. The decision model alone.
        t0 = time.monotonic()
        server = DecisionServer(args.decision_serve, args.decision_host, args.serve_log)
        start_s = round(time.monotonic() - t0, 1)
        rows = []
        for v in items:
            said, p, secs = rb.systemone_relevant(args.decision_host, args.decision_model, stack, v)
            rows.append(record('decision_alone', args.decision_model, '', v, said, p, secs))
        s = summary('decision_alone', args.decision_model, '', rows, t0, time.monotonic(), load_s=start_s,
                    cold_total_s=round(start_s + sum(r['decide_seconds'] for r in rows), 1))
        print(f"decision alone: {s['relevance_right']}/50, {s['near_threshold']} between {NEAR[0]} and {NEAR[1]}, "
              f"median {s['median_decide_s']} s, started in {start_s} s, peak {s['vram_peak_mib']} MiB", flush=True)

        # 3. Each writer beside it.
        for writer in args.writers:
            unload_all(args.host)
            facts = model_facts(args.host, writer)
            t0 = time.monotonic()
            try:
                load_s, entry = load(args.host, writer)
            except (urllib.error.URLError, OSError) as exc:
                s = summary(f'pair:{writer}', args.decision_model, writer, [], t0, time.monotonic(), **facts,
                            error=f'load failed: {exc}')
                print(f'{writer}: could not load beside the decision model ({exc}); peak {s["vram_peak_mib"]} MiB')
                continue
            share = round(100 * entry.get('size_vram', 0) / entry['size']) if entry.get('size') else ''
            rows = []
            for v in items:
                said, p, secs = rb.systemone_relevant(args.decision_host, args.decision_model, stack, v)
                line = brief.write_line(args.host, writer, v) if v['label'] else None
                rows.append(record(f'pair:{writer}', args.decision_model, writer, v, said, p, secs, line))
            s = summary(f'pair:{writer}', args.decision_model, writer, rows, t0, time.monotonic(), **facts,
                        load_s=round(load_s, 1), decision_start_s=start_s,
                        writer_gpu_share_pct=share, writer_context_length=entry.get('context_length', ''),
                        ollama_reported_gb=round(entry.get('size', 0) / 1e9, 2))
            s['cold_total_s'] = round(start_s + s['load_s'] + s['warm_total_s'], 1)
            bench.unload(args.host, writer)
            print(f"{writer}: relevance {s['relevance_right']}/50, lines {s['first']}/{s['lines']} first try, "
                  f"{s['retry']} retried, {s['fallback']} replaced, {s['warm_total_s']} s warm; "
                  f"peak {s['vram_peak_mib']} MiB with both loaded ({share}% of the writer on the GPU)", flush=True)

        server.stop()
        server = None
        after = watch.level()
        print(f'decision server stopped: {after} MiB in use', flush=True)

        # 4. The control: one chat model does both jobs.
        if args.control:
            unload_all(args.host)
            facts = model_facts(args.host, args.control)
            t0 = time.monotonic()
            load_s, entry = load(args.host, args.control)
            share = round(100 * entry.get('size_vram', 0) / entry['size']) if entry.get('size') else ''
            rows = []
            for v in items:
                said, secs = brief.ask_relevant(args.host, args.control, stack, v)
                line = brief.write_line(args.host, args.control, v) if v['label'] else None
                rows.append(record('control', args.control, args.control, v, said, None, secs, line))
            s = summary('control', args.control, args.control, rows, t0, time.monotonic(), **facts,
                        load_s=round(load_s, 1), writer_gpu_share_pct=share,
                        writer_context_length=entry.get('context_length', ''),
                        ollama_reported_gb=round(entry.get('size', 0) / 1e9, 2))
            s['cold_total_s'] = round(s['load_s'] + s['warm_total_s'], 1)
            bench.unload(args.host, args.control)
            print(f"{args.control} alone: relevance {s['relevance_right']}/50, lines {s['first']}/{s['lines']} first try, "
                  f"{s['warm_total_s']} s warm, peak {s['vram_peak_mib']} MiB", flush=True)
    finally:
        if server:
            server.stop()
        watch.stop()
        out.close()
        if summaries:
            fields = list(dict.fromkeys(k for s in summaries for k in s))
            with open(args.summary, 'w', newline='') as f:
                w = csv.DictWriter(f, fieldnames=fields)
                w.writeheader()
                w.writerows(summaries)


def report(summary_path, review_path):
    """The comparison table, with the wrong-meaning counts from a hand review of every line."""
    wrong = {}
    if review_path:
        for r in csv.DictReader(open(review_path)):
            wrong[r['phase']] = wrong.get(r['phase'], 0) + (r['meaning'] == 'wrong')
    rows = [r for r in csv.DictReader(open(summary_path)) if r['phase'] != 'decision_alone']
    head = ['Setup', 'Relevance right (of 50)', 'Costly misses', 'False alarms', 'Lines right first try (of 19)',
            'Retries', 'Fallbacks', 'Wrong-meaning lines', 'Median relevance time', 'Brief time, loaded',
            'Brief time, from cold', 'Peak VRAM', 'Writer on the GPU', 'Fits 11.6 GB']
    print('| ' + ' | '.join(head) + ' |\n|' + '---|' * len(head))
    for r in rows:
        name = f"{r['writer']} alone" if r['phase'] == 'control' else f"Decision 8B 4-bit + {r['writer']}"
        name += ' (repeat)' if r['phase'].startswith('repeat:') else ''
        print('| ' + ' | '.join([name, r['relevance_right'], r['costly_misses'], r['false_alarms'], r['first'],
                                 r['retry'], r['fallback'], str(wrong.get(r['phase'], '?')), f"{float(r['median_decide_s']):.2f} s",
                                 f"{float(r['warm_total_s']):.1f} s", f"{float(r['cold_total_s']):.1f} s",
                                 f"{r['vram_peak_gb']} GB", f"{r['writer_gpu_share_pct']}%",
                                 'yes' if r['fits_usable'] == 'True' else 'no']) + ' |')


def main():
    ap = argparse.ArgumentParser(description='A decision model plus a small writer against one chat model, on the security brief.')
    ap.add_argument('--host', default=os.environ.get('OLLAMA_HOST_URL', 'http://localhost:11434'))
    ap.add_argument('--decision-host', default='http://127.0.0.1:8090')
    ap.add_argument('--decision-model', default='nemotron-3.5-decision-8b-int4')
    ap.add_argument('--decision-serve', help='the command that starts the decision server')
    ap.add_argument('--serve-log', default='decision-server.log')
    ap.add_argument('--writers', type=lambda s: [x for x in s.split(',') if x], default=[])
    ap.add_argument('--control', help='a chat model that does both jobs alone, as research_brief.py does')
    ap.add_argument('--fixture', default=rb.FIXTURE)
    ap.add_argument('--csv', help='one row per advisory per phase')
    ap.add_argument('--summary', help='one row per phase')
    ap.add_argument('--report', metavar='SUMMARY', help='print the comparison table from a summary file')
    ap.add_argument('--review', help='with --report: the hand review of every line (phase, case, meaning, note)')
    args = ap.parse_args()
    if args.report:
        return report(args.report, args.review)
    if not (args.decision_serve and args.csv and args.summary):
        ap.error('--decision-serve, --csv and --summary are needed for a run')
    run(args)


if __name__ == '__main__':
    main()
