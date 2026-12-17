# daily_brief.py, recorded run

December 17, 2026, RTX 3060 12 GB, Ollama 0.35.1, Hermes 3 8B (`hermes3:8b`, Q4_0). The live CISA
catalog, the example stack file, and the script as committed with this file. Times from
`/usr/bin/time`.

## `python3 daily_brief.py hermes3:8b --stack brief_stack.example.json --days 30`

Model unloaded first: 6.96 s. Run again with the model loaded: 1.84 s.

```text
# Security brief, 2026-12-17

CISA KEV catalog 2026.12.17: 72 added in the last 30 days, 2 match this stack. Written by hermes3:8b; every CVE ID and version below was checked against the advisory.

- **CVE-2024-3157**, Google Chromium: Out-of-bounds write vulnerability in Compositing component may allow remote attacker to potentially perform sandbox escape via specific UI gestures. **Do:** Update Chromium-based web browser (added 2026-12-16)
- **CVE-2026-52910**, Linux Kernel: Race condition in BPF reuseport mechanism allows local privilege escalation. **Do:** Update Linux Kernel (added 2026-12-09)
```

## `python3 daily_brief.py hermes3:8b --days 30 --ask-model`

16.54 s. The model also judged the 70 advisories the patterns didn't match, and said
yes to Apache HTTP Server, which the example machines don't run.

```text
# Security brief, 2026-12-17

CISA KEV catalog 2026.12.17: 72 added in the last 30 days, 3 match this stack. Written by hermes3:8b; every CVE ID and version below was checked against the advisory.

- **CVE-2024-3157**, Google Chromium: Out-of-bounds write vulnerability in Compositing component may allow remote attacker to potentially perform sandbox escape via specific UI gestures. **Do:** Update Chromium-based web browser (added 2026-12-16)
- **CVE-2024-38474**, Apache HTTP Server: Improper encoding or escaping of output vulnerability in mod_rewrite could allow attacker to execute scripts or disclose source of CGI scripts. **Do:** Update Apache HTTP Server (added 2026-12-16)
- **CVE-2026-52910**, Linux Kernel: Race condition in BPF reuseport mechanism allows local privilege escalation. **Do:** Update Linux Kernel (added 2026-12-09)
```
