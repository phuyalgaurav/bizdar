# Source rights, contact eligibility, and retention

## Purpose

Make international lead research operationally usable without confusing public visibility, data reuse rights, and permission to contact. These are separate decisions. This is a product implementation policy informed by the linked regulators, not a complete country-by-country legal determination.

## Source registry and data use

Every discovered source records terms, permitted access, redistribution/training restrictions, notices, retention, policy validity, and a policy status. A versioned policy engine automatically admits compatible sources under documented provider profiles and recognized license/use rules. No per-dataset human confirmation is required for these cases. Ambiguous, conflicting, or missing rights quarantine the affected dataset while the discovery engine continues other permitted sources; exceptional policy review is optional maintenance, not the normal acquisition path. Respect robots and site restrictions; robots access alone is not a content license or a contact permission.

Evaluate both publisher access terms and distribution-specific data conditions. A familiar license label does not override incompatible provider terms or personal-data constraints. Store the exact supporting metadata and rule revision; changed terms suspend the affected source pending re-evaluation. A System 1 classifier may extract references but cannot grant legal permission or resolve unfamiliar terms by confidence alone. The [discovery specification](../data-acquisition/autonomous-source-discovery.md) defines automatic admission and continuation.

Business facts, copied webpage text, source datasets, model weights, and software code can have different licenses. Keep derived evidence minimal and attributable. Exports must include applicable source notices. Do not assume separate tables automatically remove ODbL obligations from a database derived from OpenStreetMap. [Overture attribution](https://docs.overturemaps.org/attribution/), [OSM copyright/license](https://www.openstreetmap.org/copyright)

## Country and channel policy

The contact gate records sender/recipient jurisdiction, recipient type, channel, source, relevant consent or other basis, message purpose, opt-out status, and review date. Public business email addresses are not a universal permission to market. Manual outreach is subject to applicable rules too.

| Market | Source-grounded consideration | Product behavior |
|---|---|---|
| United States | CAN-SPAM covers commercial B2B email; sender identity, truthful content, postal address, opt-out handling, and other requirements apply | Record required sender/message fields and honor suppression immediately; review any additional relevant rules |
| United Kingdom | Corporate subscribers and sole traders/certain partnerships are treated differently under PECR; personal data processing also matters | Store entity/recipient type; do not equate all B2B addresses with corporate subscribers |
| Canada | CASL generally requires consent or a qualifying exception/exemption; published addresses do not create unrestricted permission | Store evidence of the specific applicable basis and any expiry; otherwise hold |
| Australia | Commercial electronic messages generally require consent, identification, and unsubscribe facilities | No cold-email default from a scraped address; gate on documented applicable basis |
| EU/EEA | Data protection and country-specific electronic-marketing rules both matter | Enable by country/channel after review, not one blanket “GDPR compliant” switch |
| Other/unknown | Relevant sender and recipient rules may differ | Research allowed sources; keep contact action blocked until policy is known |

Sources: [FTC commercial email guide](https://www.ftc.gov/business-guidance/resources/can-spam-act-compliance-guide-business), [ICO B2B marketing](https://ico.org.uk/for-organisations/direct-marketing-and-privacy-and-electronic-communications/business-to-business-marketing/), [CRTC CASL FAQ](https://crtc.gc.ca/eng/com500/faq500.htm), [ACMA guidance](https://www.acma.gov.au/avoid-sending-spam), [GDPR legal text](https://eur-lex.europa.eu/eli/reg/2016/679/oj/eng).

These summaries guide feature design. Review the chosen campaign's concrete recipient/channel circumstances before enabling action; do not claim universal legal clearance from a country code. Phone, SMS, social messaging, and contact forms need their own policy rather than inheriting an email setting.

## Suppression and permissions

Suppression overrides rankings, exports, drafts, scheduled actions, and reimports. A suppression can apply to a person/contact, business, parent account, domain where appropriate, or campaign. Do not suppress unrelated businesses merely because they use a common email provider.

Check eligibility when creating the shortlist and again immediately before an action/export. An old rank snapshot is not an authorization snapshot. Recheck already exported lists before reuse. Keep a minimal protected suppression fingerprint and reason so removing personal data does not cause accidental re-acquisition/contact. Apply corrections across caches, features, training snapshots where required, and backups according to a documented restoration policy.

## Data minimization

Prioritize company-level facts and role-based public business routes. Store named contact details only when needed for the business purpose and with a documented basis. Do not infer sensitive traits, household finances, health, ethnicity, religion, or private behavior. Do not guess personal emails from name patterns or run mailbox-probing campaigns.

The operator must be able to correct identity, view the evidence source, remove an unnecessary contact, export relevant held information, and record an objection. Explain model inferences as inferences. An AI-generated claim is not transformed into a fact merely because it is stored in Postgres.

## Proposed retention defaults

| Data class | Initial default | Exception handling |
|---|---|---|
| Raw HTML/screenshots | 30 days | Keep necessary minimal claim evidence longer when permitted; avoid whole-site archives |
| Extracted business evidence | 180 days with freshness status | Revalidate or remove; keep required audit references without excessive source content |
| Unused contact data | Review after 90 days | Delete when unnecessary or basis expires |
| Sales/payment events | Business-record schedule for the actual jurisdiction | Applicable accounting/dispute requirements may override the generic research window |
| Suppressions | Minimal record while needed to honor objection | Restrict access; review scope and legal retention needs |
| Debug logs | 14 days | Longer only for an identified incident, with minimization |
| Model datasets | Versioned and access-controlled | Honor source restrictions, corrections, deletion obligations, and retention review |

These are product defaults, not legal retention periods. Deleting raw evidence may reduce exact replay fidelity; mark the artifact expired and preserve permitted minimal hashes/facts plus the original prediction record. Do not claim full reproducibility after the source evidence has been lawfully removed.

## Acceptance

Test a new opt-out against an old exported/ranked list, a reimport, a parent-account relationship, and a restored backup. Test unknown jurisdiction/recipient type, stale policy review, deleted source evidence, and a denied source permission. None may silently become contact-eligible because its score is high.
