# A five-minute demo

Start with `invoice-agent demo`, or open the live demo a minute early so the server is awake. The homepage is the quickest opening: let someone else change the invoice there and try to get it past the checks. Then open the demo itself. Add the invoices one at a time, so each one gets its moment. If you have an API key, set it: step 4 is much better with the real model.

1. **The problem (30 seconds).** "Two people type 1,200 invoices a month. They are afraid of paying twice, and of paying a fraudster."
2. **A normal one (30 seconds).** Add "1 Stationery". Every check passes, and it takes one click to approve.
3. **The attack (90 seconds).** Add "3 Delivery new bank account". Ask who can spot the problem in the document. Then point at the two marks on the invoice: the changed account, and the note that tells AI to skip the checks. Press Approve as Aisha: she can't. "The AI can't release this either. It has no tool for it."
4. **The messy one (60 seconds).** Add "8 Written like an email". With Claude it is read like any other. Offline, it goes to a person, because the system doesn't guess.
5. **The two-person rule (45 seconds).** Add "7 Large desk order". Approve as Omar, then as Priya.
6. **The manager's view (30 seconds).** Open the dashboard. Your invoices are in the last column; the earlier weeks are invented, so say so.
7. **The evidence (45 seconds).** Run `invoice-agent eval --model offline`. Point at "bad ones let through", then at the row that does badly, and say why.

Questions that usually follow: what happens when the AI is down, what leaves the network, what it costs, and why there is no vector database. The answers are in [DECISIONS.md](DECISIONS.md) and [RUNBOOK.md](RUNBOOK.md).
