# Lab report: freeze 20261019-212358-5dd3

Real coins.

- Learned on coins launched 15 Oct 19:50 UTC to 17 Oct 16:30 UTC; check A 17 Oct 16:30 UTC to 18 Oct 07:24 UTC; check B 18 Oct 07:24 UTC to 18 Oct 22:17 UTC.
- Frozen 19 Oct 2026 21:24 (code unknown); checked 19 Oct 2026 21:24.
- freezes checked before this one: 0 (every look is logged in lab_log.jsonl).
- Tries: 135. Passed the bar: 0 -> none, so **no alerts**.
- The bar, on BOTH checks: at least 30 alerts; at least 1 runner in 20 (weighted); the $50-per-alert paper test not losing money; 3+ winning coins (owner, 16 Oct); and runners clearly above the base rate (not luck, p < 0.05). "too few alerts" and "too few winning coins" mean not enough data yet (wait for more days), not that the idea failed. A lottery mark means the top 2 coins made more than half the paper profit. Alerts show their real share of coins; winning coins also show the weighted count.

## Alert at 2 minutes after launch

| Try | A alerts | A runners | A hit vs base | A paper $ | B alerts | B runners | B hit vs base | B paper $ | Lottery | Verdict |
|---|---|---|---|---|---|---|---|---|---|---|
| H1@T2/1% | 33 (1.7% of coins) | 0 (0 weighted) | 0.0% vs 1.1% | $-2,202 | 20 (1.0% of coins) | 0 (0 weighted) | 0.0% vs 0.9% | $-1,291 |  | fail |
| H1@T2/0.1% | 3 (0.1% of coins) | 0 (0 weighted) | 0.0% vs 1.1% | $-142 | 5 (0.2% of coins) | 0 (0 weighted) | 0.0% vs 0.9% | $-236 |  | too few alerts |
| H1@T2/5% | 99 (5.2% of coins) | 2 (2 weighted) | 1.3% vs 1.1% | $-4,086 | 77 (4.0% of coins) | 2 (2 weighted) | 1.8% vs 0.9% | $-2,167 |  | fail |
| H2a@T2/1% | 303 (30.9% of coins) | 7 (7 weighted) | 0.8% vs 1.1% | $-9,649 | 275 (35.1% of coins) | 6 (15 weighted) | 1.5% vs 0.9% | $-4,818 |  | fail |
| H2a@T2/0.1% | 303 (30.9% of coins) | 7 (7 weighted) | 0.8% vs 1.1% | $-9,649 | 275 (35.1% of coins) | 6 (15 weighted) | 1.5% vs 0.9% | $-4,818 |  | fail |
| H2a@T2/5% | 303 (30.9% of coins) | 7 (7 weighted) | 0.8% vs 1.1% | $-9,649 | 275 (35.1% of coins) | 6 (15 weighted) | 1.5% vs 0.9% | $-4,818 |  | fail |
| H2b@T2/1% | 97 (6.9% of coins) | 0 (0 weighted) | 0.0% vs 1.1% | $-4,387 | 71 (3.5% of coins) | 1 (1 weighted) | 1.0% vs 0.9% | $-2,537 |  | fail |
| H2b@T2/0.1% | 97 (6.9% of coins) | 0 (0 weighted) | 0.0% vs 1.1% | $-4,387 | 71 (3.5% of coins) | 1 (1 weighted) | 1.0% vs 0.9% | $-2,537 |  | fail |
| H2b@T2/5% | 97 (6.9% of coins) | 0 (0 weighted) | 0.0% vs 1.1% | $-4,387 | 71 (3.5% of coins) | 1 (1 weighted) | 1.0% vs 0.9% | $-2,537 |  | fail |
| H3@T2/1% | 23 (0.8% of coins) | 0 (0 weighted) | 0.0% vs 1.1% | $-952 | 21 (1.1% of coins) | 0 (0 weighted) | 0.0% vs 0.9% | $-881 |  | too few alerts |
| H3@T2/0.1% | 0 (0.0% of coins) | 0 (0 weighted) | - vs 1.1% | $0 | 1 (0.0% of coins) | 0 (0 weighted) | 0.0% vs 0.9% | $-43 |  | too few alerts |
| H3@T2/5% | 99 (3.3% of coins) | 2 (2 weighted) | 2.0% vs 1.1% | $-2,642 | 73 (3.6% of coins) | 2 (2 weighted) | 2.0% vs 0.9% | $-1,973 |  | fail |
| H4a@T2/1% | 14 (0.5% of coins) | 0 (0 weighted) | 0.0% vs 1.1% | $-439 | 14 (0.5% of coins) | 0 (0 weighted) | 0.0% vs 0.9% | $-522 |  | too few alerts |
| H4a@T2/0.1% | 0 (0.0% of coins) | 0 (0 weighted) | - vs 1.1% | $0 | 2 (0.1% of coins) | 0 (0 weighted) | 0.0% vs 0.9% | $-92 |  | too few alerts |
| H4a@T2/5% | 130 (5.0% of coins) | 5 (5 weighted) | 3.4% vs 1.1% | $-3,170 | 88 (4.4% of coins) | 2 (2 weighted) | 1.6% vs 0.9% | $-2,805 |  | fail |
| H4b@T2/1% | 30 (1.0% of coins) | 0 (0 weighted) | 0.0% vs 1.1% | $-1,379 | 19 (0.7% of coins) | 0 (0 weighted) | 0.0% vs 0.9% | $-869 |  | fail |
| H4b@T2/0.1% | 0 (0.0% of coins) | 0 (0 weighted) | - vs 1.1% | $0 | 1 (0.0% of coins) | 0 (0 weighted) | 0.0% vs 0.9% | $-31 |  | too few alerts |
| H4b@T2/5% | 130 (4.7% of coins) | 1 (1 weighted) | 0.7% vs 1.1% | $-5,150 | 103 (4.6% of coins) | 3 (3 weighted) | 2.3% vs 0.9% | $-2,924 |  | fail |
| H5@T2/1% | 14 (0.5% of coins) | 0 (0 weighted) | 0.0% vs 1.1% | $-614 | 9 (0.3% of coins) | 0 (0 weighted) | 0.0% vs 0.9% | $-364 |  | too few alerts |
| H5@T2/0.1% | 1 (0.0% of coins) | 0 (0 weighted) | 0.0% vs 1.1% | $-46 | 0 (0.0% of coins) | 0 (0 weighted) | - vs 0.9% | $0 |  | too few alerts |
| H5@T2/5% | 128 (4.3% of coins) | 6 (6 weighted) | 4.7% vs 1.1% | $-1,931 | 104 (4.3% of coins) | 4 (4 weighted) | 3.3% vs 0.9% | $-1,894 |  | fail |
| H6@T2 | 177 (14.2% of coins) | 7 (7 weighted) | 1.7% vs 1.1% | $-6,677 | 171 (13.5% of coins) | 8 (8 weighted) | 2.1% vs 0.9% | $-5,625 |  | fail |
| H7a@T2/1% | 45 (7.9% of coins) | 4 (4 weighted) | 1.7% vs 1.1% | $-1,764 | 45 (8.0% of coins) | 2 (2 weighted) | 0.9% vs 0.9% | $-2,701 |  | fail |
| H7a@T2/0.1% | 45 (7.9% of coins) | 4 (4 weighted) | 1.7% vs 1.1% | $-1,764 | 45 (8.0% of coins) | 2 (2 weighted) | 0.9% vs 0.9% | $-2,701 |  | fail |
| H7a@T2/5% | 45 (7.9% of coins) | 4 (4 weighted) | 1.7% vs 1.1% | $-1,764 | 45 (8.0% of coins) | 2 (2 weighted) | 0.9% vs 0.9% | $-2,701 |  | fail |
| H7b@T2/1% | 45 (7.9% of coins) | 4 (4 weighted) | 1.7% vs 1.1% | $-1,764 | 45 (8.0% of coins) | 2 (2 weighted) | 0.9% vs 0.9% | $-2,701 |  | fail |
| H7b@T2/0.1% | 45 (7.9% of coins) | 4 (4 weighted) | 1.7% vs 1.1% | $-1,764 | 45 (8.0% of coins) | 2 (2 weighted) | 0.9% vs 0.9% | $-2,701 |  | fail |
| H7b@T2/5% | 45 (7.9% of coins) | 4 (4 weighted) | 1.7% vs 1.1% | $-1,764 | 45 (8.0% of coins) | 2 (2 weighted) | 0.9% vs 0.9% | $-2,701 |  | fail |
| H8@T2/1% | 9 (2.7% of coins) | 0 (0 weighted) | 0.0% vs 1.1% | $-318 | 14 (4.7% of coins) | 0 (0 weighted) | 0.0% vs 0.9% | $-933 |  | too few alerts |
| H8@T2/0.1% | 9 (2.7% of coins) | 0 (0 weighted) | 0.0% vs 1.1% | $-318 | 14 (4.7% of coins) | 0 (0 weighted) | 0.0% vs 0.9% | $-933 |  | too few alerts |
| H8@T2/5% | 12 (3.1% of coins) | 1 (1 weighted) | 1.1% vs 1.1% | $-238 | 14 (4.7% of coins) | 0 (0 weighted) | 0.0% vs 0.9% | $-933 |  | too few alerts |
| H9@T2 | 717 (98.8% of coins) | 22 (31 weighted) | 1.1% vs 1.1% | $-20,650 | 663 (99.3% of coins) | 17 (26 weighted) | 0.9% vs 0.9% | $-17,882 |  | fail |
| H10a@T2 | 4620 (41.1% of coins) | 22 (40 weighted) | 0.7% vs 0.3% | $-214,603 | 4746 (38.5% of coins) | 19 (19 weighted) | 0.3% vs 0.2% | $-224,430 |  | fail |
| H10b@T2 | 3781 (33.0% of coins) | 16 (34 weighted) | 0.7% vs 0.3% | $-175,838 | 3861 (30.7% of coins) | 17 (17 weighted) | 0.3% vs 0.2% | $-183,045 |  | fail |
| H11a@T2 | 2 (0.0% of coins) | 0 (0 weighted) | 0.0% vs 0.3% | $-76 | 0 (0.0% of coins) | 0 (0 weighted) | - vs 0.2% | $0 |  | too few alerts |
| H11b@T2 | 2 (0.0% of coins) | 0 (0 weighted) | 0.0% vs 0.3% | $-76 | 0 (0.0% of coins) | 0 (0 weighted) | - vs 0.2% | $0 |  | too few alerts |
| H11c@T2 | 2 (0.0% of coins) | 0 (0 weighted) | 0.0% vs 0.3% | $-76 | 0 (0.0% of coins) | 0 (0 weighted) | - vs 0.2% | $0 |  | too few alerts |
| H12a@T2 | 782 (11.8% of coins) | 14 (23 weighted) | 1.3% vs 0.3% | $-31,399 | 943 (12.2% of coins) | 8 (17 weighted) | 0.9% vs 0.2% | $-38,967 |  | fail |
| H12b@T2 | 306 (5.1% of coins) | 7 (16 weighted) | 2.1% vs 0.3% | $-12,031 | 294 (3.8% of coins) | 4 (13 weighted) | 2.1% vs 0.2% | $-8,418 |  | fail |
| H13lr@T2/1% | 35 (2.7% of coins) | 2 (2 weighted) | 2.5% vs 1.1% | $-891 | 14 (1.1% of coins) | 2 (2 weighted) | 6.2% vs 0.9% | $6 | yes | fail |
| H13lr@T2/0.1% | 7 (1.1% of coins) | 2 (2 weighted) | 5.9% vs 1.1% | $205 | 1 (0.4% of coins) | 0 (0 weighted) | 0.0% vs 0.9% | $-66 | yes | too few alerts |
| H13lr@T2/5% | 143 (10.0% of coins) | 5 (5 weighted) | 1.7% vs 1.1% | $-5,487 | - | - | - | - |  | not carried to check B (the other model did better on check A) |
| H13gb@T2/1% | 28 (3.4% of coins) | 1 (1 weighted) | 1.0% vs 1.1% | $-1,845 | - | - | - | - |  | not carried to check B (the other model did better on check A) |
| H13gb@T2/0.1% | 4 (0.4% of coins) | 0 (0 weighted) | 0.0% vs 1.1% | $-167 | - | - | - | - |  | not carried to check B (the other model did better on check A) |
| H13gb@T2/5% | 90 (8.2% of coins) | 6 (6 weighted) | 2.5% vs 1.1% | $-3,042 | 91 (7.7% of coins) | 3 (3 weighted) | 1.4% vs 0.9% | $-2,472 |  | fail |

