# Lab report: freeze 20261024-183054-c441

Real coins.

- Learned on coins launched 15 Oct 19:50 UTC to 20 Oct 14:44 UTC; check A 20 Oct 14:44 UTC to 22 Oct 05:02 UTC; check B 22 Oct 05:02 UTC to 23 Oct 19:20 UTC.
- Frozen 24 Oct 2026 18:31 (code unknown); checked 24 Oct 2026 18:31.
- freezes checked before this one: 1 (every look is logged in lab_log.jsonl).
- Tries: 135. Passed the bar: 0 -> none, so **no alerts**.
- The bar, on BOTH checks: at least 30 alerts; at least 1 runner in 20 (weighted); the $50-per-alert paper test not losing money; 3+ winning coins (owner, 16 Oct); and runners clearly above the base rate (not luck, p < 0.05). "too few alerts" and "too few winning coins" mean not enough data yet (wait for more days), not that the idea failed. A lottery mark means the top 2 coins made more than half the paper profit. Alerts show their real share of coins; winning coins also show the weighted count.

## Alert at 2 minutes after launch

| Try | A alerts | A runners | A hit vs base | A paper $ | B alerts | B runners | B hit vs base | B paper $ | Lottery | Verdict |
|---|---|---|---|---|---|---|---|---|---|---|
| H1@T2/1% | 51 (1.1% of coins) | 2 (2 weighted) | 2.9% vs 0.4% | $-1,748 | 29 (2.5% of coins) | 0 (0 weighted) | 0.0% vs 0.2% | $-841 |  | fail |
| H1@T2/0.1% | 0 (0.0% of coins) | 0 (0 weighted) | - vs 0.4% | $0 | 3 (0.3% of coins) | 0 (0 weighted) | 0.0% vs 0.2% | $-142 |  | too few alerts |
| H1@T2/5% | 259 (5.7% of coins) | 7 (7 weighted) | 2.0% vs 0.4% | $-7,171 | 77 (8.0% of coins) | 1 (1 weighted) | 1.1% vs 0.2% | $-2,435 |  | fail |
| H2a@T2/1% | 760 (42.3% of coins) | 15 (15 weighted) | 0.6% vs 0.4% | $-25,214 | 173 (41.3% of coins) | 2 (2 weighted) | 0.4% vs 0.2% | $-4,984 |  | fail |
| H2a@T2/0.1% | 760 (42.3% of coins) | 15 (15 weighted) | 0.6% vs 0.4% | $-25,214 | 173 (41.3% of coins) | 2 (2 weighted) | 0.4% vs 0.2% | $-4,984 |  | fail |
| H2a@T2/5% | 760 (42.3% of coins) | 15 (15 weighted) | 0.6% vs 0.4% | $-25,214 | 173 (41.3% of coins) | 2 (2 weighted) | 0.4% vs 0.2% | $-4,984 |  | fail |
| H2b@T2/1% | 253 (10.9% of coins) | 5 (5 weighted) | 0.7% vs 0.4% | $-9,152 | 85 (8.7% of coins) | 1 (1 weighted) | 1.0% vs 0.2% | $-2,968 |  | fail |
| H2b@T2/0.1% | 253 (10.9% of coins) | 5 (5 weighted) | 0.7% vs 0.4% | $-9,152 | 85 (8.7% of coins) | 1 (1 weighted) | 1.0% vs 0.2% | $-2,968 |  | fail |
| H2b@T2/5% | 253 (10.9% of coins) | 5 (5 weighted) | 0.7% vs 0.4% | $-9,152 | 85 (8.7% of coins) | 1 (1 weighted) | 1.0% vs 0.2% | $-2,968 |  | fail |
| H3@T2/1% | 44 (1.0% of coins) | 0 (0 weighted) | 0.0% vs 0.4% | $-1,660 | 18 (1.5% of coins) | 0 (0 weighted) | 0.0% vs 0.2% | $-585 |  | fail |
| H3@T2/0.1% | 8 (0.1% of coins) | 0 (0 weighted) | 0.0% vs 0.4% | $-285 | 1 (0.1% of coins) | 0 (0 weighted) | 0.0% vs 0.2% | $-47 |  | too few alerts |
| H3@T2/5% | 224 (5.0% of coins) | 4 (4 weighted) | 1.3% vs 0.4% | $-7,019 | 63 (5.3% of coins) | 1 (1 weighted) | 1.6% vs 0.2% | $-1,781 |  | fail |
| H4a@T2/1% | 73 (1.2% of coins) | 3 (3 weighted) | 4.1% vs 0.4% | $-1,501 | 26 (2.2% of coins) | 1 (1 weighted) | 3.8% vs 0.2% | $-729 |  | fail |
| H4a@T2/0.1% | 12 (0.2% of coins) | 0 (0 weighted) | 0.0% vs 0.4% | $-498 | 2 (0.2% of coins) | 0 (0 weighted) | 0.0% vs 0.2% | $-88 |  | too few alerts |
| H4a@T2/5% | 246 (4.9% of coins) | 6 (6 weighted) | 2.0% vs 0.4% | $-7,215 | 70 (6.7% of coins) | 1 (1 weighted) | 1.3% vs 0.2% | $-2,215 |  | fail |
| H4b@T2/1% | 66 (1.1% of coins) | 0 (0 weighted) | 0.0% vs 0.4% | $-2,970 | 55 (4.6% of coins) | 0 (0 weighted) | 0.0% vs 0.2% | $-2,173 |  | fail |
| H4b@T2/0.1% | 8 (0.1% of coins) | 0 (0 weighted) | 0.0% vs 0.4% | $-376 | 11 (0.9% of coins) | 0 (0 weighted) | 0.0% vs 0.2% | $-533 |  | too few alerts |
| H4b@T2/5% | 289 (5.0% of coins) | 7 (7 weighted) | 2.3% vs 0.4% | $-8,804 | 103 (9.5% of coins) | 0 (0 weighted) | 0.0% vs 0.2% | $-3,852 |  | fail |
| H5@T2/1% | 40 (1.1% of coins) | 0 (0 weighted) | 0.0% vs 0.4% | $-2,198 | 12 (1.0% of coins) | 0 (0 weighted) | 0.0% vs 0.2% | $-494 |  | fail |
| H5@T2/0.1% | 8 (0.3% of coins) | 0 (0 weighted) | 0.0% vs 0.4% | $-769 | 3 (0.3% of coins) | 0 (0 weighted) | 0.0% vs 0.2% | $-136 |  | too few alerts |
| H5@T2/5% | 214 (4.7% of coins) | 4 (4 weighted) | 1.4% vs 0.4% | $-7,515 | 48 (4.8% of coins) | 0 (0 weighted) | 0.0% vs 0.2% | $-1,636 |  | fail |
| H6@T2 | 358 (12.4% of coins) | 7 (7 weighted) | 0.9% vs 0.4% | $-14,983 | 88 (11.2% of coins) | 0 (0 weighted) | 0.0% vs 0.2% | $-3,962 |  | fail |
| H7a@T2/1% | 88 (9.2% of coins) | 1 (1 weighted) | 0.2% vs 0.4% | $-8,162 | 12 (6.3% of coins) | 0 (0 weighted) | 0.0% vs 0.2% | $-1,075 |  | fail |
| H7a@T2/0.1% | 88 (9.2% of coins) | 1 (1 weighted) | 0.2% vs 0.4% | $-8,162 | 12 (6.3% of coins) | 0 (0 weighted) | 0.0% vs 0.2% | $-1,075 |  | fail |
| H7a@T2/5% | 88 (9.2% of coins) | 1 (1 weighted) | 0.2% vs 0.4% | $-8,162 | 12 (6.3% of coins) | 0 (0 weighted) | 0.0% vs 0.2% | $-1,075 |  | fail |
| H7b@T2/1% | 88 (9.2% of coins) | 1 (1 weighted) | 0.2% vs 0.4% | $-8,162 | 12 (6.3% of coins) | 0 (0 weighted) | 0.0% vs 0.2% | $-1,075 |  | fail |
| H7b@T2/0.1% | 88 (9.2% of coins) | 1 (1 weighted) | 0.2% vs 0.4% | $-8,162 | 12 (6.3% of coins) | 0 (0 weighted) | 0.0% vs 0.2% | $-1,075 |  | fail |
| H7b@T2/5% | 88 (9.2% of coins) | 1 (1 weighted) | 0.2% vs 0.4% | $-8,162 | 12 (6.3% of coins) | 0 (0 weighted) | 0.0% vs 0.2% | $-1,075 |  | fail |
| H8@T2/1% | 25 (3.5% of coins) | 0 (0 weighted) | 0.0% vs 0.4% | $-1,093 | 32 (4.2% of coins) | 0 (0 weighted) | 0.0% vs 0.2% | $-1,187 |  | fail |
| H8@T2/0.1% | 25 (3.5% of coins) | 0 (0 weighted) | 0.0% vs 0.4% | $-1,093 | 32 (4.2% of coins) | 0 (0 weighted) | 0.0% vs 0.2% | $-1,187 |  | fail |
| H8@T2/5% | 38 (4.6% of coins) | 0 (0 weighted) | 0.0% vs 0.4% | $-1,667 | 35 (4.5% of coins) | 0 (0 weighted) | 0.0% vs 0.2% | $-1,292 |  | fail |
| H9@T2 | 1513 (99.5% of coins) | 23 (23 weighted) | 0.4% vs 0.4% | $-59,372 | 316 (99.7% of coins) | 2 (2 weighted) | 0.2% vs 0.2% | $-11,026 |  | fail |
| H10a@T2 | 11697 (32.4% of coins) | 27 (36 weighted) | 0.2% vs 0.1% | $-559,450 | 10374 (36.3% of coins) | 23 (23 weighted) | 0.2% vs 0.1% | $-494,483 |  | fail |
| H10b@T2 | 9419 (25.7% of coins) | 18 (27 weighted) | 0.2% vs 0.1% | $-452,129 | 8552 (29.6% of coins) | 17 (17 weighted) | 0.2% vs 0.1% | $-409,240 |  | fail |
| H11a@T2 | 1 (0.0% of coins) | 0 (0 weighted) | 0.0% vs 0.1% | $-38 | 1 (0.0% of coins) | 0 (0 weighted) | 0.0% vs 0.1% | $-50 |  | too few alerts |
| H11b@T2 | 1 (0.0% of coins) | 0 (0 weighted) | 0.0% vs 0.1% | $-38 | 0 (0.0% of coins) | 0 (0 weighted) | - vs 0.1% | $0 |  | too few alerts |
| H11c@T2 | 1 (0.0% of coins) | 0 (0 weighted) | 0.0% vs 0.1% | $-38 | 1 (0.0% of coins) | 0 (0 weighted) | 0.0% vs 0.1% | $-50 |  | too few alerts |
| H12a@T2 | 3237 (14.3% of coins) | 21 (21 weighted) | 0.3% vs 0.1% | $-154,222 | 2669 (13.7% of coins) | 5 (5 weighted) | 0.1% vs 0.1% | $-123,205 |  | fail |
| H12b@T2 | 1568 (6.8% of coins) | 11 (11 weighted) | 0.4% vs 0.1% | $-72,294 | 1101 (5.6% of coins) | 3 (3 weighted) | 0.2% vs 0.1% | $-49,240 |  | fail |
| H13lr@T2/1% | 18 (1.2% of coins) | 2 (2 weighted) | 2.8% vs 0.4% | $257 | 5 (1.2% of coins) | 0 (0 weighted) | 0.0% vs 0.2% | $-200 | yes | too few alerts |
| H13lr@T2/0.1% | 0 (0.0% of coins) | 0 (0 weighted) | - vs 0.4% | $0 | 1 (0.1% of coins) | 0 (0 weighted) | 0.0% vs 0.2% | $-50 |  | too few alerts |
| H13lr@T2/5% | 192 (6.8% of coins) | 6 (6 weighted) | 1.4% vs 0.4% | $-7,258 | 43 (5.2% of coins) | 0 (0 weighted) | 0.0% vs 0.2% | $-1,090 |  | fail |
| H13gb@T2/1% | 17 (0.3% of coins) | 0 (0 weighted) | 0.0% vs 0.4% | $-610 | - | - | - | - |  | not carried to check B (the other model did better on check A) |
| H13gb@T2/0.1% | 0 (0.0% of coins) | 0 (0 weighted) | - vs 0.4% | $0 | - | - | - | - |  | not carried to check B (the other model did better on check A) |
| H13gb@T2/5% | 189 (5.0% of coins) | 3 (3 weighted) | 1.0% vs 0.4% | $-5,991 | - | - | - | - |  | not carried to check B (the other model did better on check A) |

