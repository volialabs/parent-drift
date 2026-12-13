# What the public data gets wrong

Each item gives the row in `data/drift/raw/` (or `data/raw/` for the original sample) so it can be
checked, and what I believe is true, with how sure I am. Row numbers count data rows, header excluded.

## Sikorsky credited to RTX

- `usa_profiles.csv#row17`: SIKORSKY AIRCRAFT CORPORATION, parent RTX CORPORATION. FY2025 obligations
  $4.83B.
- `sec_ex21.csv#row5599`: Lockheed Martin's 10-K filed 2026-01-29 lists Sikorsky Aircraft Corporation as a
  subsidiary.
- `wikidata_parents.csv#row4605`: Wikidata gives Lockheed Martin as parent from 2015-07-20.
- The same USAspending profile also lists LOCKHEED MARTIN CORPORATION and LOCKHEED MARTIN CORP among its
  other parents on record, so USAspending holds the right answer and shows the wrong one.

Lockheed agreed to buy Sikorsky from United Technologies in July 2015 and closed in November 2015. RTX is
UTC's successor after the 2020 merger, so the claim looks like a parent link that was never updated.
Wikidata's start date is the announcement date, not the close. Sure.

## Huntington Ingalls credited to its own subsidiary

- `usa_profiles.csv#row21`, `#row22`: HUNTINGTON INGALLS INCORPORATED (two UEIs), parent CONTINENTAL
  MARITIME OF SAN DIEGO LLC. `#row97`: HII MISSION TECHNOLOGIES CORP, same parent.
- `sec_ex21.csv` (Huntington Ingalls Industries' 10-K) lists Huntington Ingalls Incorporated as a
  subsidiary.

Continental Maritime is a ship-repair subsidiary of HII. Because of these three rows it ranks 8th among
credited parents in the sample, at $10.7B, ahead of most prime contractors. Sure about the ownership;
I do not know how the inversion happened.

## Registrations that are their own parent

USAspending lists these top-100 recipients as their own parent although a larger company owns them, so
their dollars never reach the real parent in any roll-up:

- BATH IRON WORKS CORPORATION (`#row41`, $2.37B): General Dynamics since 1995; GD's Exhibit 21 lists it and
  USAspending's own history names GENERAL DYNAMICS CORP.
- GENERAL DYNAMICS LAND SYSTEMS INC. (`#row70`), LEIDOS, INC. (`#row31` and five more UEIs, $6.97B),
  HUMANA GOVERNMENT BUSINESS INC (`#row11`), OPTUMSERVE HEALTH SERVICES (`#row39`), HONEYWELL FEDERAL
  MANUFACTURING & TECHNOLOGIES (`#row49`), VETERANS EVALUATION SERVICES (`#row52`, Maximus since 2021),
  MAXIMUS FEDERAL SERVICES (`#row73`), NORTHROP GRUMMAN SYSTEMS CORP (`#row91`), PARSONS GOVERNMENT
  SERVICES (`#row98`), STONEX FINANCIAL LTD (`#row86`), AMERISOURCEBERGEN DRUG CORP (`#row8`, no parent at
  all; owned by Cencora).

## Parents that sold the business years ago

- AMENTUM SERVICES, INC. (`#row26`, $3.52B) credited to AECOM, which sold its government services unit in
  January 2020. AMENTUM TECHNOLOGY, INC. credited to JACOBS ENGINEERING GROUP INC, whose government
  business merged into Amentum in 2024.
- V2X SYSTEMS LLC (`#row64`, $1.69B) credited to ITT CORPORATION. Vectrus was spun off from Exelis (itself
  spun off from ITT) in 2014 and became V2X in 2022.
- AM GENERAL LLC (`#row99`) credited to MacAndrews & Forbes, which sold it to KPS Capital Partners in 2020.
  My detector misses this one: no source in the sample names KPS.
- NORTHROP GRUMMAN SYSTEMS CORPORATION is credited to TITAN II INC. on nine UEIs, a shell from Northrop's
  2005 purchase of Titan.

## Wikidata

- `wikidata_parents.csv#row3674`: General Atomics has parent General Dynamics with no end date. GD owned
  General Atomics from 1955 to 1967. This produced a false case (M-053 at time of writing).
- In the original sample (`data/raw/wikidata_orgs.csv`), the item labelled "Leidos" carries the CIK of
  Leidos Holdings, Inc., while its short name matches the operating company LEIDOS, INC. exactly. Without
  the resolver's same-source guard the holding company and the operating company would be merged through
  it. The same trap reappears in the new sample, where USAspending's LEIDOS, INC. and LEIDOS HOLDINGS, INC.
  must stay apart.
- Wikidata lists "Vought-Sikorsky" as an alias of Vought (now Triumph Group). Matching on aliases would
  hand Sikorsky to Triumph, so the reference matcher ignores aliases.

## GLEIF

- `gleif_parents.csv#row52`, `#row53`: LEIDOS SECURITY DETECTION & AUTOMATION, INC. has L3 Technologies as
  direct parent and L3Harris as ultimate parent. L3Harris sold that business to Leidos in 2020. Fairly sure.
- Most US entities file a reporting exception instead of naming a parent (577 of 649 records found), so
  GLEIF rarely helps here.

## Odd but maybe not wrong

- AUSTAL USA, LLC (`usa_profiles.csv#row146`) credited to COMPUTERSHARE LIMITED, a share registrar. My
  guess is that a nominee holder was entered as the owner; Austal Limited is the real parent.
- USAspending's "other parents" lists are full of noise: every RAYTHEON COMPANY registration lists
  ROCKWELL COLLINS AUSTRALIA PTY LIMITED among its parents.