## Alert at 5 minutes after launch

| Try | A alerts | A runners | A hit vs base | A paper $ | B alerts | B runners | B hit vs base | B paper $ | Lottery | Verdict |
|---|---|---|---|---|---|---|---|---|---|---|
| H1@T5/1% | 20 (0.8% of coins) | 0 (0 weighted) | 0.0% vs 1.2% | $-830 | 26 (0.9% of coins) | 1 (1 weighted) | 2.9% vs 0.9% | $-975 |  | too few alerts |
| H1@T5/0.1% | 4 (0.1% of coins) | 0 (0 weighted) | 0.0% vs 1.2% | $-190 | 5 (0.1% of coins) | 0 (0 weighted) | 0.0% vs 0.9% | $-198 |  | too few alerts |
| H1@T5/5% | 113 (4.4% of coins) | 1 (10 weighted) | 6.0% vs 1.2% | $-30 | 148 (5.1% of coins) | 3 (3 weighted) | 1.5% vs 0.9% | $-3,655 |  | fail |
| H2a@T5/1% | 314 (24.9% of coins) | 3 (12 weighted) | 1.3% vs 1.2% | $-4,770 | 337 (30.9% of coins) | 7 (16 weighted) | 1.3% vs 0.9% | $-4,097 |  | fail |
| H2a@T5/0.1% | 314 (24.9% of coins) | 3 (12 weighted) | 1.3% vs 1.2% | $-4,770 | 337 (30.9% of coins) | 7 (16 weighted) | 1.3% vs 0.9% | $-4,097 |  | fail |
| H2a@T5/5% | 314 (24.9% of coins) | 3 (12 weighted) | 1.3% vs 1.2% | $-4,770 | 337 (30.9% of coins) | 7 (16 weighted) | 1.3% vs 0.9% | $-4,097 |  | fail |
| H2b@T5/1% | 101 (5.6% of coins) | 0 (0 weighted) | 0.0% vs 1.2% | $-3,511 | 93 (4.0% of coins) | 2 (2 weighted) | 1.3% vs 0.9% | $-2,474 |  | fail |
| H2b@T5/0.1% | 101 (5.6% of coins) | 0 (0 weighted) | 0.0% vs 1.2% | $-3,511 | 93 (4.0% of coins) | 2 (2 weighted) | 1.3% vs 0.9% | $-2,474 |  | fail |
| H2b@T5/5% | 101 (5.6% of coins) | 0 (0 weighted) | 0.0% vs 1.2% | $-3,511 | 93 (4.0% of coins) | 2 (2 weighted) | 1.3% vs 0.9% | $-2,474 |  | fail |
| H3@T5/1% | 37 (1.0% of coins) | 0 (0 weighted) | 0.0% vs 1.2% | $-1,421 | 32 (0.8% of coins) | 1 (1 weighted) | 3.1% vs 0.9% | $-657 |  | fail |
| H3@T5/0.1% | 1 (0.0% of coins) | 0 (0 weighted) | 0.0% vs 1.2% | $-47 | 1 (0.0% of coins) | 0 (0 weighted) | 0.0% vs 0.9% | $-46 |  | too few alerts |
| H3@T5/5% | 150 (4.0% of coins) | 4 (4 weighted) | 2.7% vs 1.2% | $-3,099 | 136 (3.9% of coins) | 5 (5 weighted) | 3.2% vs 0.9% | $-1,931 |  | fail |
| H4a@T5/1% | 27 (0.7% of coins) | 0 (0 weighted) | 0.0% vs 1.2% | $-1,022 | 37 (0.9% of coins) | 1 (1 weighted) | 2.7% vs 0.9% | $-938 |  | fail |
| H4a@T5/0.1% | 4 (0.1% of coins) | 0 (0 weighted) | 0.0% vs 1.2% | $-191 | 6 (0.2% of coins) | 0 (0 weighted) | 0.0% vs 0.9% | $-189 |  | too few alerts |
| H4a@T5/5% | 177 (4.7% of coins) | 4 (4 weighted) | 2.3% vs 1.2% | $-3,571 | 188 (4.8% of coins) | 5 (5 weighted) | 2.7% vs 0.9% | $-3,606 |  | fail |
| H4b@T5/1% | 33 (0.9% of coins) | 0 (0 weighted) | 0.0% vs 1.2% | $-1,345 | 39 (1.0% of coins) | 1 (1 weighted) | 2.6% vs 0.9% | $-1,063 |  | fail |
| H4b@T5/0.1% | 5 (0.1% of coins) | 0 (0 weighted) | 0.0% vs 1.2% | $-237 | 7 (0.2% of coins) | 0 (0 weighted) | 0.0% vs 0.9% | $-228 |  | too few alerts |
| H4b@T5/5% | 172 (4.6% of coins) | 2 (2 weighted) | 1.2% vs 1.2% | $-4,877 | 190 (5.0% of coins) | 5 (5 weighted) | 2.5% vs 0.9% | $-4,066 |  | fail |
| H5@T5/1% | 31 (0.8% of coins) | 0 (0 weighted) | 0.0% vs 1.2% | $-1,260 | 33 (0.8% of coins) | 3 (3 weighted) | 9.1% vs 0.9% | $171 | yes | fail |
| H5@T5/0.1% | 5 (0.1% of coins) | 0 (0 weighted) | 0.0% vs 1.2% | $-228 | 3 (0.1% of coins) | 0 (0 weighted) | 0.0% vs 0.9% | $-136 |  | too few alerts |
| H5@T5/5% | 169 (4.7% of coins) | 5 (5 weighted) | 2.8% vs 1.2% | $-4,034 | 158 (4.2% of coins) | 4 (4 weighted) | 2.4% vs 0.9% | $-3,320 |  | fail |
| H6@T5 | 203 (12.1% of coins) | 5 (5 weighted) | 1.1% vs 1.2% | $-6,970 | 265 (13.3% of coins) | 9 (9 weighted) | 1.7% vs 0.9% | $-6,364 |  | fail |
| H7a@T5/1% | 98 (13.6% of coins) | 5 (5 weighted) | 1.0% vs 1.2% | $-3,616 | 97 (12.0% of coins) | 2 (2 weighted) | 0.4% vs 0.9% | $-5,104 |  | fail |
| H7a@T5/0.1% | 98 (13.6% of coins) | 5 (5 weighted) | 1.0% vs 1.2% | $-3,616 | 97 (12.0% of coins) | 2 (2 weighted) | 0.4% vs 0.9% | $-5,104 |  | fail |
| H7a@T5/5% | 98 (13.6% of coins) | 5 (5 weighted) | 1.0% vs 1.2% | $-3,616 | 97 (12.0% of coins) | 2 (2 weighted) | 0.4% vs 0.9% | $-5,104 |  | fail |
| H7b@T5/1% | 98 (13.6% of coins) | 5 (5 weighted) | 1.0% vs 1.2% | $-3,616 | 97 (12.0% of coins) | 2 (2 weighted) | 0.4% vs 0.9% | $-5,104 |  | fail |
| H7b@T5/0.1% | 98 (13.6% of coins) | 5 (5 weighted) | 1.0% vs 1.2% | $-3,616 | 97 (12.0% of coins) | 2 (2 weighted) | 0.4% vs 0.9% | $-5,104 |  | fail |
| H7b@T5/5% | 98 (13.6% of coins) | 5 (5 weighted) | 1.0% vs 1.2% | $-3,616 | 97 (12.0% of coins) | 2 (2 weighted) | 0.4% vs 0.9% | $-5,104 |  | fail |
| H8@T5/1% | 16 (3.8% of coins) | 0 (0 weighted) | 0.0% vs 1.2% | $-442 | 16 (3.6% of coins) | 0 (0 weighted) | 0.0% vs 0.9% | $-779 |  | too few alerts |
| H8@T5/0.1% | 16 (3.8% of coins) | 0 (0 weighted) | 0.0% vs 1.2% | $-442 | 16 (3.6% of coins) | 0 (0 weighted) | 0.0% vs 0.9% | $-779 |  | too few alerts |
| H8@T5/5% | 16 (3.8% of coins) | 0 (0 weighted) | 0.0% vs 1.2% | $-442 | 16 (3.6% of coins) | 0 (0 weighted) | 0.0% vs 0.9% | $-779 |  | too few alerts |
| H9@T5 | 868 (98.2% of coins) | 19 (46 weighted) | 1.2% vs 1.2% | $-18,156 | 956 (99.3% of coins) | 25 (34 weighted) | 0.9% vs 0.9% | $-19,877 |  | fail |
| H10a@T5 | 4621 (41.1% of coins) | 15 (42 weighted) | 0.7% vs 0.3% | $-209,055 | 4747 (38.5% of coins) | 17 (17 weighted) | 0.3% vs 0.2% | $-221,428 |  | fail |
| H10b@T5 | 3782 (33.0% of coins) | 11 (38 weighted) | 0.8% vs 0.3% | $-170,692 | 3862 (30.7% of coins) | 14 (14 weighted) | 0.3% vs 0.2% | $-181,144 |  | fail |
| H11a@T5 | 15 (0.1% of coins) | 0 (0 weighted) | 0.0% vs 0.3% | $-532 | 12 (0.1% of coins) | 0 (0 weighted) | 0.0% vs 0.2% | $-365 |  | too few alerts |
| H11b@T5 | 13 (0.1% of coins) | 0 (0 weighted) | 0.0% vs 0.3% | $-456 | 10 (0.1% of coins) | 0 (0 weighted) | 0.0% vs 0.2% | $-291 |  | too few alerts |
| H11c@T5 | 15 (0.1% of coins) | 0 (0 weighted) | 0.0% vs 0.3% | $-532 | 12 (0.1% of coins) | 0 (0 weighted) | 0.0% vs 0.2% | $-365 |  | too few alerts |
| H12a@T5 | 782 (11.8% of coins) | 9 (27 weighted) | 1.5% vs 0.3% | $-27,666 | 943 (12.2% of coins) | 10 (19 weighted) | 1.0% vs 0.2% | $-35,815 |  | fail |
| H12b@T5 | 306 (5.1% of coins) | 3 (12 weighted) | 1.6% vs 0.3% | $-12,675 | 294 (3.8% of coins) | 4 (13 weighted) | 2.1% vs 0.2% | $-7,411 |  | fail |
| H13lr@T5/1% | 52 (1.4% of coins) | 3 (3 weighted) | 5.8% vs 1.2% | $-601 | - | - | - | - |  | not carried to check B (the other model did better on check A) |
| H13lr@T5/0.1% | 6 (0.2% of coins) | 0 (0 weighted) | 0.0% vs 1.2% | $-210 | - | - | - | - |  | not carried to check B (the other model did better on check A) |
| H13lr@T5/5% | 210 (7.5% of coins) | 9 (18 weighted) | 6.4% vs 1.2% | $-4,223 | 208 (6.4% of coins) | 10 (10 weighted) | 4.0% vs 0.9% | $-3,863 |  | fail |
| H13gb@T5/1% | 45 (1.2% of coins) | 4 (4 weighted) | 8.9% vs 1.2% | $-274 | 54 (1.8% of coins) | 6 (6 weighted) | 8.3% vs 0.9% | $-90 |  | fail |
| H13gb@T5/0.1% | 1 (0.0% of coins) | 0 (0 weighted) | 0.0% vs 1.2% | $-46 | 2 (0.1% of coins) | 0 (0 weighted) | 0.0% vs 0.9% | $9 | yes | too few alerts |
| H13gb@T5/5% | 188 (6.9% of coins) | 7 (7 weighted) | 2.7% vs 1.2% | $-4,316 | - | - | - | - |  | not carried to check B (the other model did better on check A) |

