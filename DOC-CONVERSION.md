# Is IBM's Granite Docling V2 worth it over pdftotext for a local knowledge base? (December 17, 2026)

**For tables and two-column pages, yes: Granite Docling V2 kept 69 of 72 table rows together and
read a two-column page in order, where pdftotext kept none of the rows together. Use the 2B: the
500M kept as many rows but misread more, and on this machine wasn't faster. For plain
one-column text, no: pdftotext got the words as right, without the model's misreads, in a hundredth
of a second a page instead of about 50 seconds.** Whichever you use, check commands, paths and
filenames against the original: Docling 2B turned `curl -O` into `curl -0`, and pdftotext turned
`arynwood-mcp` into `arynwoodmcp` wherever a line broke at the hyphen.

A local knowledge base, such as the one in Arynwood MCP, is only as good as the text it gets out
of a PDF. A table read one cell per line, or two columns read across, turns into chunks that
answer questions wrongly.

## Machine and tools

Intel Xeon E5-2665 (2012), 60 GB RAM, NVIDIA RTX 3060 12 GB (driver 580.196.07), Ubuntu 26.04.1 LTS.

- **pdftotext** (poppler 26.01.0), in its default reading order and with `-layout`, which keeps
  table columns apart.
- **IBM Granite Docling V2**, [500M](https://huggingface.co/ibm-granite/granite-docling-v2-500m)
  and [2B](https://huggingface.co/ibm-granite/granite-docling-v2-2b) (Apache 2.0), through
  Transformers 5.27.1 and PyTorch 2.16.0 in BF16 on the GPU. Each page is rendered at 144 dpi and
  sent as one image; the model's output (DocLang) is converted to Markdown with docling-core.
  Transformers 5.x can download and run compiled "hub kernels" from Hugging Face when the
  `kernels` package is installed; `doc_conversion.py` turns that off (`USE_HUB_KERNELS=NO`) and
  runs the model's own PyTorch code.

## The test documents

Five of our own documents, printed to PDF by Chrome from their Markdown, so the true content is
known exactly: 19 pages, 52 headings, 72 table rows and 25 code lines in all.

| Document | Pages | What makes it hard |
|---|---|---|
| [benchmark-tables](fixtures/docs/benchmark-tables.pdf) (this repository's README) | 4 | 34 table rows, some wide |
| [features-two-column](fixtures/docs/features-two-column.pdf) (Arynwood MCP's feature list) | 3 | printed in two columns |
| [install-guide](fixtures/docs/install-guide.pdf) | 4 | 14 command lines |
| [tool-calling-report](fixtures/docs/tool-calling-report.pdf) ([TOOL-CALLING.md](TOOL-CALLING.md)) | 4 | a results table split across a page break |
| [troubleshooting](fixtures/docs/troubleshooting.pdf) | 4 | commands with comments aligned beside them |

Each PDF has a `.truth.json` beside it listing every heading, paragraph, list item, table row
and code line. [`doc_conversion.py`](doc_conversion.py) scores each output against it: the share
of the true words present, how close the word order is (1.0 is identical), headings found on a
line of their own, table rows whose cells all appear in order on one line, and code lines found
exactly. Both sides are normalized the same way first (Markdown markup, quote styles and spacing).

## Results

| | pdftotext | pdftotext -layout | Docling V2 500M | Docling V2 2B |
|---|---|---|---|---|
| Words present | 99.6–99.9% | 99.6–99.9% | 99.5–99.9% | 99.6–100% |
| Word order, one column (lowest) | 0.976 | 0.921 | **0.988** | 0.986 |
| Word order, two columns | 0.889 | 0.543 | 0.998 | **0.999** |
| Headings (of 52) | **52** | 45 | 49 | **52** |
| ... on the two-column page (of 10) | **10** | 3 | **10** | **10** |
| Table rows kept together (of 72) | 0 | 34 | **69** | **69** |
| Code lines exact (of 25) | 20 | **24** | 20 | **24** |
| Seconds per page | **0.01** | **0.01** | 47–62 | 40–54 |
| GPU memory | none | none | 1.3 GB | 4.7 GB |

Raw data, one row per document and method:
[`results/2026-12-17_doc-conversion_rtx-3060.csv`](results/2026-12-17_doc-conversion_rtx-3060.csv).

## What we found

- **pdftotext reads one column of prose almost perfectly, and tables not at all.** Every word,
  every heading, the right order, in a hundredth of a second a page. But each table cell came out
  on its own line, so none of the 72 rows survived as a row, and a chunk that holds "36" no
  longer says which model and which test it belongs to. On the two-column page it mostly kept the
  columns apart (order 0.889).
- **`-layout` saves about half the tables and wrecks the columns.** It kept 34 of 72 rows,
  losing the ones whose cells wrap onto a second line, and read the two-column page straight
  across both columns (order 0.543, 3 of 10 headings found). It's the better mode for the
  troubleshooting page, where it kept each command beside its comment.
- **Docling 2B got the structure right.** Every heading, the two columns in order, and 69 of 72
  table rows, including the rows of a table that continues after a page break. Of the three rows
  it missed, one header has "Speed- up" for "Speed-up", and two model names lost a space where the
  cell wrapped: "Granite 3.3 8B" became "Granite 3.38B" and "Llama 3.1 8B" became "Llama 3.18B",
  which reads as a different version.
- **Docling makes reading mistakes pdftotext doesn't.** pdftotext copies the text that's in the
  PDF; the model reads a picture of the page. In 19 pages, the 2B wrote `curl -0` for `curl -O`
  (the command then prints the file instead of saving it), "uvicon" for "uvicorn", "ApplImage" twice,
  and dropped an underscore from a filename the document says has no spaces. The 500M made more,
  and worse: `arywood-mcp` for `arynwood-mcp` in three paths, `ollama pull lama3.2:1b`,
  `docker-composer.yml`, "Arnwood", `learn` for `!learn` in a heading, and the comment
  `# what owns the port` moved onto the `pkill` line, beside the command that kills it.
- **pdftotext has a quieter problem with hyphens.** Where a line breaks after a hyphen, its
  default mode joins the halves and drops the hyphen: "arynwood-mcp" became "arynwoodmcp",
  "local-ai-benchmarks" in a download URL became "local-aibenchmarks". 15 times in 19 pages.
- **Docling is slow on this machine, and the old CPU sets the pace.** About 50 seconds a page for
  the 2B, 15 minutes for these 19 pages. During generation one CPU core sat at 100% and the GPU
  at 8 to 22%: the 2012 Xeon, not the card, was the limit, so a newer CPU should be much faster.
  That's also why the 500M wasn't quicker, at 47 to 62 seconds a page, though it needs 1.3 GB
  of GPU memory to the 2B's 4.7. Run twice, the 500M gave the same output byte for byte.

## What we'd use

For a knowledge base on this machine: pdftotext for one-column text, which is most documents,
and Docling V2 2B for the PDFs where tables or columns carry the meaning, such as spec sheets,
benchmark reports, papers and manuals with parameter tables, converted once and kept. The 500M
is the one to try only if GPU memory is short. Either way,
don't trust a command, path or version number from a converted PDF without checking the original.

## Limits

- Five documents, all printed by Chrome from Markdown: clean text layers, one font family, no
  scans. Docling is built for scanned pages and complex layouts too; pdftotext can't read a scan
  at all, and this test doesn't measure that.
- The scores count words, order and structure, not meaning: a misread like `-0` for `-O` costs
  one word in the score. The list of misreads above comes from reading the outputs.
- The normalizer treats underscores as spaces, so a lost underscore isn't counted.
- One machine with an old CPU; per-page times on a newer one will be shorter.

## Run it yourself

```bash
python3 -m venv venv && . venv/bin/activate
pip install torch torchvision "transformers>=5.23" pillow docling-core markdown
sudo apt install poppler-utils
python3 doc_conversion.py pdftotext pdftotext-layout ibm-granite/granite-docling-v2-2b \
    --csv my-doc-conversion.csv --save-outputs outputs/
```

The PDFs and truth files are in [`fixtures/docs/`](fixtures/docs/); `--make-corpus` rebuilds them
from the Markdown with Chrome.

## FAQ

### Is Granite Docling better than pdftotext?

For tables and multi-column pages, yes: in our test it kept 69 of 72 table rows together and read
two columns in order, where pdftotext kept no rows together. For plain one-column text, pdftotext
was as accurate and thousands of times faster.

### How fast is Granite Docling V2 on an RTX 3060?

About 40 to 54 seconds a page for the 2B in BF16, using 4.7 GB of GPU memory, with a 2012 Xeon
CPU that was the bottleneck. The 500M took 47 to 62 seconds a page in 1.3 GB.

### Can I trust commands copied from a PDF converted by Docling?

Check them. In 19 pages the 2B model turned `curl -O` into `curl -0`, misspelled `uvicorn` and
dropped an underscore from a filename. pdftotext copies the PDF's text layer, so it doesn't
misread characters, but it drops hyphens at line breaks, which breaks package and folder names.
