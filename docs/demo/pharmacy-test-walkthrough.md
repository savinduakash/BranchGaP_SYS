# Kurunegala pharmacy walkthrough

**SYNTHETIC DEMONSTRATION — NOT FOR BUSINESS DECISIONS**

Open [the isolated workspace](http://127.0.0.1:8002) and enter
`branchgap-pharmacy-test`. This workspace has its own SQLite database.

## 1. Check the property

Open **Property inventory**. Find **TEST · Kurunegala Pharmacy Property 01**.
The existing listing is already linked to the test study. To practise adding
a different fixture, use **Add property lead**. Enter a label beginning with
TEST, select **Rent premises** under **Transaction**, and use the measurements
on the [fixture sheet](pharmacy-test-inputs.csv) and below. Use **TEST FIXTURE**
for **Source link / authorized reference** and explain that the entry is
fictional in **Permission to store / usage rights**. Saving creates an
unconfirmed inventory lead. Leave its availability unconfirmed.

| Field | Fictional entry |
| --- | --- |
| Latitude / Longitude | 7.486300 / 80.364700 |
| Monthly rent | LKR 85,000 |
| Usable area | 100 m² |
| Documented floor area | 120 m² |
| Documented land area | 250 m² |
| Deposit | LKR 510,000 |
| Fit-out / build estimate | LKR 650,000 |

## 2. Open the study and find both candidates

Open **Location studies** and select **SYNTHETIC DEMONSTRATION — NOT FOR BUSINESS
DECISIONS**. Under **Edit requirements**, the scratch study uses comparison,
a 500 m radial catchment, a LKR 100,000 rent ceiling and an 80 m² minimum.
**Assessment profile** identifies the pharmacy profile. The illustrative
point is stored as a standalone site. The TEST candidate stores the inventory
record ID, so the assessment reads the linked property's current terms and
availability. To link a saved lead yourself, choose **Browse saved inventory**
and **Link for assessment** next to the intended lead.

## 3. Inspect geographic context

Choose **External geographic evidence**. Use **Saved screens** to inspect
the existing observations or select a **Location**, **Radius (m)** of 500,
and **Dataset versions** containing `geo-822f1741165a457e035cd75f`. Click
**Calculate preview**. **Review and attach evidence** opens a form for
**Reviewer** and **Evidence review**. If practising a new attachment, use
your own name and explain that you reviewed mapped context only, then
choose **Attach reviewed context**. It becomes part of the next analysis
and leaves scoring and hard constraints unchanged.

The saved snapshot shows 1 mapped pharmacy, 13 banks, 11 offices,
5 education features, 3 retail features and 94 road features. The nearest
mapped road is 3.97 m away and the nearest mapped transit is 104.66 m away.
Pharmacy counts can guide a survey of operating competitors and unmet
services. Banks, offices and institutions can guide fieldwork on nearby
activity and logistics. Road and transit distances guide inspection of
legal entrances, crossings, paths and active transit service. Counts
and distances carry no automatic score. Provisional GN matches supply
no commercial scoring input.

## 4. Enter practice factors and costs

On the TEST candidate card, choose **Add evidence**. Pick an **Indicator**,
copy the matching **Raw observation and units** from the fixture sheet,
enter **TEST FIXTURE** under **Source reference**, choose a past
**Observation date and time**, and enter the sample **Suitability score
(0–100)** and **Comparable rubric and justification**. Leave **I reviewed
the source and rubric** unchecked. Saving records the example rating and
leaves it out of qualified coverage. All fifteen sample factors are
already saved this way. To see the analysis after running it, open
**Versioned industry assessment**, expand the candidate row, then expand
**Indicator evidence status**.

Use **Record costs** on the TEST card. Select **Rent** under **Actual
transaction**. Enter monthly rent 85,000, monthly operating costs 35,000,
deposit 510,000, upfront setup 650,000, measured area 120, a past **Observed
date and time**, and **TEST FIXTURE** under **Dated source reference**.
Leave purchase price blank. Saving gives a fictional monthly total of
LKR 120,000 and lease upfront total of LKR 1,160,000. The LKR 100,000
study ceiling applies to rent. Acquisition upfront remains N/A.

## 5. Review a constraint and run the study

Choose **Review constraints** on a candidate. Pick a **Condition** such
as environmental exposure or medicine storage and dispensing. Keep
**Status** at **Unresolved**. Optionally enter a **Finding and source**
explaining which evidence is missing. Save the entry. Real passes and
failures require dated findings and an actual reviewer.

Choose **Run assessment →**. Both candidates have 0% qualified coverage
and N/A suitability in the application. The standalone point lacks
property and factor evidence, and the TEST ratings are all unreviewed.
The TEST property has no confirmed availability and its mandatory
reviews are unresolved. Neither candidate qualifies for ranking or
sensitivity analysis. The PDF appendix separately demonstrates how the
calculator aggregates the same fictional inputs in memory.

## 6. Review and export the demo

Choose **Review & sign off**. Enter your name in **Analyst** and explain
the synthetic scope, missing data and unresolved constraints under
**Recommendation and reasons**. Choose **Approve assessment**. **Export PDF**
becomes available. The existing [sample PDF](Kurunegala-pharmacy-synthetic.pdf)
also includes the QA appendix. The standard app export contains the study
report; the appendix was added separately for this walkthrough.

## First real customer report

Use the live workspace to create a fresh study with the customer's actual
requirements and a real authorized listing or known premises. Confirm
current availability and terms, obtain dimensions and cost quotations,
survey operating competitors and customer activity, and inspect entrances,
transit routes, parking, signage and utilities. Obtain appropriate hazard,
planning, title, safety and pharmacy premises reviews. If needed, link a
separately approved authoritative GN catchment at the correct site and
radius. Record dated sources and comparable rubrics and obtain analyst
review on the actual evidence. Resolve mandatory blockers and check
qualified coverage before signing and exporting a client report. Retain
material gaps and uncertainty in the published version.
