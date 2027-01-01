# Runbook

## Settings

| Variable | Meaning |
| --- | --- |
| `REVIEWERS` | Who may use it: `Name:clerk:token,Name:manager:token`. Tokens need 24 characters or more |
| `ANTHROPIC_API_KEY` | Turns the AI on |
| `INVOICE_AGENT_MODEL` | A model name, or `offline` |
| `COMPANY_FILE` | Your company, suppliers and orders, in the format of `src/invoice_agent/data/company.json`. Leave out `today` |
| `DATABASE` | Path of the SQLite file, `invoices.db` by default |

Make a token with `python -c "import secrets; print(secrets.token_urlsafe(32))"`.

`COMPANY_FILE` is read once, when the database is empty. The policy is in `policy.en.md` and `policy.ar.md` in the same folder as the example company.

## Before real invoices

- Put HTTPS in front of it. Tokens travel with every request.
- Agree with the customer that invoice content may go to the model provider. If it may not, use `offline`. Check the provider's retention rules for the model you choose: some newer models keep requests for 30 days unless your organisation has an exception.
- Check the supplier list and its bank accounts with the finance manager. Most of the protection depends on it.
- Run `invoice-agent eval` with 50 of the customer's own invoices before trusting any number in the README.

- Never put the demo on the internet with an API key set. Demo mode has no sign-in, so strangers would spend your money.

## Something is wrong

| What you see | Why | What to do |
| --- | --- | --- |
| "The AI was not available" on invoices | No answer from the API, or a wrong key | Check the key and the provider's status page. Checks still ran; review by hand |
| Everything is held for missing details | The reader can't understand a layout | Open one and compare "What was read" with the document. Add it to `evals/invoices.jsonl`, then fix it |
| Every invoice from one supplier is stopped | Their record is out of date | Confirm the change by phone, then correct the supplier data |
| "Sign in" appears again and again | Wrong or removed token | Check `REVIEWERS` and restart |
| It won't start | `REVIEWERS` is missing or malformed | The message says which entry |
| `database is locked` | Two copies share one file | Run one copy |

## If a bad invoice gets through

1. Stop the payment with the bank first.
2. Open the invoice: "What we found", "Decisions" and "What the agent did" show what each check, person and model call did.
3. Add the invoice to `evals/invoices.jsonl` with the right answer, and see the evaluation fail.
4. Fix it, see it pass, and release.

## The public demo

`app.py` and `vercel.json` run the demo on Vercel: import the repo and press Deploy, no settings needed. It always runs offline, and each visitor's invoices stay in memory until the server restarts. Don't use Vercel for real invoices with this version: SQLite needs a disk that stays.

## Costs

Every invoice shows its tokens and cost. The prices are in `PRICES` in `llm.py`; when a model isn't listed there, the cost says "unknown" instead of zero. XML invoices that pass every check cost nothing.

## Backup

Copy the database with `sqlite3 invoices.db ".backup copy.db"`, which is safe while it runs. It holds every decision, so keep it as long as the law asks you to keep invoices.