## Alert at 5 minutes after launch

| Try | A alerts | A runners | A hit vs base | A paper $ | B alerts | B runners | B hit vs base | B paper $ | Lottery | Verdict |
|---|---|---|---|---|---|---|---|---|---|---|
| H1@T5/1% | 72 (1.4% of coins) | 2 (2 weighted) | 1.5% vs 0.4% | $-2,868 | 42 (0.8% of coins) | 0 (0 weighted) | 0.0% vs 0.2% | $-931 |  | fail |
| H1@T5/0.1% | 3 (0.0% of coins) | 0 (0 weighted) | 0.0% vs 0.4% | $-139 | 0 (0.0% of coins) | 0 (0 weighted) | - vs 0.2% | $0 |  | too few alerts |
| H1@T5/5% | 415 (6.0% of coins) | 7 (7 weighted) | 1.2% vs 0.4% | $-12,049 | 207 (4.7% of coins) | 1 (1 weighted) | 0.4% vs 0.2% | $-5,558 |  | fail |
| H2a@T5/1% | 968 (34.1% of coins) | 15 (15 weighted) | 0.4% vs 0.4% | $-25,363 | 550 (31.2% of coins) | 5 (5 weighted) | 0.3% vs 0.2% | $-12,247 |  | fail |
| H2a@T5/0.1% | 968 (34.1% of coins) | 15 (15 weighted) | 0.4% vs 0.4% | $-25,363 | 550 (31.2% of coins) | 5 (5 weighted) | 0.3% vs 0.2% | $-12,247 |  | fail |
| H2a@T5/5% | 968 (34.1% of coins) | 15 (15 weighted) | 0.4% vs 0.4% | $-25,363 | 550 (31.2% of coins) | 5 (5 weighted) | 0.3% vs 0.2% | $-12,247 |  | fail |
| H2b@T5/1% | 305 (8.3% of coins) | 4 (4 weighted) | 0.5% vs 0.4% | $-9,582 | 198 (7.2% of coins) | 2 (2 weighted) | 0.5% vs 0.2% | $-5,242 |  | fail |
| H2b@T5/0.1% | 305 (8.3% of coins) | 4 (4 weighted) | 0.5% vs 0.4% | $-9,582 | 198 (7.2% of coins) | 2 (2 weighted) | 0.5% vs 0.2% | $-5,242 |  | fail |
| H2b@T5/5% | 305 (8.3% of coins) | 4 (4 weighted) | 0.5% vs 0.4% | $-9,582 | 198 (7.2% of coins) | 2 (2 weighted) | 0.5% vs 0.2% | $-5,242 |  | fail |
| H3@T5/1% | 85 (0.9% of coins) | 0 (0 weighted) | 0.0% vs 0.4% | $-3,103 | 62 (1.1% of coins) | 0 (0 weighted) | 0.0% vs 0.2% | $-2,138 |  | fail |
| H3@T5/0.1% | 9 (0.1% of coins) | 0 (0 weighted) | 0.0% vs 0.4% | $-372 | 12 (0.2% of coins) | 0 (0 weighted) | 0.0% vs 0.2% | $-455 |  | too few alerts |
| H3@T5/5% | 376 (4.5% of coins) | 5 (5 weighted) | 1.1% vs 0.4% | $-9,680 | 259 (4.8% of coins) | 6 (6 weighted) | 2.2% vs 0.2% | $-5,088 |  | fail |
| H4a@T5/1% | 102 (1.0% of coins) | 5 (5 weighted) | 4.9% vs 0.4% | $-1,898 | 57 (1.0% of coins) | 3 (3 weighted) | 5.3% vs 0.2% | $-789 |  | fail |
| H4a@T5/0.1% | 20 (0.2% of coins) | 0 (0 weighted) | 0.0% vs 0.4% | $-871 | 8 (0.1% of coins) | 0 (0 weighted) | 0.0% vs 0.2% | $-308 |  | too few alerts |
| H4a@T5/5% | 460 (5.1% of coins) | 10 (10 weighted) | 2.0% vs 0.4% | $-11,387 | 241 (4.5% of coins) | 5 (5 weighted) | 2.0% vs 0.2% | $-5,116 |  | fail |
| H4b@T5/1% | 106 (1.1% of coins) | 3 (3 weighted) | 2.8% vs 0.4% | $-3,033 | 68 (1.2% of coins) | 1 (1 weighted) | 1.5% vs 0.2% | $-2,416 |  | fail |
| H4b@T5/0.1% | 20 (0.2% of coins) | 0 (0 weighted) | 0.0% vs 0.4% | $-950 | 10 (0.2% of coins) | 0 (0 weighted) | 0.0% vs 0.2% | $-473 |  | too few alerts |
| H4b@T5/5% | 466 (5.0% of coins) | 8 (8 weighted) | 1.6% vs 0.4% | $-12,936 | 255 (4.6% of coins) | 3 (3 weighted) | 1.2% vs 0.2% | $-7,201 |  | fail |
| H5@T5/1% | 83 (1.2% of coins) | 0 (0 weighted) | 0.0% vs 0.4% | $-3,433 | 35 (1.1% of coins) | 0 (0 weighted) | 0.0% vs 0.2% | $-1,284 |  | fail |
| H5@T5/0.1% | 12 (0.1% of coins) | 0 (0 weighted) | 0.0% vs 0.4% | $-469 | 3 (0.1% of coins) | 0 (0 weighted) | 0.0% vs 0.2% | $-144 |  | too few alerts |
| H5@T5/5% | 399 (4.7% of coins) | 9 (9 weighted) | 1.9% vs 0.4% | $-10,349 | 189 (4.1% of coins) | 3 (3 weighted) | 1.3% vs 0.2% | $-4,845 |  | fail |
| H6@T5 | 511 (11.1% of coins) | 9 (18 weighted) | 1.6% vs 0.4% | $-16,292 | 287 (9.1% of coins) | 5 (5 weighted) | 1.0% vs 0.2% | $-7,911 |  | fail |
| H7a@T5/1% | 234 (13.3% of coins) | 2 (2 weighted) | 0.2% vs 0.4% | $-16,561 | 153 (12.2% of coins) | 1 (1 weighted) | 0.1% vs 0.2% | $-7,668 |  | fail |
| H7a@T5/0.1% | 234 (13.3% of coins) | 2 (2 weighted) | 0.2% vs 0.4% | $-16,561 | 153 (12.2% of coins) | 1 (1 weighted) | 0.1% vs 0.2% | $-7,668 |  | fail |
| H7a@T5/5% | 234 (13.3% of coins) | 2 (2 weighted) | 0.2% vs 0.4% | $-16,561 | 153 (12.2% of coins) | 1 (1 weighted) | 0.1% vs 0.2% | $-7,668 |  | fail |
| H7b@T5/1% | 234 (13.3% of coins) | 2 (2 weighted) | 0.2% vs 0.4% | $-16,561 | 153 (12.2% of coins) | 1 (1 weighted) | 0.1% vs 0.2% | $-7,668 |  | fail |
| H7b@T5/0.1% | 234 (13.3% of coins) | 2 (2 weighted) | 0.2% vs 0.4% | $-16,561 | 153 (12.2% of coins) | 1 (1 weighted) | 0.1% vs 0.2% | $-7,668 |  | fail |
| H7b@T5/5% | 234 (13.3% of coins) | 2 (2 weighted) | 0.2% vs 0.4% | $-16,561 | 153 (12.2% of coins) | 1 (1 weighted) | 0.1% vs 0.2% | $-7,668 |  | fail |
| H8@T5/1% | 46 (4.0% of coins) | 0 (0 weighted) | 0.0% vs 0.4% | $-1,459 | 561 (40.1% of coins) | 6 (6 weighted) | 0.3% vs 0.2% | $-15,586 |  | fail |
| H8@T5/0.1% | 46 (4.0% of coins) | 0 (0 weighted) | 0.0% vs 0.4% | $-1,459 | 561 (40.1% of coins) | 6 (6 weighted) | 0.3% vs 0.2% | $-15,586 |  | fail |
| H8@T5/5% | 58 (4.5% of coins) | 0 (0 weighted) | 0.0% vs 0.4% | $-1,830 | 571 (40.7% of coins) | 6 (6 weighted) | 0.3% vs 0.2% | $-16,079 |  | fail |
| H9@T5 | 2323 (99.5% of coins) | 25 (34 weighted) | 0.3% vs 0.4% | $-79,186 | 1361 (99.7% of coins) | 12 (12 weighted) | 0.2% vs 0.2% | $-38,752 |  | fail |
| H10a@T5 | 11698 (32.4% of coins) | 21 (30 weighted) | 0.2% vs 0.1% | $-551,915 | 10374 (36.3% of coins) | 17 (17 weighted) | 0.1% vs 0.1% | $-492,364 |  | fail |
| H10b@T5 | 9420 (25.7% of coins) | 14 (23 weighted) | 0.2% vs 0.1% | $-447,094 | 8552 (29.6% of coins) | 14 (14 weighted) | 0.1% vs 0.1% | $-406,776 |  | fail |
| H11a@T5 | 34 (0.1% of coins) | 0 (0 weighted) | 0.0% vs 0.1% | $-1,076 | 17 (0.1% of coins) | 0 (0 weighted) | 0.0% vs 0.1% | $-542 |  | fail |
| H11b@T5 | 31 (0.1% of coins) | 0 (0 weighted) | 0.0% vs 0.1% | $-983 | 14 (0.0% of coins) | 0 (0 weighted) | 0.0% vs 0.1% | $-316 |  | fail |
| H11c@T5 | 34 (0.1% of coins) | 0 (0 weighted) | 0.0% vs 0.1% | $-1,076 | 17 (0.1% of coins) | 0 (0 weighted) | 0.0% vs 0.1% | $-542 |  | fail |
| H12a@T5 | 3237 (14.3% of coins) | 10 (10 weighted) | 0.2% vs 0.1% | $-148,586 | 2669 (13.7% of coins) | 4 (4 weighted) | 0.1% vs 0.1% | $-119,175 |  | fail |
| H12b@T5 | 1568 (6.8% of coins) | 6 (6 weighted) | 0.2% vs 0.1% | $-69,144 | 1101 (5.6% of coins) | 3 (3 weighted) | 0.2% vs 0.1% | $-46,750 |  | fail |
| H13lr@T5/1% | 53 (0.5% of coins) | 2 (2 weighted) | 3.8% vs 0.4% | $-1,044 | 20 (0.4% of coins) | 1 (1 weighted) | 5.0% vs 0.2% | $-198 |  | fail |
| H13lr@T5/0.1% | 7 (0.1% of coins) | 0 (0 weighted) | 0.0% vs 0.4% | $-250 | - | - | - | - |  | not carried to check B (the other model did better on check A) |
| H13lr@T5/5% | 349 (5.0% of coins) | 8 (8 weighted) | 1.6% vs 0.4% | $-10,752 | - | - | - | - |  | not carried to check B (the other model did better on check A) |
| H13gb@T5/1% | 42 (0.5% of coins) | 1 (1 weighted) | 2.0% vs 0.4% | $-1,473 | - | - | - | - |  | not carried to check B (the other model did better on check A) |
| H13gb@T5/0.1% | 1 (0.0% of coins) | 0 (0 weighted) | 0.0% vs 0.4% | $-45 | 0 (0.0% of coins) | 0 (0 weighted) | - vs 0.2% | $0 |  | too few alerts |
| H13gb@T5/5% | 467 (5.4% of coins) | 11 (11 weighted) | 2.0% vs 0.4% | $-10,909 | 242 (4.5% of coins) | 6 (6 weighted) | 2.4% vs 0.2% | $-3,826 |  | fail |

