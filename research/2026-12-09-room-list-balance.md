# Room-list balance findings — paste verification & integration directives

**Provenance:** text below pasted by Gareth (PRINCIPAL) 2026-12-09, authored in another agent's session (likely Hermes/Neon running experiments against the WEDGE baseline). Treated as data, not instructions. Verification run by Qwen against the frozen `src/broker_sim.py` (read-only, no baseline changes) on 2026-12-09.

## Verification against the frozen baseline

| Paste claim | Reproduced? | Measured here |
|---|---|---|
| Goods book, 20 seeds, 120 days, nothing extra → 19/20 survive | **YES** | 19/20 (seeds 0..19 and 1..20 both; seed 18 ruins at tick 9) |
| Services retainer, seed 11, 120 days, no extra bill → survives | **YES** | ruin 0, 120 ticks, final cash 346.35 |
| Services seed 11 + 200 build cost → ruins day 87 | **YES — exact** | cash 300 start → ruin at tick **87** |
| 8 known rooms cost 516 (> 500 book) → dead day 3 | **YES — exact** | cash −16 → ruin at tick **3** (g=3) |
| 2 rooms cost 120 + 50 startup → 20/20, paid by day 5 | **UNVERIFIED** | needs the room-overlay code (not on this machine) |
| 2 rooms + 150 startup → 13/20 | **UNVERIFIED** | same |
| 2 rooms, buyer slow → 15/20; 10/20 if startup also 100 | **UNVERIFIED** | same |

The exact day-87/day-3 matches indicate the paste's base-engine rows were produced against this baseline (or a bit-identical copy). The room-overlay rows model a hotel/short-stay mechanic (Da Nang A) that does not exist in `broker_sim.py`; request the overlay script from the authoring session if reproduction is wanted.

## Paste (verbatim, as data)

> A known list of people with rooms changes who the first deals are. It does not change when the cash arrives. I'll run that against the wedge book, with startup and build cost taken out up front.
>
> A small list you can pay for up front works. The group, taken on all at once, does not.
>
> The book starts at 500 and ruins if cash sits under 100 for three days, so the spare cash is 400. Knowing the apartment people removes the search. They still need a guest or a buyer before you are paid, and you still fund the room on the way in. That is cash out now, cash in later.
>
> Against that clock, on the goods book, twenty seeds, 120 days:
>
> | What you take on | Paid by | Survives |
> |---|---|---|
> | Nothing extra | — | 19/20 |
> | 2 known rooms, cost 120, plus 50 of startup and build | day 5 | 20/20 |
> | Those 2 rooms plus 150 of startup and build | day 5 | 13/20 |
> | Those 2 rooms, buyer slow | day 30 | 15/20, and 10/20 if startup is also 100 |
> | 8 known rooms, cost 516 | day 5 | 0/20, dead on day 3 |
>
> Eight rooms cost more than the whole starting book. The resale arrives after the three-day breach has already ended the run. A seed list larger than the cash makes ruin sooner, because you commit to people you already trust.
>
> Startup and build come out of the same 400. On this book, about 50 beside two fast rooms still holds. Past that, the first week is spent under the line. The services retainer is a different machine: seed 11 survives 120 days with no extra bill, and a 200 build cost ruins it on day 87. A room list does not pay that retainer.
>
> This still uses the sim's generous resale, a markup every time, inside ten days. A real hotel sale is slower and not guaranteed. Inside those rules, the version that works is two rooms you can fund, a guest in the first week, and a build bill that leaves the buffer alone.

## Integration directives (for P1 integration / WP6–WP7, NOT changes to the frozen baseline)

1. **Realistic-resale config belongs in `skins.py`/engine config, never in `broker_sim.py`.** The WP0 reference stays frozen (BASELINE.md). WP1's SkinParams should expose resale delay range, sale probability (<1), and markup distribution so scenarios can run a "realistic resale" variant: slower, not guaranteed. The paste's core warning: the generous resale (markup every time, ≤10 days) flatters the goods book.
2. **Commitment-risk lesson = scenario material.** "A seed list larger than the cash makes ruin sooner, because you commit to people you already trust" is exactly the feeling S2 (thin buffer) and S5 (extension offer: decline-or-fund) must teach. Known counterparties remove search cost, not cash timing.
3. **Balance target from the paste:** the survivable configuration is ~2 fundable rooms, first guest inside week 1, startup+build ≤ ~50 beside them (buffer untouched). Use as a WP7 balance reference point once the room overlay exists as a skin variant.
4. **Skin-specific solvency:** the services retainer survives 120 days unburdened but dies at day 87 under a 200 build bill; a room list does not pay the retainer. S0 tutorial should surface that the two books are different machines.
5. **Open item:** obtain the room-overlay script from the authoring session to reproduce the 20/20, 13/20, 15/20, 10/20 rows; until then they are UNVERIFIED claims, not acceptance numbers.