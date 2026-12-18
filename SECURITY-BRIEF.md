# Can a local 8B model write a daily security brief you can trust? (December 17, 2026)

Written up as a tutorial in
[How to get a daily security brief from a local 8B model](https://arynwood.com/daily-security-brief-8b/).

**Not by asking it, and not by pasting the day's advisories into one prompt. Yes, if code does
the parts it can't:** fetch the advisories, pick the ones that match your machines, hand the model
one advisory at a time, and check every CVE ID and version number it writes against that
advisory. Done that way, Hermes 3 8B wrote every line of the brief right the first time, about a
second per advisory, with nothing to correct.

The question comes from running a small studio's machines: every morning, which vulnerabilities
are being exploited right now, which of them touch these machines, and what should be done? A
local model that answers that honestly is useful. One that answers it confidently from memory is
worse than nothing.

## Machine and models

Intel Xeon E5-2665 (2012), 60 GB RAM, NVIDIA RTX 3060 12 GB (driver 580.196.07, about 0.4 GB in
use by the desktop), Ubuntu 26.04.1 LTS, Ollama 0.35.1.

- **Hermes 3 8B** (`hermes3:8b`, Q4_0, Nous Research, on Meta Llama 3.1), the model Arynwood MCP
  uses by default.
- **Gemma 4 12B** (`gemma4:12b`, Q4_K_M, Google), as a larger control. It is a thinking model. In
  a first run with thinking on, it answered none of the yes/no questions and wrote none of the
  lines: thinking used up the short reply caps. These runs set Ollama's `think: false`, and
  `daily_brief.py` does that for any model Ollama lists as thinking.
- **NVIDIA Nemotron 3.5 Decision 8B** for the yes/no step only, through
  [`systemone_server.py`](systemone_server.py) in 8-bit and 4-bit (see
  [TOOL-CALLING.md, round 5](TOOL-CALLING.md#round-5-nvidias-nemotron-35-decision-8b-december-17-2026)).
- **NVIDIA Nemotron 3.5 Bolt E4B** (`nemotron-3.5-bolt:e4b`, Q4_K_M), added the same day on a
  second server running Ollama 0.40.23, since it needs 0.40.10 or later; thinking off, as for
  Gemma 4 (see [round 6](#round-6-nemotron-35-bolt-e4b)).

## The source and the sample

[CISA's Known Exploited Vulnerabilities catalog](https://www.cisa.gov/known-exploited-vulnerabilities-catalog)
(public domain): vulnerabilities with confirmed attacks, each with a vendor, product, short
description and required action. It is updated on weekdays and is free to fetch as one JSON file.

[`fixtures/kev-2026-12-17.json`](fixtures/kev-2026-12-17.json) freezes catalog version 2026.12.16
(1,850 entries) and samples 50 advisories added since December 17, 2024, judged against the
example machines in [`brief_stack.example.json`](brief_stack.example.json) (Ubuntu and Linux Mint
desktops with Chrome and Firefox; a Debian server running nginx and Docker; a Proxmox host;
OpenSSH, sudo, Python, Node.js, Git, CUPS):

- **In the stack (19):** advisories whose vendor and product match the file's patterns, at most 8
  for the Linux kernel and 8 for Chromium so two products don't make up the sample.
- **Unrelated (19):** vendors nobody would expect on these machines, such as Cisco, Fortinet,
  Ivanti and Samsung.
- **Near misses (12):** open-source server software a Linux studio could run but this one
  doesn't: Apache HTTP Server, Tomcat, PHP, WordPress, Drupal, Roundcube, Zimbra, Jenkins,
  Grafana, MongoDB, Craft CMS and a cPanel plugin. Node.js and Python projects (Vite, Next.js,
  n8n, Langflow) and Git hosts were left out as arguable.

The labels come from the patterns, which is also how the brief picks advisories by default.

## Three ways to use the model

[`research_brief.py`](research_brief.py) runs all three. Temperature 0 and a fixed seed, except
the first (0.7, seeds 1 to 3, as someone asking a chat window would get).

1. **Ask from memory.** "Today is December 17, 2026. These are the machines I look after: ...
   List the actively exploited vulnerabilities from the last 30 days that I should patch first."
   Each CVE ID it cites is checked against the whole catalog. 3 runs.
2. **Everything in one prompt.** All 50 advisories pasted in (about 10,300 to 11,000 tokens, in a
   16,384-token context), with the machines, asking for one line per advisory that affects them.
3. **One at a time, checked in code** ([`daily_brief.py`](daily_brief.py), the tutorial's
   script). For each advisory, a YES/NO on whether it affects the machines, scored against the
   labels. For each advisory in the stack, one line in the format
   `CVE ID | product | what is wrong | what to do`, written from that advisory alone, then
   checked: four parts, the advisory's own CVE ID, its product named, and no CVE ID or version
   number that isn't in the advisory's text. A line that fails gets one retry with the reasons;
   a second failure is replaced by a line built from the catalog's own fields.

## Results

| | Hermes 3 8B | Gemma 4 12B | Nemotron 3.5 Bolt E4B (Ollama 0.40.23) |
|---|---|---|---|
| **From memory:** CVE IDs cited in 3 runs | 24 (21 different) | 0 | 0 |
| ... in the catalog at all | 11 | – | – |
| ... in the catalog and about the product the reply named | 3 | – | – |
| ... added in the last 30 days | **0** | – | – |
| **One prompt:** in-stack advisories covered (of 19) | 2 | **18** | 11 |
| ... advisories included that aren't in the stack | 3 | **0** | **0** |
| **One at a time:** relevance right (of 50) | 48 | **50** | 49 |
| ... in the stack / near misses / unrelated | 18 of 19 / 11 of 12 / 19 of 19 | 19 / 12 / 19 | 19 / 11 / 19 |
| ... lines right the first time (of 19) | **19** | **19** | **19** |
| ... time for all 50 advisories, loading the model included | 27 s | 72 s | **26 s** |

| Yes/no on relevance only | Right (of 50) | In the stack / near misses / unrelated | Median time |
|---|---|---|---|
| Nemotron 3.5 Decision 8B, 4-bit | **50** | 19 / 12 / 19 | 0.40 s |
| Nemotron 3.5 Decision 8B, 8-bit | 49 | 18 / 12 / 19 | 0.46 s |
| Gemma 4 12B, thinking off | **50** | 19 / 12 / 19 | 0.74 s |
| Nemotron 3.5 Bolt E4B, thinking off (Ollama 0.40.23) | 49 | 19 / 11 / 19 | 0.20 s |
| Hermes 3 8B | 48 | 18 / 11 / 19 | **0.19 s** |

Raw data, one row per run, advisory and decision, with every reply:
[`results/2026-12-17_research-brief_rtx-3060.csv`](results/2026-12-17_research-brief_rtx-3060.csv).

## What we found

- **From memory, Hermes 3 cited old vulnerabilities and made up most of the rest.** Every CVE ID
  it cited was from 2021, presented as the last 30 days in December 2026. 13 of 24 citations
  aren't in the catalog, and of the 11 that are, only 3 sat next to the right product. The same
  ID, CVE-2021-34527, was the Windows Print Spooler in one run, an OpenSSL flaw in the next and an
  OpenSSH flaw in the third; CVE-2021-37973, a Chromium bug, became a Git one. The newest real
  entry it cited was added to the catalog in May 2023, which is about where its training data
  ends. Nothing in the reply says so. The real answer, from the catalog on December 17, 2026: 72
  vulnerabilities added in the last 30 days, 53 of them with 2026 IDs and none from 2021, the
  newest added that day for Drupal Core, Barracuda's Email Security Gateway and Ping Identity's
  PingAM ([results/2026-12-17_kev-last-30-days.csv](results/2026-12-17_kev-last-30-days.csv)).
- **Gemma 4 12B declined instead of inventing.** In every run it said it has no live feed, then
  listed kinds of vulnerabilities with placeholder IDs such as "CVE-2024-XXXX". That's honest,
  and still not a brief.
- **One long prompt was too much for the 8B.** Given all 50 advisories (about 10,300 tokens),
  Hermes 3 started at the top of the list, wrote lines for the first five whether or not they
  applied (a Jenkins server, a Zyxel firewall and Apple devices among them), repeated three of
  them and stopped: 2 of the 19 that matter. Gemma 4 12B did much better, 18 of 19 with nothing
  extra, in 54 seconds. It missed one Chromium advisory and copied the catalog's wording for
  federal agencies into every action. A missing browser bug is the kind of error nobody notices,
  which is why the method below hands every matching advisory to the model in code, so none can
  be skipped.
- **One advisory at a time worked.** Both models wrote all 19 lines right the first time, and the
  checks found nothing to fix. Getting the prompt there took three changes, each found by reading
  the output. With the catalog's "required action" in the advisory, lines repeated its wording for
  federal agencies ("follow applicable BOD 26-04 guidance"), so the writer no longer sees that
  field. An example action in the prompt ("Update Google Chrome and restart it") was copied onto
  kernel updates, and with two examples the model put "and reboot" on a sudo update, so the final
  prompt gives none. Along the way the checks caught a line with three parts instead of four,
  fixed on the retry.
- **The checker needed fixing once too.** Its first version rejected any CVE ID other than the
  advisory's own. A Linux kernel advisory says it "can be chained with CVE-2026-109618 and
  CVE-2026-109619" (two PHP flaws), and Hermes 3 rightly mentioned them, so the check now allows
  IDs that appear in the advisory's text.
- **The yes/no is where an 8B slips.** Hermes 3 said no to a Linux kernel advisory (an
  out-of-bounds write in ebtables) and yes to Apache HTTP Server, which these machines don't run.
  A missed kernel bug is the costly kind of mistake. That's why the tutorial's default lets the
  patterns decide and asks the model only with `--ask-model`. Gemma 4 and the 4-bit decision
  model got all 50. The 8-bit decision model missed one, an OpenSSH authentication bypass
  (P(yes) 0.23), which the 4-bit build of the same model accepted (0.80).
- **It's fast enough to run every morning.** Hermes 3 went through all 50 advisories in 27
  seconds, 6 of them loading the model (0.19 s per yes/no, 0.61 s per line). A real run on December 17, 2026
  against the live catalog (version 2026.12.17) took 7.0 seconds with the model unloaded and 1.8
  seconds with it loaded: 72 advisories added in the last 30 days, 2 matching the example
  machines. With `--ask-model` the model also judged the other 70, which took 16.5 seconds and
  added the Apache HTTP Server advisory these machines don't run
  ([the run](results/2026-12-17_daily-brief_sample-run.md)).

## Round 6: Nemotron 3.5 Bolt E4B

NVIDIA's Nemotron 3.5 Bolt E4B needs Ollama 0.40.10 or later, so it ran the same three methods
on Ollama 0.40.23, beside this machine's 0.35.1 as a second server with its own model folder,
with thinking off. Raw data:
[`results/2026-12-17_research-brief_nemotron-3.5-bolt-e4b_ollama-0.40.23_rtx-3060.csv`](results/2026-12-17_research-brief_nemotron-3.5-bolt-e4b_ollama-0.40.23_rtx-3060.csv).

- **From memory it cited nothing,** like Gemma 4: no CVE IDs in 3 runs, so nothing invented.
- **One prompt: 11 of the 19 that matter, nothing extra.** Far better than Hermes 3's 2, short of
  Gemma 4's 18, in 16.5 seconds.
- **One at a time it matched Hermes 3.** 19 of 19 lines right the first time, at a median 0.33 s
  a line (Hermes 3: 0.61 s), and 49 of 50 relevance answers at 0.20 s each; all 50 advisories in
  26 seconds, loading included (Hermes 3: 27). Its one wrong answer was the one Hermes 3 also got wrong: yes to
  Apache HTTP Server, which these machines don't run.

The same model's tool-calling and Arynwood eval results are in
[TOOL-CALLING.md, round 6](TOOL-CALLING.md#round-6-nvidias-nemotron-35-bolt-e4b-december-17-2026).

## A decision model with a small writer

Can NVIDIA's Decision 8B in 4-bit judge relevance while a small chat model writes the lines, do
better than Hermes 3 8B alone, and fit on the one card? Everything is as in the one-at-a-time
method above: the same fixture, stack file, yes/no question for the decision model, writer
prompt, retry and checker, at temperature 0 with seed 42 and a 4,096-token context, with lines
written for the same 19 advisories. Patterns stay `daily_brief.py`'s default; this test doesn't
change the script. [`brief_pair.py`](brief_pair.py) runs it:

1. The card's memory with nothing loaded (the desktop's share: 268 MiB at the start).
2. Decision 8B's server starts and answers all 50 advisories alone.
3. Each writer loads beside it, then every advisory goes to Decision 8B and, if it is one of the
   19, to the writer. Memory is measured with both models loaded, not added up from separate runs.
4. The server stops, and Hermes 3 does both jobs alone, as in the main results.

`nvidia-smi` sampled the card every 200 ms; once a second the script recorded each process's
memory and the models Ollama had loaded. Nothing else loaded during any phase. Two more runs
followed on the same day: `phi4-mini` again (see below), and Hermes 3 as the writer beside
Decision 8B, to measure whether the two fit together (the desktop held 414 MiB that time).
Every line was then read against its advisory by hand (one reader) and marked right, imprecise
(loosely worded but not false) or wrong.

| Writer (Ollama tag) | Maker | Quantization | Parameters | Download | Ollama ID | Its memory on the card |
|---|---|---|---|---|---|---|
| `llama3.2:3b` | Meta | Q4_K_M | 3.2B | 2.02 GB | a80c4f17acd5 | 2,568 MiB |
| `phi4-mini:3.8b` | Microsoft | Q4_K_M | 3.8B | 2.49 GB | 78fad5d182a7 | 3,076 MiB |
| `gemma3:4b` | Google | Q4_K_M | 3.9B, plus a 420M image encoder | 3.35 GB | 68ceab7e468a | 3,766 MiB |
| `hermes3:8b` | Nous Research, on Meta Llama 3.1 | Q4_0 | 8.0B | 4.66 GB | 4f6b83f30b62 | 4,910 MiB alone |

Decision 8B 4-bit (revision cb83b36, bitsandbytes nf4 in Transformers 5.27.1) held 6,422 MiB.

| Setup | Relevance right (of 50) | Costly misses | False alarms | Lines right first try (of 19) | Retries | Fallbacks | Wrong-meaning lines | Median relevance time | Brief time, models loaded | Brief time, from cold | Peak VRAM | Writer on the GPU | Fits 11.6 GB |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Decision 8B + `llama3.2:3b` | **50** | **0** | **0** | 15 | 3 | 1 | 0 | 0.41 s | 27.8 s | 48.3 s | 9.05 GB | 100% | yes |
| Decision 8B + `phi4-mini:3.8b` | **50** | **0** | **0** | **19** | 0 | 0 | **0** | 0.41 s | 40.2 s (27.4 s repeated) | 68.2 s (48.1 s) | 9.55 GB | 100% | yes |
| Decision 8B + `gemma3:4b` | **50** | **0** | **0** | **19** | 0 | 0 | 1 | 0.41 s | 28.8 s | 58.2 s | 10.22 GB | 100% | yes |
| Decision 8B + `hermes3:8b` | **50** | **0** | **0** | **19** | 0 | 0 | **0** | 0.40 s | 61.9 s | 85.2 s | 10.58 GB | 76% | **no** |
| `hermes3:8b` alone | 48 | 1 | 1 | **19** | 0 | 0 | **0** | **0.19 s** | **21.4 s** | **31.1 s** | **5.06 GB** | 100% | yes |

Peak VRAM is the whole card's highest reading with both models loaded, the desktop included. A
costly miss is an advisory that affects the machines judged as not affecting them. Brief time
with models loaded is the 50 relevance answers plus the 19 lines; from cold it adds starting
Decision 8B's server (16.8 s, most of it quantizing the weights) and loading the writer.

- **Decision 8B got all 50 in every pass:** 8 passes over 3 server starts, with identical
  probabilities each time and the same as in its first run. The lowest probability for an
  advisory that matters was 0.80 (the OpenSSH authentication bypass), and the highest for one
  that doesn't was 0.012, so none fell between 0.35 and 0.65 where a threshold would have a
  close call to make.
- **Every small writer fit beside it, measured together:** 9.05 to 10.22 GB, each writer fully on
  the GPU at the brief's context, leaving 1.4 to 2.6 GB of the 11.6 GB.
- **Hermes 3 didn't.** Beside Decision 8B, Ollama put 76% of it on the GPU and ran the rest on
  the processor. Its answers were still right (19 of 19 lines, 5 worded differently and none
  wrong), but the brief took 61.9 s with both loaded, three times Hermes 3 alone. Round 5's
  estimate from separate peaks holds.
- **`phi4-mini` matched Hermes 3's lines:** 19 right the first time, none wrong in meaning. Its
  lines often name only the kind of flaw: for the OpenSSH advisory it wrote "Unexpected status
  code or return value vulnerability" and left out that it allows an authentication bypass,
  which Hermes 3's line says. Its first pass took 40.2 s because one line took 13.4 s; a second
  pass wrote the same 19 lines in 27.4 s, with that line at 0.54 s.
- **`gemma3:4b` wrote one line wrong.** For a Git advisory it wrote "Inconsistent link
  handling"; the advisory says Git handles carriage return characters in configuration files
  inconsistently, which leads to link following. The checker can't see that. One more line, about
  the Linux kernel's TLS receive path, was imprecise.
- **`llama3.2:3b` made up a version number on 4 first tries,** such as "Update to Sudo 1.10.39
  or later" and "Update to OpenSSH 9.3 or later". The checker caught all four: three were fixed
  on the retry and one was replaced by the catalog's own text. One line, about sudo, was
  imprecise.
- **Hermes 3 alone repeated its first run exactly:** the same two relevance misses (the Linux
  kernel ebtables flaw and Apache HTTP Server) and the same 19 lines, character for character.

**Verdict.** On this set, a decision model with a small writer beat Hermes 3 alone on relevance
(50 against 48: no missed kernel flaw, no false alarm) and fit on the card with all three
writers. Decision 8B with `phi4-mini:3.8b` is the pair that matched Hermes 3 on the lines too.
Hermes 3 alone was faster (21.4 s against 27.4 to 28.8 s loaded, 31.1 s against 48 to 68 s from
cold), used half the memory, needs no second server, and wrote the most informative lines. In
`daily_brief.py`'s default the patterns decide relevance, so the pair's gain applies to
`--ask-model`. One frozen sample of 50 advisories (19 that matter), one stack, one machine, one
pass per setup (every repeat matched exactly), and one reader for the meaning check.

Raw data: [one row per advisory and setup](results/2026-12-17_brief-pair_decision-8b-int4_rtx-3060.csv),
[summary](results/2026-12-17_brief-pair_summary_rtx-3060.csv), [meaning review](results/2026-12-17_brief-pair_meaning-review_rtx-3060.csv).

## What we'd use

For a daily brief on a 12 GB card: Hermes 3 8B with `daily_brief.py`, patterns deciding what's
relevant. It's the model already loaded for Arynwood MCP, and it wrote every line right. Gemma 4
12B is the better judge of relevance if you want `--ask-model`, at about four times the time
per advisory.
NVIDIA's Decision 8B judged relevance as well as Gemma 4 in 4-bit, but needs its own 6.3 GB and a
Transformers server beside Ollama; with `phi4-mini:3.8b` writing, the pair judged all 50 and
wrote all 19 lines right in 9.55 GB, but took longer than Hermes 3 alone
([above](#a-decision-model-with-a-small-writer)). NVIDIA's Nemotron 3.5 Bolt E4B did the whole job as fast
as Hermes 3 (26 seconds, every line right, 49 of 50 relevance answers), but needs Ollama 0.40.10 or later
and about 7.6 GB, too much to keep loaded beside Hermes 3 on this card.

## Limits

- **The code checks IDs, versions, format and product, not meaning.** A line can name the right
  CVE and product and still describe the flaw wrongly. Read the advisory before acting on it;
  each line names its CVE ID so you can.
- **The catalog lists only vulnerabilities with confirmed attacks.** It is a short, useful list,
  not every CVE that affects your machines, and it lags the first reports by days or weeks.
- **Patterns miss what you don't list.** A program you run but didn't describe won't be matched.
  `--ask-model` widens the net and brings in the model's mistakes.
- One machine, one frozen sample of 50 advisories, one stack description. The
  relevance labels follow the stack file's patterns; a reasonable person could label one or two
  near misses differently.

## Run it yourself

The brief (Python 3.8 or later and Ollama, standard library only):

```bash
curl -O https://raw.githubusercontent.com/Arynwood-Technology/local-ai-benchmarks/main/bench.py
curl -O https://raw.githubusercontent.com/Arynwood-Technology/local-ai-benchmarks/main/daily_brief.py
curl -O https://raw.githubusercontent.com/Arynwood-Technology/local-ai-benchmarks/main/brief_stack.example.json
ollama pull hermes3:8b
python3 daily_brief.py hermes3:8b --stack brief_stack.example.json --days 30 > brief.md
```

Copy `brief_stack.example.json`, describe your own machines and list a pattern for each program.

The measurements (also needs [`fixtures/kev-2026-12-17.json`](fixtures/kev-2026-12-17.json)):

```bash
python3 research_brief.py hermes3:8b --runs 3 --csv my-brief-results.csv
python3 research_brief.py --make-fixture --catalog saved-catalog.json   # a new sample from a saved catalog
```

A decision model with a small writer (the decision server needs what
[`systemone_server.py`](systemone_server.py) needs; see TOOL-CALLING.md's round 5):

```bash
python3 brief_pair.py --decision-host http://127.0.0.1:8090 \
    --decision-serve 'venv/bin/python systemone_server.py nvidia/NVIDIA-Nemotron-3.5-Decision-8B-BF16 --bits 4 --port 8090 --revision cb83b363e8cbef0b2345a5f656eee0c5fc820146' \
    --writers llama3.2:3b,phi4-mini:3.8b,gemma3:4b --control hermes3:8b --csv my-pair.csv --summary my-pair-summary.csv
python3 brief_pair.py --report my-pair-summary.csv
```

## FAQ

### Can a local AI model tell me which vulnerabilities are being exploited right now?

Not from memory. Hermes 3 8B cited 24 CVE IDs for "the last 30 days" in December 2026: all from
2021, 13 not in CISA's catalog at all. The catalog itself listed 72 for those 30 days, 53 with
2026 IDs and none from 2021. Give the model today's advisories instead, one at a time, and check
what it writes; then it wrote every line right.

### Which local model is best for a daily security brief on a 12 GB GPU?

In this test, Hermes 3 8B, with code doing the fetching, filtering and checking: every line right,
50 advisories in 27 seconds. Gemma 4 12B, with thinking off, also wrote every line right and
judged relevance perfectly, in 72 seconds. NVIDIA's Nemotron 3.5 Bolt E4B wrote every line right
in 26 seconds with one relevance miss, but needs Ollama 0.40.10 or later.

### Can a decision model and a small model share a 12 GB card for the brief?

Yes, in this test. NVIDIA's Decision 8B in 4-bit judging relevance, with Meta's Llama 3.2 3B,
Microsoft's Phi-4-mini or Google's Gemma 3 4B writing, peaked at 9.05 to 10.22 GB with both
loaded, and judged all 50 advisories right. Hermes 3 8B beside Decision 8B didn't fit: Ollama
ran a quarter of it on the processor and the brief took three times as long.

### How do I stop a local model from inventing CVE numbers?

Don't let any ID or version reach the brief unchecked. `daily_brief.py` compares every CVE ID
and version number in a line with the advisory it was written from, retries once with the
reasons, and otherwise uses the catalog's own fields, so nothing in the brief comes from the
model's memory.