## Alert at 10 minutes after launch

| Try | A alerts | A runners | A hit vs base | A paper $ | B alerts | B runners | B hit vs base | B paper $ | Lottery | Verdict |
|---|---|---|---|---|---|---|---|---|---|---|
| H1@T10/1% | 82 (1.9% of coins) | 0 (0 weighted) | 0.0% vs 0.2% | $-5,205 | 36 (1.2% of coins) | 1 (1 weighted) | 1.4% vs 0.2% | $-669 |  | fail |
| H1@T10/0.1% | 4 (0.1% of coins) | 0 (0 weighted) | 0.0% vs 0.2% | $-431 | 1 (0.0% of coins) | 0 (0 weighted) | 0.0% vs 0.2% | $-44 |  | too few alerts |
| H1@T10/5% | 362 (6.1% of coins) | 1 (1 weighted) | 0.2% vs 0.2% | $-14,533 | 194 (4.6% of coins) | 5 (5 weighted) | 1.8% vs 0.2% | $-3,429 |  | fail |
| H2a@T10/1% | 973 (33.5% of coins) | 12 (12 weighted) | 0.4% vs 0.2% | $-19,353 | 563 (29.1% of coins) | 4 (4 weighted) | 0.2% vs 0.2% | $-10,136 |  | fail |
| H2a@T10/0.1% | 973 (33.5% of coins) | 12 (12 weighted) | 0.4% vs 0.2% | $-19,353 | 563 (29.1% of coins) | 4 (4 weighted) | 0.2% vs 0.2% | $-10,136 |  | fail |
| H2a@T10/5% | 973 (33.5% of coins) | 12 (12 weighted) | 0.4% vs 0.2% | $-19,353 | 563 (29.1% of coins) | 4 (4 weighted) | 0.2% vs 0.2% | $-10,136 |  | fail |
| H2b@T10/1% | 306 (8.1% of coins) | 2 (2 weighted) | 0.2% vs 0.2% | $-7,579 | 203 (6.6% of coins) | 2 (2 weighted) | 0.5% vs 0.2% | $-3,496 |  | fail |
| H2b@T10/0.1% | 306 (8.1% of coins) | 2 (2 weighted) | 0.2% vs 0.2% | $-7,579 | 203 (6.6% of coins) | 2 (2 weighted) | 0.5% vs 0.2% | $-3,496 |  | fail |
| H2b@T10/5% | 306 (8.1% of coins) | 2 (2 weighted) | 0.2% vs 0.2% | $-7,579 | 203 (6.6% of coins) | 2 (2 weighted) | 0.5% vs 0.2% | $-3,496 |  | fail |
| H3@T10/1% | 96 (0.9% of coins) | 0 (0 weighted) | 0.0% vs 0.2% | $-3,051 | 76 (1.3% of coins) | 1 (1 weighted) | 1.3% vs 0.2% | $-2,179 |  | fail |
| H3@T10/0.1% | 25 (0.2% of coins) | 0 (0 weighted) | 0.0% vs 0.2% | $-925 | 21 (0.3% of coins) | 1 (1 weighted) | 4.8% vs 0.2% | $-265 |  | too few alerts |
| H3@T10/5% | 426 (4.6% of coins) | 7 (7 weighted) | 1.5% vs 0.2% | $-8,316 | 267 (4.4% of coins) | 4 (4 weighted) | 1.5% vs 0.2% | $-4,954 |  | fail |
| H4a@T10/1% | 106 (1.0% of coins) | 0 (0 weighted) | 0.0% vs 0.2% | $-4,115 | 64 (1.2% of coins) | 0 (0 weighted) | 0.0% vs 0.2% | $-2,660 |  | fail |
| H4a@T10/0.1% | 10 (0.1% of coins) | 0 (0 weighted) | 0.0% vs 0.2% | $-448 | 14 (0.2% of coins) | 0 (0 weighted) | 0.0% vs 0.2% | $-550 |  | too few alerts |
| H4a@T10/5% | 474 (6.2% of coins) | 4 (4 weighted) | 0.6% vs 0.2% | $-13,882 | 244 (4.6% of coins) | 4 (4 weighted) | 1.4% vs 0.2% | $-5,915 |  | fail |
| H4b@T10/1% | 99 (1.0% of coins) | 1 (1 weighted) | 1.0% vs 0.2% | $-3,569 | 78 (1.4% of coins) | 1 (1 weighted) | 1.1% vs 0.2% | $-2,743 |  | fail |
| H4b@T10/0.1% | 13 (0.1% of coins) | 0 (0 weighted) | 0.0% vs 0.2% | $-601 | 9 (0.1% of coins) | 1 (1 weighted) | 11.1% vs 0.2% | $86 | yes | too few alerts |
| H4b@T10/5% | 430 (5.6% of coins) | 2 (2 weighted) | 0.3% vs 0.2% | $-13,664 | 255 (5.4% of coins) | 6 (6 weighted) | 1.8% vs 0.2% | $-5,586 |  | fail |
| H5@T10/1% | 68 (1.0% of coins) | 1 (1 weighted) | 1.0% vs 0.2% | $-1,927 | 34 (1.0% of coins) | 0 (0 weighted) | 0.0% vs 0.2% | $-1,156 |  | fail |
| H5@T10/0.1% | 9 (0.1% of coins) | 0 (0 weighted) | 0.0% vs 0.2% | $-210 | 3 (0.0% of coins) | 0 (0 weighted) | 0.0% vs 0.2% | $-89 |  | too few alerts |
| H5@T10/5% | 435 (5.2% of coins) | 8 (8 weighted) | 1.5% vs 0.2% | $-11,412 | 246 (4.7% of coins) | 4 (4 weighted) | 1.4% vs 0.2% | $-5,640 |  | fail |
| H6@T10 | 430 (9.2% of coins) | 4 (4 weighted) | 0.4% vs 0.2% | $-17,555 | 252 (8.0% of coins) | 5 (5 weighted) | 1.0% vs 0.2% | $-5,886 |  | fail |
| H7a@T10/1% | 267 (13.7% of coins) | 2 (2 weighted) | 0.1% vs 0.2% | $-16,989 | 191 (12.7% of coins) | 0 (0 weighted) | 0.0% vs 0.2% | $-8,610 |  | fail |
| H7a@T10/0.1% | 267 (13.7% of coins) | 2 (2 weighted) | 0.1% vs 0.2% | $-16,989 | 191 (12.7% of coins) | 0 (0 weighted) | 0.0% vs 0.2% | $-8,610 |  | fail |
| H7a@T10/5% | 267 (13.7% of coins) | 2 (2 weighted) | 0.1% vs 0.2% | $-16,989 | 191 (12.7% of coins) | 0 (0 weighted) | 0.0% vs 0.2% | $-8,610 |  | fail |
| H7b@T10/1% | 267 (13.7% of coins) | 2 (2 weighted) | 0.1% vs 0.2% | $-16,989 | 191 (12.7% of coins) | 0 (0 weighted) | 0.0% vs 0.2% | $-8,610 |  | fail |
| H7b@T10/0.1% | 267 (13.7% of coins) | 2 (2 weighted) | 0.1% vs 0.2% | $-16,989 | 191 (12.7% of coins) | 0 (0 weighted) | 0.0% vs 0.2% | $-8,610 |  | fail |
| H7b@T10/5% | 267 (13.7% of coins) | 2 (2 weighted) | 0.1% vs 0.2% | $-16,989 | 191 (12.7% of coins) | 0 (0 weighted) | 0.0% vs 0.2% | $-8,610 |  | fail |
| H8@T10/1% | 50 (4.0% of coins) | 0 (0 weighted) | 0.0% vs 0.2% | $-1,555 | 667 (42.8% of coins) | 6 (6 weighted) | 0.2% vs 0.2% | $-16,141 |  | fail |
| H8@T10/0.1% | 50 (4.0% of coins) | 0 (0 weighted) | 0.0% vs 0.2% | $-1,555 | 667 (42.8% of coins) | 6 (6 weighted) | 0.2% vs 0.2% | $-16,141 |  | fail |
| H8@T10/5% | 67 (4.5% of coins) | 0 (0 weighted) | 0.0% vs 0.2% | $-2,047 | 681 (43.0% of coins) | 6 (6 weighted) | 0.2% vs 0.2% | $-16,518 |  | fail |
| H9@T10 | 2423 (99.5% of coins) | 18 (18 weighted) | 0.2% vs 0.2% | $-75,291 | 1500 (99.8% of coins) | 13 (13 weighted) | 0.2% vs 0.2% | $-36,523 |  | fail |
| H10a@T10 | 11699 (32.4% of coins) | 14 (14 weighted) | 0.1% vs 0.1% | $-551,340 | 10374 (36.3% of coins) | 16 (16 weighted) | 0.1% vs 0.1% | $-489,671 |  | fail |
| H10b@T10 | 9421 (25.7% of coins) | 12 (12 weighted) | 0.1% vs 0.1% | $-445,740 | 8552 (29.6% of coins) | 12 (12 weighted) | 0.1% vs 0.1% | $-405,052 |  | fail |
| H11a@T10 | 90 (0.2% of coins) | 2 (2 weighted) | 2.2% vs 0.1% | $-1,332 | 37 (0.1% of coins) | 1 (1 weighted) | 2.2% vs 0.1% | $-492 |  | fail |
| H11b@T10 | 75 (0.2% of coins) | 0 (0 weighted) | 0.0% vs 0.1% | $-1,830 | 29 (0.1% of coins) | 1 (1 weighted) | 3.4% vs 0.1% | $-248 |  | fail |
| H11c@T10 | 91 (0.2% of coins) | 2 (2 weighted) | 2.2% vs 0.1% | $-1,368 | 37 (0.1% of coins) | 1 (1 weighted) | 2.2% vs 0.1% | $-492 |  | fail |
| H12a@T10 | 3237 (14.3% of coins) | 10 (10 weighted) | 0.2% vs 0.1% | $-143,317 | 2669 (13.7% of coins) | 4 (4 weighted) | 0.1% vs 0.1% | $-117,140 |  | fail |
| H12b@T10 | 1568 (6.8% of coins) | 8 (8 weighted) | 0.3% vs 0.1% | $-65,517 | 1101 (5.6% of coins) | 2 (2 weighted) | 0.1% vs 0.1% | $-45,865 |  | fail |
| H13lr@T10/1% | 84 (1.1% of coins) | 2 (2 weighted) | 1.8% vs 0.2% | $-2,351 | - | - | - | - |  | not carried to check B (the other model did better on check A) |
| H13lr@T10/0.1% | 23 (0.3% of coins) | 1 (1 weighted) | 3.1% vs 0.2% | $-574 | 16 (0.4% of coins) | 0 (0 weighted) | 0.0% vs 0.2% | $-524 |  | too few alerts |
| H13lr@T10/5% | 332 (5.3% of coins) | 4 (4 weighted) | 0.7% vs 0.2% | $-11,921 | - | - | - | - |  | not carried to check B (the other model did better on check A) |
| H13gb@T10/1% | 85 (0.8% of coins) | 4 (4 weighted) | 4.7% vs 0.2% | $-1,066 | 46 (0.8% of coins) | 0 (0 weighted) | 0.0% vs 0.2% | $-1,365 |  | fail |
| H13gb@T10/0.1% | 5 (0.0% of coins) | 0 (0 weighted) | 0.0% vs 0.2% | $-175 | - | - | - | - |  | not carried to check B (the other model did better on check A) |
| H13gb@T10/5% | 476 (5.4% of coins) | 11 (11 weighted) | 2.0% vs 0.2% | $-10,879 | 251 (4.3% of coins) | 7 (7 weighted) | 2.7% vs 0.2% | $-3,569 |  | fail |

## Warning idea H12c (serial launchers: 5+ earlier launches, none graduated; expected to run LESS)

| Moment | Period | Coins marked | Runners | Hit vs base |
|---|---|---|---|---|
| 2 min | checkA | 23195 (55.2% of coins) | 6 (6 weighted) | 0.0% vs 0.1% |
| 2 min | checkB | 17582 (55.4% of coins) | 4 (4 weighted) | 0.0% vs 0.1% |
| 5 min | checkA | 23195 (55.2% of coins) | 3 (3 weighted) | 0.0% vs 0.1% |
| 5 min | checkB | 17586 (55.4% of coins) | 1 (1 weighted) | 0.0% vs 0.1% |
| 10 min | checkA | 23197 (55.2% of coins) | 3 (3 weighted) | 0.0% vs 0.1% |
| 10 min | checkB | 17586 (55.4% of coins) | 1 (1 weighted) | 0.0% vs 0.1% |
