# Discovery notes

The customer here is invented: Falcon Ridge Trading LLC, a trading company in Dubai. I wrote these notes the way I would for a real one, because choosing what to build is the larger half of the job. Numbers marked "assumed" would be the first thing to measure on site.

## The problem

The finance team types supplier invoices into the accounting system by hand, in two languages, and compares them with purchase orders in another window. They worry about three things: paying twice, paying a fraudster who "changed bank accounts", and being wrong on VAT.

| What | Assumed |
| --- | --- |
| Supplier invoices a month | 1,200 |
| Time for each | 8 minutes |
| People doing it | 2 clerks, 2 managers approve |
| Arrive as | PDF 70%, email text 15%, scans 10%, XML 5% |

At these numbers the team spends 160 hours a month. Most of that is reading and comparing, not deciding.

## Questions I would ask first

1. Show me the last ten invoices that went wrong. What did each one cost?
2. Who is allowed to approve what, and who really does it?
3. When a supplier changes bank accounts, what happens today, step by step?
4. Which suppliers send the messiest invoices?
5. What may leave your network, and who signs that off?
6. When do your XML e-invoices start, and who is your accredited service provider?
7. If this worked perfectly, what would you still want to do by hand?

## Scope

**First version:** read, check, explain, queue, approve, record.

**Left out on purpose:**

- *Paying.* The risk is large and the time saved is small.
- *Approving without a person.* We can discuss it for small invoices, after three months of real numbers.
- *Sending emails to suppliers.* The agent drafts, a person sends.

## How we know it works

| Measure | Target | Why |
| --- | --- | --- |
| Bad invoices marked ready | 0 | One mistake here costs more than the project |
| Good invoices held | under 10% | More than that, and people stop reading the warnings |
| Time for each invoice | under 2 minutes | From 8, assumed |
| Reviewers who still use it in week six | everyone | Unused software saves nothing |

## Rollout

1. **Weeks 1 and 2, shadow.** The team works as before. The agent runs beside them, and we compare every difference together.
2. **Weeks 3 and 4, one supplier group.** Stationery and cleaning: small amounts, regular invoices.
3. **Weeks 5 and 6, everyone.** Large invoices and new suppliers last.

Each step starts only if no bad invoice was marked ready in the one before. To go back, the team stops using the queue: nothing else depends on it.

## Risks

| Risk | What we do |
| --- | --- |
| People approve without looking | A note is required for every problem, and managers review a sample each week |
| The AI service is down | Checks still run, and the invoice is marked for a person |
| Hidden text manipulates the AI | The AI has no power to release anything; tested with a model that tries |
| Supplier data is out of date | Every bank check depends on it, so cleaning that list comes first |