## Alert at 10 minutes after launch

| Try | A alerts | A runners | A hit vs base | A paper $ | B alerts | B runners | B hit vs base | B paper $ | Lottery | Verdict |
|---|---|---|---|---|---|---|---|---|---|---|
| H1@T10/1% | 21 (0.8% of coins) | 0 (0 weighted) | 0.0% vs 0.6% | $-895 | 23 (0.8% of coins) | 0 (0 weighted) | 0.0% vs 0.9% | $-1,068 |  | too few alerts |
| H1@T10/0.1% | 0 (0.0% of coins) | 0 (0 weighted) | - vs 0.6% | $0 | 3 (0.1% of coins) | 0 (0 weighted) | 0.0% vs 0.9% | $-145 |  | too few alerts |
| H1@T10/5% | 126 (5.5% of coins) | 0 (0 weighted) | 0.0% vs 0.6% | $-5,142 | 127 (4.4% of coins) | 3 (3 weighted) | 1.7% vs 0.9% | $-3,063 |  | fail |
| H2a@T10/1% | 315 (23.7% of coins) | 2 (2 weighted) | 0.2% vs 0.6% | $-6,972 | 338 (30.1% of coins) | 5 (14 weighted) | 1.1% vs 0.9% | $-2,666 |  | fail |
| H2a@T10/0.1% | 315 (23.7% of coins) | 2 (2 weighted) | 0.2% vs 0.6% | $-6,972 | 338 (30.1% of coins) | 5 (14 weighted) | 1.1% vs 0.9% | $-2,666 |  | fail |
| H2a@T10/5% | 315 (23.7% of coins) | 2 (2 weighted) | 0.2% vs 0.6% | $-6,972 | 338 (30.1% of coins) | 5 (14 weighted) | 1.1% vs 0.9% | $-2,666 |  | fail |
| H2b@T10/1% | 101 (5.3% of coins) | 0 (0 weighted) | 0.0% vs 0.6% | $-2,352 | 93 (3.8% of coins) | 2 (2 weighted) | 1.3% vs 0.9% | $-1,376 |  | fail |
| H2b@T10/0.1% | 101 (5.3% of coins) | 0 (0 weighted) | 0.0% vs 0.6% | $-2,352 | 93 (3.8% of coins) | 2 (2 weighted) | 1.3% vs 0.9% | $-1,376 |  | fail |
| H2b@T10/5% | 101 (5.3% of coins) | 0 (0 weighted) | 0.0% vs 0.6% | $-2,352 | 93 (3.8% of coins) | 2 (2 weighted) | 1.3% vs 0.9% | $-1,376 |  | fail |
| H3@T10/1% | 37 (0.9% of coins) | 0 (0 weighted) | 0.0% vs 0.6% | $-1,226 | 27 (0.7% of coins) | 2 (2 weighted) | 7.4% vs 0.9% | $-47 |  | fail |
| H3@T10/0.1% | 4 (0.1% of coins) | 0 (0 weighted) | 0.0% vs 0.6% | $-124 | 5 (0.1% of coins) | 0 (0 weighted) | 0.0% vs 0.9% | $-221 |  | too few alerts |
| H3@T10/5% | 179 (4.5% of coins) | 4 (4 weighted) | 2.2% vs 0.6% | $-2,678 | 161 (4.2% of coins) | 5 (5 weighted) | 2.9% vs 0.9% | $-1,799 |  | fail |
| H4a@T10/1% | 45 (1.1% of coins) | 0 (0 weighted) | 0.0% vs 0.6% | $-1,552 | 35 (0.9% of coins) | 1 (1 weighted) | 2.9% vs 0.9% | $-832 |  | fail |
| H4a@T10/0.1% | 4 (0.1% of coins) | 0 (0 weighted) | 0.0% vs 0.6% | $-163 | 3 (0.1% of coins) | 0 (0 weighted) | 0.0% vs 0.9% | $-144 |  | too few alerts |
| H4a@T10/5% | 174 (5.3% of coins) | 4 (4 weighted) | 1.9% vs 0.6% | $-3,541 | 147 (3.8% of coins) | 6 (6 weighted) | 3.8% vs 0.9% | $-1,497 |  | fail |
| H4b@T10/1% | 33 (0.8% of coins) | 0 (0 weighted) | 0.0% vs 0.6% | $-1,415 | 37 (0.9% of coins) | 2 (2 weighted) | 5.4% vs 0.9% | $-402 |  | fail |
| H4b@T10/0.1% | 5 (0.1% of coins) | 0 (0 weighted) | 0.0% vs 0.6% | $-239 | 8 (0.2% of coins) | 0 (0 weighted) | 0.0% vs 0.9% | $-298 |  | too few alerts |
| H4b@T10/5% | 141 (4.7% of coins) | 1 (1 weighted) | 0.5% vs 0.6% | $-4,544 | 158 (4.1% of coins) | 4 (4 weighted) | 2.4% vs 0.9% | $-3,157 |  | fail |
| H5@T10/1% | 26 (0.7% of coins) | 0 (0 weighted) | 0.0% vs 0.6% | $-1,056 | 20 (0.5% of coins) | 2 (2 weighted) | 10.0% vs 0.9% | $153 | yes | too few alerts |
| H5@T10/0.1% | 4 (0.1% of coins) | 0 (0 weighted) | 0.0% vs 0.6% | $-105 | 3 (0.1% of coins) | 1 (1 weighted) | 33.3% vs 0.9% | $332 | yes | too few alerts |
| H5@T10/5% | 165 (4.2% of coins) | 4 (4 weighted) | 2.4% vs 0.6% | $-3,770 | 145 (3.8% of coins) | 6 (6 weighted) | 3.9% vs 0.9% | $-2,075 |  | fail |
| H6@T10 | 177 (10.4% of coins) | 4 (4 weighted) | 1.0% vs 0.6% | $-5,424 | 202 (10.7% of coins) | 10 (10 weighted) | 2.3% vs 0.9% | $-4,243 |  | fail |
| H7a@T10/1% | 114 (14.5% of coins) | 3 (3 weighted) | 0.5% vs 0.6% | $-4,292 | 110 (12.6% of coins) | 5 (5 weighted) | 1.0% vs 0.9% | $-4,349 |  | fail |
| H7a@T10/0.1% | 114 (14.5% of coins) | 3 (3 weighted) | 0.5% vs 0.6% | $-4,292 | 110 (12.6% of coins) | 5 (5 weighted) | 1.0% vs 0.9% | $-4,349 |  | fail |
| H7a@T10/5% | 114 (14.5% of coins) | 3 (3 weighted) | 0.5% vs 0.6% | $-4,292 | 110 (12.6% of coins) | 5 (5 weighted) | 1.0% vs 0.9% | $-4,349 |  | fail |
| H7b@T10/1% | 114 (14.5% of coins) | 3 (3 weighted) | 0.5% vs 0.6% | $-4,292 | 110 (12.6% of coins) | 5 (5 weighted) | 1.0% vs 0.9% | $-4,349 |  | fail |
| H7b@T10/0.1% | 114 (14.5% of coins) | 3 (3 weighted) | 0.5% vs 0.6% | $-4,292 | 110 (12.6% of coins) | 5 (5 weighted) | 1.0% vs 0.9% | $-4,349 |  | fail |
| H7b@T10/5% | 114 (14.5% of coins) | 3 (3 weighted) | 0.5% vs 0.6% | $-4,292 | 110 (12.6% of coins) | 5 (5 weighted) | 1.0% vs 0.9% | $-4,349 |  | fail |
| H8@T10/1% | 21 (4.4% of coins) | 0 (0 weighted) | 0.0% vs 0.6% | $-525 | 15 (3.5% of coins) | 0 (0 weighted) | 0.0% vs 0.9% | $-766 |  | too few alerts |
| H8@T10/0.1% | 21 (4.4% of coins) | 0 (0 weighted) | 0.0% vs 0.6% | $-525 | 15 (3.5% of coins) | 0 (0 weighted) | 0.0% vs 0.9% | $-766 |  | too few alerts |
| H8@T10/5% | 21 (4.4% of coins) | 0 (0 weighted) | 0.0% vs 0.6% | $-525 | 15 (3.5% of coins) | 0 (0 weighted) | 0.0% vs 0.9% | $-766 |  | too few alerts |
| H9@T10 | 914 (98.0% of coins) | 15 (24 weighted) | 0.6% vs 0.6% | $-21,200 | 997 (99.4% of coins) | 26 (35 weighted) | 0.9% vs 0.9% | $-16,863 |  | fail |
| H10a@T10 | 4621 (41.1% of coins) | 10 (19 weighted) | 0.3% vs 0.2% | $-212,508 | 4747 (38.5% of coins) | 18 (18 weighted) | 0.3% vs 0.2% | $-219,157 |  | fail |
| H10b@T10 | 3782 (33.0% of coins) | 6 (15 weighted) | 0.3% vs 0.2% | $-174,897 | 3862 (30.7% of coins) | 14 (14 weighted) | 0.3% vs 0.2% | $-179,771 |  | fail |
| H11a@T10 | 40 (0.3% of coins) | 0 (0 weighted) | 0.0% vs 0.2% | $-1,008 | 35 (0.2% of coins) | 0 (0 weighted) | 0.0% vs 0.2% | $-920 |  | fail |
| H11b@T10 | 30 (0.2% of coins) | 0 (0 weighted) | 0.0% vs 0.2% | $-738 | 27 (0.2% of coins) | 0 (0 weighted) | 0.0% vs 0.2% | $-720 |  | fail |
| H11c@T10 | 40 (0.3% of coins) | 0 (0 weighted) | 0.0% vs 0.2% | $-1,008 | 35 (0.2% of coins) | 0 (0 weighted) | 0.0% vs 0.2% | $-920 |  | fail |
| H12a@T10 | 782 (11.8% of coins) | 6 (6 weighted) | 0.3% vs 0.2% | $-31,945 | 943 (12.2% of coins) | 8 (17 weighted) | 0.9% vs 0.2% | $-34,778 |  | fail |
| H12b@T10 | 306 (5.1% of coins) | 3 (3 weighted) | 0.4% vs 0.2% | $-12,699 | 294 (3.8% of coins) | 4 (13 weighted) | 2.1% vs 0.2% | $-7,011 |  | fail |
| H13lr@T10/1% | 50 (2.0% of coins) | 3 (3 weighted) | 3.9% vs 0.6% | $-1,799 | - | - | - | - |  | not carried to check B (the other model did better on check A) |
| H13lr@T10/0.1% | 5 (0.1% of coins) | 1 (1 weighted) | 20.0% vs 0.6% | $53 | 3 (0.1% of coins) | 1 (1 weighted) | 33.3% vs 0.9% | $88 | yes | too few alerts |
| H13lr@T10/5% | 193 (9.2% of coins) | 7 (7 weighted) | 1.9% vs 0.6% | $-6,052 | - | - | - | - |  | not carried to check B (the other model did better on check A) |
| H13gb@T10/1% | 42 (1.1% of coins) | 3 (3 weighted) | 7.1% vs 0.6% | $-329 | 55 (1.6% of coins) | 10 (10 weighted) | 15.6% vs 0.9% | $435 | yes | fail |
| H13gb@T10/0.1% | 14 (0.4% of coins) | 2 (2 weighted) | 14.3% vs 0.6% | $8 | - | - | - | - | yes | not carried to check B (the other model did better on check A) |
| H13gb@T10/5% | 140 (4.7% of coins) | 6 (6 weighted) | 3.2% vs 0.6% | $-3,494 | 152 (5.0% of coins) | 14 (14 weighted) | 6.8% vs 0.9% | $-1,749 |  | fail |

## Warning idea H12c (serial launchers: 5+ earlier launches, none graduated; expected to run LESS)

| Moment | Period | Coins marked | Runners | Hit vs base |
|---|---|---|---|---|
| 2 min | checkA | 6122 (47.2% of coins) | 5 (14 weighted) | 0.2% vs 0.3% |
| 2 min | checkB | 7624 (53.0% of coins) | 10 (10 weighted) | 0.1% vs 0.2% |
| 5 min | checkA | 6123 (47.2% of coins) | 3 (12 weighted) | 0.2% vs 0.3% |
| 5 min | checkB | 7624 (53.0% of coins) | 8 (8 weighted) | 0.1% vs 0.2% |
| 10 min | checkA | 6123 (47.2% of coins) | 2 (11 weighted) | 0.2% vs 0.2% |
| 10 min | checkB | 7624 (53.0% of coins) | 7 (7 weighted) | 0.1% vs 0.2% |
