# Decisions

Each one says what I chose, what it costs, and what would change my mind.

## 1. Code decides, the model explains

A language model is good at reading and poor at being exactly right every time. VAT is arithmetic, so arithmetic checks it. The route comes from the checks, and the model's recommendation can only make it stricter.

*Cost:* every new rule needs code and a test. *I would change this* for judgements that have no rule, such as "is this description too vague?", and then only as a warning.

## 2. No AI for XML e-invoices

Structured data doesn't need to be understood, only read. That is free, instant and exact. As e-invoicing spreads, the share of invoices that need a model falls, and so does the cost.

*Cost:* a second reader to maintain. It reads the fields it needs and doesn't validate the whole format.

## 3. Clean invoices skip the agent

If every check passes, there is nothing to investigate. The model runs once to read the invoice and not again.

*Cost:* the model can't raise a concern about an invoice that passes everything.

## 4. Every value the AI reads is looked up on the page

Models sometimes return a number that looks right and isn't there. The key values must appear in the document's own text. Pictures have no text to compare with, so they always go to a person.

*Cost:* scans are never fast. *I would change this* with a second, independent reader for pictures.

## 5. A small agent loop instead of a framework

The loop is about 50 lines: call the model, run its tools, stop at `finish` or after six steps. Everyone on the team can read it, and the tests replace the model with a script.

*Cost:* no built-in resume or parallel agents. *I would change this* if work had to pause for days and continue, which is when LangGraph or a workflow engine earns its place.

## 6. No vector database yet

The policy has 14 sections. Word search and letter-group search together put the right one in the top three for every test question, with nothing to host. `invoice-agent eval` shows the numbers.

*Cost:* it doesn't know that two different words mean the same thing. *I would change this* when there are hundreds of documents, or when the top-three score drops below 85%: embeddings in pgvector, compared on the same questions.

## 7. Detecting hidden instructions is a warning, not a defence

The pattern list will miss clever wording. That is acceptable because it isn't what protects us: the model has read-only tools and can't release an invoice. The warning is there because a supplier who writes such text deserves a closer look.

## 8. Checks run again at approval

An invoice can be fine on Monday and a duplicate by Wednesday. Approval repeats every check inside one database transaction. A wrong total, a wrong TRN or a duplicate can't be overridden by anyone; a changed bank account can, by a manager who writes down who confirmed it.

## 9. SQLite

One file, no server, real transactions. It suits one team and one process.

*I would change this* to PostgreSQL for a second server, several companies, or a need to report across them.

## 10. An offline mode

It lets anyone run the demo and the tests without a key, and gives the AI a baseline to beat. It is labelled everywhere as "no AI", so nobody mistakes it for the real thing.
