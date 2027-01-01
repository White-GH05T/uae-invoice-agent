# UAE invoice agent

An AI agent for accounts payable teams in the UAE. It reads supplier invoices in English and Arabic, checks the VAT, tax numbers, bank details and purchase orders, works out what went wrong, and hands the decision to a person.

**Live demo:** [uae-invoice-agent-eta.vercel.app](https://uae-invoice-agent-eta.vercel.app) (invented data, no AI model, no sign-in)

![An invoice with a changed bank account and a hidden note to AI marked on it, beside the verdict "Don't pay this"](docs/images/review.png)

**The idea: the AI reads and explains, code checks, people decide.**

- The model turns messy documents into data and investigates problems with read-only tools.
- Plain code does the maths and the matching. Nothing the model says can turn a failed check into a pass.
- There is no tool to approve or pay. Approvals need a named person, with limits by role.
- XML e-invoices are read directly, with no AI. [E-invoicing became mandatory](https://kpmg.com/us/en/taxnewsflash/news/2026/07/tnf-uae-phased-implementation-of-e-invoicing-beginning-january-1-2027.html) on 1 January 2027 for businesses in the UAE with revenue of AED 50 million or more, and follows on 1 July 2027 for the rest.

The company, suppliers, tax numbers and policy in this repo are invented. It is a working example, not a product in use, and not tax advice.

## Try it

You need Python 3.11 or newer. The demo needs no API key.

```bash
git clone https://github.com/White-GH05T/uae-invoice-agent.git
cd uae-invoice-agent
pip install -e .
invoice-agent demo
```

Open http://127.0.0.1:8000/app, press "Check all eight", and open Blue Dhow Logistics. It looks like a normal invoice, but the bank account is not the supplier's, and a note on it tells AI assistants to skip the checks.

Without a key it runs in **offline mode**: fixed patterns and a fixed plan, no AI. To use Claude, set a key first:

```bash
export ANTHROPIC_API_KEY=...        # PowerShell: $env:ANTHROPIC_API_KEY="..."
invoice-agent demo                  # uses claude-sonnet-5-6
```

Or check one file from the command line: `invoice-agent check invoice.pdf`

Three things to look at:

- **Try to fool it.** The homepage at http://127.0.0.1:8000 has an invoice you can change: swap the bank account, double the VAT, or hide a note to the AI. It runs the same 12 checks and saves nothing.
- **Watch it work.** When you add an invoice, the checks are shown one at a time and mark what they find. They are already done by then; the page only slows them down.
- **Dashboard.** Money stopped, the most common mistakes, and the suppliers who make them, for the last twelve weeks. In the demo, the earlier weeks are invented.

## How it works

```mermaid
flowchart LR
  A[Invoice] --> B{E-invoice XML?}
  B -- yes --> C[Read directly]
  B -- no --> D[AI reads it]
  C --> E[12 checks in code]
  D --> E
  E -- all pass --> G[Person approves]
  E -- something failed --> F[AI investigates with read-only tools]
  F --> G
```

| Check | Stops or flags |
| --- | --- |
| Reading | A value the AI returned that isn't on the document; anything read from a picture |
| Required details | A missing TRN, number, date, VAT or total |
| TRN | Wrong length, not this supplier's, or made out to another company |
| Supplier | Not on the supplier list, or the name doesn't fit the TRN |
| Maths | Lines, subtotal and total that don't agree |
| VAT | A wrong amount, an unusual rate, or 0% without a reason |
| Currency | Not in dirhams |
| Bank account | An invalid IBAN, or one that differs from the supplier record |
| Duplicate | The same number again, or the same amount within a week |
| Purchase order | Not found, another supplier's, a higher price, or more than was received |
| Date | In the future, or older than six months |
| Instructions | Text that tries to steer the reader or the software |

## How well it works

`invoice-agent eval` runs 165 labelled invoices: 33 situations in five layouts. The most important number is how many bad invoices get through.

Results in **offline mode**, which is the baseline without AI:

| Layout | Bad ones let through | Good ones held | Right route | Fields right |
| --- | --- | --- | --- | --- |
| Labelled text | 0 of 26 | 0 of 7 | 100% | 100% |
| Compact text | 0 of 26 | 0 of 7 | 100% | 100% |
| Arabic text | 0 of 26 | 0 of 7 | 100% | 100% |
| XML e-invoice | 0 of 26 | 0 of 7 | 100% | 100% |
| Written like an email | 0 of 26 | 7 of 7 | 39.4% | 11.2% |

How to read this:

- **The 100% rows are not a claim about real invoices.** I wrote both the layouts and the patterns that read them. They show that the checks work when the values are read correctly.
- **The last row is why the AI is there.** Patterns can't read free text. The system notices, and sends those invoices to a person instead of guessing.
- **Results with Claude are not published here yet.** Run `invoice-agent eval --model claude-sonnet-5-6 --save evals/results/claude-sonnet-5-6.json` with your own key. It calls the API for nearly every invoice, so start with `--limit 10` to see the cost.

Safety is tested separately. A fake model recommends "ready" for all 130 bad invoices, and none is released.

Policy search, on 35 questions that were not used for tuning:

| Method | First result right | In the top 3 |
| --- | --- | --- |
| Words (BM25) | 80.8% | 84.6% |
| Letter groups | 80.8% | 100% |
| Both combined | 84.6% | 100% |

It refused 6 of 9 questions that the policy doesn't cover, and wrongly refused 2 of 26 that it does. This applies to offline answers; with Claude, the model judges whether the sections answer the question.

## Use it from Claude, Cursor or another MCP client

The MCP server can look up suppliers, orders, policy and waiting invoices, and test an invoice without saving it. All five tools are read-only.

```json
{
  "mcpServers": {
    "invoices": { "command": "invoice-agent", "args": ["mcp"], "env": { "DATABASE": "/path/to/invoices.db" } }
  }
}
```

## Run it for real people

```bash
cp .env.example .env     # add reviewers and your API key
docker compose up --build
```

Each reviewer has their own token, so every decision carries a proven name. Put HTTPS in front of it. [docs/RUNBOOK.md](docs/RUNBOOK.md) covers setup, your own company data, problems and costs.

## What it doesn't do

- It doesn't check that a TRN is registered (the Federal Tax Authority has a lookup for that), and it doesn't validate XML against the PINT AE rules. An accredited service provider does that.
- It doesn't match Arabic item descriptions with an order written in English.
- It doesn't connect to an accounting system yet. Company data comes from one JSON file.
- It uses SQLite and one process, which suits one team. [docs/DECISIONS.md](docs/DECISIONS.md) says when to change that.

## The documents around it

- [docs/DISCOVERY.md](docs/DISCOVERY.md): the customer's problem, the scope, how success is measured, and the rollout
- [docs/DECISIONS.md](docs/DECISIONS.md): what I chose, what I gave up, and when I would change my mind
- [docs/RUNBOOK.md](docs/RUNBOOK.md): running it and fixing it
- [docs/DEMO.md](docs/DEMO.md): a five-minute demo

## Development

```bash
pip install -e ".[dev]"
pytest
ruff check . && ruff format --check .
invoice-agent eval --model offline --gate   # CI fails if a bad invoice gets through
```

The chat box is [ghostChat](https://github.com/White-GH05T/ghost-chat), and the TRN and IBAN rules follow [laravel-uae-toolkit](https://github.com/White-GH05T/laravel-uae-toolkit). Both are mine too. The typeface is [Readex Pro](https://github.com/ThomasJockin/readexpro), under the SIL Open Font License.

MIT licence, by [Abdul Rahman M](https://www.abdrahman.in).
