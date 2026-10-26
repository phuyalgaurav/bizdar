"""Read models for the workbench, preserving saved rank positions and versioned evidence."""

import hashlib
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from uuid import UUID

from bizdar.discovery.identity import host
from bizdar.discovery.preview import canonical
from bizdar.evidence.extract import extract_capture
from bizdar.features.assess import ServiceAssessment, validate_assessment
from bizdar.platform.artifacts import ArtifactStore
from bizdar.platform.database import connect
from bizdar.platform.planning import offer_planning
from bizdar.platform.resources import host_resources
from bizdar.ranking.reviews import rank_reviews


@dataclass(frozen=True)
class WorkbenchData:
    reader_dsn: str = field(repr=False)
    operator_dsn: str = field(repr=False)
    artifacts: Path
    service_probe: Callable[[], dict] | None = field(default=None, repr=False)
    daily_status: Callable[[], dict] | None = field(default=None, repr=False)
    source_root: Path = field(default_factory=lambda: Path(__file__).resolve().parents[3])

    def discovery(self):
        """Acquisition progress is separate from evidence-qualified daily delivery."""
        controller = self.controller_status()
        with self.connection() as conn, conn.transaction():
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            counts = conn.execute(
                "SELECT (SELECT count(*) FROM businesses) AS business_records,"
                "(SELECT count(*) FROM source_registry) AS sources,"
                "(SELECT count(*) FROM evidence_artifacts) AS captured_artifacts"
            ).fetchone()
            last = conn.execute(
                "SELECT action,recorded_at,payload FROM audit_events "
                "WHERE action IN ('discovery.acquisition_started',"
                "'discovery.acquisition_finished') "
                "ORDER BY recorded_at DESC,id DESC LIMIT 1"
            ).fetchone()
            sample = conn.execute(
                "SELECT id,canonical_name,country,operating_state FROM businesses "
                "ORDER BY created_at DESC,id LIMIT 20"
            ).fetchall()
            checks = conn.execute(
                "WITH latest AS (SELECT DISTINCT ON (entity_id) entity_id,recorded_at,payload "
                "FROM audit_events WHERE action='discovery.identity_checked' "
                "AND recorded_at>=clock_timestamp()-interval '7 days' "
                "ORDER BY entity_id,recorded_at DESC,id DESC) "
                "SELECT a.recorded_at,a.payload,b.id AS business_id,b.identity_revision,"
                "b.operating_state,r.fields AS source_fields,"
                "s.policy_status,s.policy_valid_until,newest.latest_source_fields,"
                "e.expires_at AS site_evidence_expires_at FROM latest a "
                "JOIN businesses b ON b.id=a.entity_id "
                "JOIN source_records r ON r.id::text=a.payload->>'source_record_id' "
                "AND r.business_id=b.id JOIN source_releases rel ON rel.id=r.source_release_id "
                "JOIN source_registry s ON s.id=rel.source_id "
                "LEFT JOIN evidence_artifacts e "
                "ON e.id::text=a.payload->'identity'->>'site_artifact_id' "
                "LEFT JOIN LATERAL (SELECT newer.fields AS latest_source_fields "
                "FROM source_releases current_release LEFT JOIN source_records newer "
                "ON newer.source_release_id=current_release.id AND newer.business_id=b.id "
                "WHERE current_release.source_id=s.id ORDER BY current_release.captured_at DESC,"
                "current_release.id DESC,newer.id DESC LIMIT 1) newest ON true "
                "ORDER BY a.recorded_at DESC LIMIT 1000"
            ).fetchall()
            from datetime import UTC, datetime

            suppressed = {}
            if checks:
                suppressed = {
                    row["business_id"]: row["blocked"]
                    for row in conn.execute(
                        "SELECT input.business_id,bizdar_is_suppressed(input.business_id,"
                        "NULL,input.domain,NULL) AS blocked FROM "
                        "unnest(%s::uuid[],%s::text[]) AS input(business_id,domain)",
                        (
                            [c["business_id"] for c in checks],
                            [
                                host((c["payload"].get("identity") or {}).get("website_url", ""))
                                or None
                                for c in checks
                            ],
                        ),
                    )
                }
            current_checks = []
            for check in checks:
                payload = check["payload"]
                unchanged = (
                    str(check["identity_revision"])
                    == str(payload.get("business_identity_revision"))
                    and hashlib.sha256(canonical(check["source_fields"])).hexdigest()
                    == payload.get("source_fields_sha256")
                    and check["policy_status"] == "allowed"
                    and check["operating_state"] not in {"closed", "disputed"}
                    and not suppressed.get(check["business_id"], True)
                    and (
                        payload.get("outcome") != "verified"
                        or (
                            check["site_evidence_expires_at"] is not None
                            and check["site_evidence_expires_at"] > datetime.now(UTC)
                        )
                    )
                    and check["latest_source_fields"] is not None
                    and check["latest_source_fields"].get("identity_state") != "contradicted"
                    and check["latest_source_fields"].get("normalized")
                    == check["source_fields"].get("normalized")
                    and (
                        check["policy_valid_until"] is None
                        or check["policy_valid_until"] > datetime.now(UTC)
                    )
                )
                current_checks.append(
                    {
                        "business_id": str(check["business_id"]),
                        "checked_at": check["recorded_at"],
                        "canonical_name": payload.get("canonical_name"),
                        "outcome": payload.get("outcome") if unchanged else "needs_refresh",
                        "identity": payload.get("identity"),
                        "reasons": payload.get("reasons", []),
                        "result_ref": payload.get("result_ref"),
                    }
                )
            current_identities = {
                c["business_id"]: c["result_ref"]
                for c in current_checks
                if c["outcome"] == "verified"
            }
            audits = conn.execute(
                "WITH latest AS (SELECT DISTINCT ON (entity_id) entity_id,recorded_at,payload "
                "FROM audit_events WHERE action='discovery.site_audited' "
                "AND recorded_at>clock_timestamp()-interval '1 day' "
                "ORDER BY entity_id,recorded_at DESC,id DESC) "
                "SELECT entity_id,payload FROM latest ORDER BY recorded_at DESC LIMIT 1000"
            ).fetchall()
            site_audits = [
                a["payload"]
                for a in audits
                if current_identities.get(str(a["entity_id"])) == a["payload"].get("identity_ref")
                and datetime.fromisoformat(
                    a["payload"].get("valid_until", "1970-01-01T00:00:00+00:00")
                )
                > datetime.now(UTC)
            ]
            # An explicit fault count is a technical indicator, not a modeled
            # likelihood to buy. Preserve exact measured states and timestamps.
            site_audits.sort(key=lambda a: (-a["confirmed_faults"], a["canonical_name"]))
            deliveries = conn.execute(
                "SELECT d.id,d.business_id,d.opportunity_id,d.delivery_day,"
                "d.ordinal,d.delivered_at,d.delivery_day="
                "(clock_timestamp() AT TIME ZONE 'Asia/Kathmandu')::date AS first_seen_today,"
                "h.proof_id AS repair_proof_id,h.summary,"
                "h.context->>'canonical_name' AS canonical_name,"
                "h.context->>'country' AS country,h.context->>'domain' AS domain,"
                "h.context->>'valid_until' AS valid_until,a.payload->'paths' AS paths,"
                "bizdar_daily_delivery_current(d.id) AS current "
                "FROM daily_deliveries d JOIN daily_delivery_heads h ON h.delivery_id=d.id "
                "JOIN audit_events a ON a.id=h.proof_id "
                "WHERE (h.context->>'valid_until')::timestamptz>clock_timestamp() "
                "ORDER BY d.delivered_at DESC,d.id"
            ).fetchall()
            current_deliveries = [d for d in deliveries if d["current"]]
            current_deliveries.sort(
                key=lambda d: (
                    -len(d["summary"]["failed_categories"]),
                    -d["summary"]["distinct_failed_endpoints"],
                    -datetime.fromisoformat(d["summary"]["last_fault_observed_at"]).timestamp(),
                    str(d["business_id"]),
                )
            )
            for position, delivery in enumerate(current_deliveries, 1):
                delivery["proof_ref"] = "record:" + str(delivery["repair_proof_id"])
                delivery["rank_position"] = position
                indicators = (
                    len(delivery["summary"]["failed_categories"]),
                    delivery["summary"]["distinct_failed_endpoints"],
                )
                delivery["same_measured_indicators"] = (
                    sum(
                        (
                            len(d["summary"]["failed_categories"]),
                            d["summary"]["distinct_failed_endpoints"],
                        )
                        == indicators
                        for d in current_deliveries
                    )
                    > 1
                )
            from bizdar.discovery.directory_presence import current_reviews as directory_reviews
            from bizdar.discovery.presence import current_reviews as presence_reviews
            from bizdar.discovery.readiness import current_reviews

            with ArtifactStore(self.artifacts) as store:
                build_reviews = current_reviews(conn, store)
                absent_reviews = presence_reviews(conn, store, self.source_root, self.artifacts)
                listed_reviews = directory_reviews(conn, store, self.source_root, self.artifacts)
                absent_reviews = list(
                    {lead["business_id"]: lead for lead in absent_reviews + listed_reviews}.values()
                )
            prospects, review_priority = rank_reviews(
                current_deliveries + absent_reviews + build_reviews
            )
            return {
                "mode": "continuous",
                "daily_target": None,
                "qualified_count": len(prospects),
                "review_ranked_count": len(prospects),
                "review_priority": review_priority,
                "confirmed_repair_count": sum(
                    p["review_priority"]["problem"] == "confirmed_customer_path_failure"
                    for p in prospects
                ),
                "website_build_review_count": sum(
                    p.get("kind") in {"website_build_review", "no_website_review"}
                    for p in prospects
                ),
                "no_website_review_count": sum(
                    p.get("kind") == "no_website_review" for p in prospects
                ),
                "directory_website_gap_count": sum(
                    p.get("problem") == "no_website_listed" for p in prospects
                ),
                "prospects": prospects,
                "qualified_today": sum(d["first_seen_today"] for d in current_deliveries),
                "qualification_state": "qualified_results_available"
                if prospects
                else "identity_and_evidence_pending",
                "automatic_daily_delivery_active": controller.get("running", False),
                "controller": controller,
                "counts": counts,
                "latest_acquisition": last,
                "research_sample": sample,
                "sample_limit": 20,
                "corroborated_sites": sum(c["outcome"] == "verified" for c in current_checks),
                "identity_checks": current_checks[:20],
                "identity_summary_limit": 1000,
                "audited_sites": len(site_audits),
                "confirmed_site_faults": sum(a["confirmed_faults"] for a in site_audits),
                "site_audits": site_audits[:20],
                "daily_deliveries": current_deliveries,
                "delivery_history_today": len(deliveries),
                "held_deliveries_today": len(deliveries) - len(current_deliveries),
                "delivery_timezone": "Asia/Kathmandu",
            }

    def controller_status(self):
        if self.daily_status is None:
            return {
                "available": False,
                "managed": False,
                "running": False,
                "state": "not_configured",
            }
        try:
            return self.daily_status()
        except (OSError, ValueError, RuntimeError):
            return {"available": True, "managed": False, "running": False, "state": "unavailable"}

    @contextmanager
    def connection(self, *, write=False):
        with connect(self.operator_dsn if write else self.reader_dsn) as conn:
            conn.execute("SET statement_timeout='5s'")
            conn.execute("SET lock_timeout='3s'")
            yield conn

    def campaigns(self):
        with self.connection() as conn:
            return conn.execute(
                "SELECT c.id,c.name,c.channel,c.state,c.offer_id,o.label AS offer,"
                "h.mode,h.run_id FROM campaigns c LEFT JOIN offer_versions o ON o.id=c.offer_id "
                "LEFT JOIN campaign_rank_heads h ON h.campaign_id=c.id ORDER BY c.created_at "
                "DESC,c.id,h.mode"
            ).fetchall()

    def offers(self):
        with self.connection() as conn:
            rows = conn.execute(
                "SELECT id,service,label,currency,quoted_amount,delivery_commitment,payload "
                "FROM offer_versions ORDER BY created_at DESC,id LIMIT 200"
            ).fetchall()
            return [{**row, "planning": offer_planning(row["payload"])} for row in rows]

    def campaign_report(self, campaign_id: UUID):
        with self.connection() as conn, conn.transaction():
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            campaign = conn.execute(
                "SELECT c.id,c.name,c.channel,c.state,c.created_at,c.offer_id,o.label AS offer,"
                "o.currency,o.quoted_amount,o.delivery_commitment,o.payload AS offer_payload "
                "FROM campaigns c "
                "LEFT JOIN offer_versions o ON o.id=c.offer_id WHERE c.id=%s",
                (campaign_id,),
            ).fetchone()
            if campaign is None:
                raise LookupError("campaign unavailable")
            cash = conn.execute(
                "SELECT e.currency,sum(e.amount) FILTER (WHERE e.event_type='payment') AS paid,"
                "sum(e.amount) FILTER (WHERE e.event_type='refund') AS refunded,"
                "sum(e.amount) FILTER (WHERE e.payment_kind='deposit') AS deposits,"
                "sum(e.amount) FILTER (WHERE e.payment_kind='final') AS final_payments,"
                "count(DISTINCT e.business_id) FILTER (WHERE e.event_type='payment' AND "
                "e.amount>0) AS paying_businesses "
                "FROM current_sales_events e JOIN outreach_attempts a ON a.id=e.attempt_id "
                "WHERE a.campaign_id=%s AND e.event_type IN ('payment','refund') "
                "GROUP BY e.currency",
                (campaign_id,),
            ).fetchall()
            costs = conn.execute(
                "SELECT currency,basis,cost_type,sum(amount) AS amount,"
                "sum(operator_minutes) AS operator_minutes,count(*) AS records,"
                "count(*) FILTER (WHERE amount IS NULL) AS unpriced_records "
                "FROM current_cost_events WHERE campaign_id=%s GROUP BY currency,basis,cost_type "
                "ORDER BY currency NULLS LAST,basis,cost_type",
                (campaign_id,),
            ).fetchall()
            counts = conn.execute(
                "SELECT (SELECT count(*) FROM opportunity_reviews WHERE campaign_id=%s) AS reviews,"
                "(SELECT count(*) FROM outreach_attempts WHERE campaign_id=%s) AS attempts,"
                "(SELECT count(DISTINCT business_id) FROM outreach_attempts WHERE campaign_id=%s) "
                "AS attempted_businesses",
                (campaign_id, campaign_id, campaign_id),
            ).fetchone()
            outcomes = conn.execute(
                "SELECT e.event_type,count(*) AS records FROM current_sales_events e "
                "JOIN outreach_attempts a ON a.id=e.attempt_id WHERE a.campaign_id=%s "
                "GROUP BY e.event_type ORDER BY e.event_type",
                (campaign_id,),
            ).fetchall()
            zero = Decimal(0)
            currencies = sorted({r["currency"] for r in cash + costs if r["currency"]})
            balances = []
            for currency in currencies:
                paid = next((r["paid"] or zero for r in cash if r["currency"] == currency), zero)
                refunded = next(
                    (r["refunded"] or zero for r in cash if r["currency"] == currency), zero
                )
                actual = sum(
                    (
                        r["amount"] or zero
                        for r in costs
                        if r["currency"] == currency and r["basis"] == "actual"
                    ),
                    zero,
                )
                balances.append(
                    {
                        "currency": currency,
                        "paid": paid,
                        "refunded": refunded,
                        "net_collected": paid - refunded,
                        "recorded_priced_actual_costs": actual,
                        "cash_after_recorded_priced_costs": paid - refunded - actual,
                    }
                )
            return {
                "campaign": campaign,
                "offer_planning": offer_planning(campaign.pop("offer_payload")),
                "review_capacity": conn.execute(
                    "SELECT bizdar_review_capacity(%s,NULL) AS capacity", (campaign_id,)
                ).fetchone()["capacity"],
                "as_of": conn.execute("SELECT transaction_timestamp() AS t").fetchone()["t"],
                "period": "all recorded history; current correction versions by effective time",
                "counts": counts,
                "outcomes": outcomes,
                "cash": cash,
                "costs": costs,
                "balances": balances,
                "full_contribution_known": False,
                "delivery_capacity_known": False,
            }

    def leads(self, run_id: UUID, *, after=0, limit=25, country=None, service=None):
        if type(after) is not int or after < 0 or type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("invalid rank cursor or limit")
        with self.connection() as conn:
            run = conn.execute(
                "SELECT id,campaign_id,mode,maturity,cutoff_at FROM ranking_runs "
                "WHERE id=%s AND status='published'",
                (run_id,),
            ).fetchone()
            if run is None:
                raise LookupError("published rank not found")
            rows = conn.execute(
                "SELECT e.*,b.canonical_name,b.country,b.operating_state,p.service,p.severity,"
                "p.maturity,p.p_paid_90,f.cutoff_at,ctx.evidence_expires_at "
                "FROM ranking_entries e JOIN businesses b ON b.id=e.business_id "
                "JOIN predictions p ON p.id=e.prediction_id JOIN feature_snapshots f ON "
                "f.feature_hash=p.feature_hash "
                "LEFT JOIN prediction_contexts ctx ON ctx.prediction_id=p.id "
                "WHERE e.run_id=%s AND e.rank_position>%s AND (%s::text IS NULL OR b.country=%s) "
                "AND (%s::text IS NULL OR p.service=%s) ORDER BY e.rank_position LIMIT %s",
                (run_id, after, country, country, service, service, limit + 1),
            ).fetchall()
            return {
                "run": run,
                "entries": rows[:limit],
                "next_after": rows[limit - 1]["rank_position"] if len(rows) > limit else None,
            }

    def lead(self, business_id: UUID, campaign_id: UUID, run_id: UUID | None = None):
        with self.connection() as conn:
            business = conn.execute(
                "SELECT id,canonical_name,country,operating_state,identity_revision,parent_id "
                "FROM businesses WHERE id=%s",
                (business_id,),
            ).fetchone()
            if business is None:
                raise LookupError("business not found")
            opportunities = conn.execute(
                "SELECT o.id,o.service,o.state,p.id AS prediction_id,p.severity,"
                "p.maturity,p.p_paid_90,p.payload->'missing_fields' AS missing_fields "
                "FROM opportunities o LEFT JOIN LATERAL (SELECT * FROM predictions WHERE "
                "opportunity_id=o.id "
                "ORDER BY (payload->>'created_at')::timestamptz DESC,id LIMIT 1) p ON true "
                "WHERE o.business_id=%s ORDER BY o.service,o.id",
                (business_id,),
            ).fetchall()
            routes = conn.execute(
                "SELECT "
                "id,channel,target,target_hash,official_domain,recipient_type,"
                "language,status,valid_until "
                "FROM contact_routes WHERE business_id=%s ORDER BY verified_at DESC,id",
                (business_id,),
            ).fetchall()
            reviews = conn.execute(
                "SELECT "
                "id,opportunity_id,prediction_id,contact_route_id,reviewed_at,policy_id,"
                "business_identity_revision,offer_id "
                "FROM opportunity_reviews WHERE business_id=%s AND campaign_id=%s "
                "ORDER BY reviewed_at DESC,id LIMIT 100",
                (business_id, campaign_id),
            ).fetchall()
            attempts = conn.execute(
                "SELECT id,review_id,opportunity_id,attempted_at,channel,evidence_ref "
                "FROM outreach_attempts WHERE business_id=%s AND campaign_id=%s "
                "ORDER BY attempted_at DESC,id LIMIT 100",
                (business_id, campaign_id),
            ).fetchall()
            events = conn.execute(
                "SELECT id,root_id,opportunity_id,event_type,event_at,amount,currency,payment_kind,"
                "refund_of,evidence_ref FROM current_sales_events WHERE business_id=%s "
                "ORDER BY event_at DESC,id LIMIT 100",
                (business_id,),
            ).fetchall()
            costs = conn.execute(
                "SELECT id,basis,cost_type,event_at,amount,currency,operator_minutes,reason "
                "FROM current_cost_events WHERE business_id=%s ORDER BY event_at DESC,id LIMIT 100",
                (business_id,),
            ).fetchall()
            saved_rank = None
            if run_id is not None:
                saved_rank = conn.execute(
                    "SELECT e.* FROM ranking_entries e JOIN ranking_runs r ON r.id=e.run_id "
                    "WHERE e.run_id=%s AND e.business_id=%s AND r.campaign_id=%s "
                    "AND r.status='published'",
                    (run_id, business_id, campaign_id),
                ).fetchone()
                if saved_rank is None:
                    raise LookupError("business does not belong to requested saved cohort")
            return {
                "saved_rank": saved_rank,
                "business": business,
                "opportunities": opportunities,
                "routes": routes,
                "reviews": reviews,
                "attempts": attempts,
                "events": events,
                "costs": costs,
                "history_limit": 100,
            }

    def prediction(self, prediction_id: UUID):
        with self.connection() as conn:
            row = conn.execute(
                "SELECT assessment_ref FROM prediction_assessments WHERE prediction_id=%s",
                (prediction_id,),
            ).fetchone()
        if row is None:
            raise LookupError("saved assessment not found")
        with ArtifactStore(self.artifacts) as store:
            assessment = ServiceAssessment.model_validate_json(
                store.read(row["assessment_ref"].removeprefix("urn:sha256:"), max_bytes=256 * 1024)
            )
        validate_assessment(assessment)
        if assessment.prediction.prediction_id != prediction_id:
            raise ValueError("assessment reference differs from requested prediction")
        return {
            "assessment_ref": row["assessment_ref"],
            "prediction": assessment.prediction.model_dump(mode="json"),
            "outcome": assessment.outcome,
            "intent": assessment.intent,
            "reasons": assessment.reasons,
            "packet": assessment.packet.model_dump(mode="json"),
        }

    def artifact(self, artifact_id: UUID):
        from bizdar.contracts.acquisition import EvidenceArtifact

        with self.connection() as conn:
            row = conn.execute(
                "SELECT id AS artifact_id,sha256,path,source_url,mime_type,byte_count,captured_at "
                "FROM evidence_artifacts WHERE id=%s "
                "AND (expires_at IS NULL OR expires_at>clock_timestamp())",
                (artifact_id,),
            ).fetchone()
        if row is None:
            raise LookupError("source evidence unavailable or expired")
        artifact = EvidenceArtifact.model_validate(row)
        with ArtifactStore(self.artifacts) as store:
            body = store.read(artifact.sha256, max_bytes=8 * 1024 * 1024)
        # Never execute or embed captured HTML. Show B's normalized text with source metadata.
        analysis = extract_capture(UUID(int=0), artifact, body)
        return {
            "artifact": artifact.model_dump(mode="json"),
            "text": analysis.document.text,
            "truncated": analysis.document.truncated,
        }

    def monitor(self):
        with self.connection() as conn, conn.transaction():
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            jobs = conn.execute(
                "SELECT job_type,status,count(*) AS count,"
                "min(created_at) AS oldest_created_at,"
                "extract(epoch FROM transaction_timestamp()-min(created_at)) AS oldest_age_seconds,"
                "sum(greatest(attempt_count-1,0)) AS retries,"
                "count(*) FILTER (WHERE status='running' AND lease_until<=transaction_timestamp()) "
                "AS expired_leases "
                "FROM jobs GROUP BY job_type,status ORDER BY job_type,status"
            ).fetchall()
            budgets = conn.execute(
                "SELECT scope_key,window_start,window_end,requests_committed,bytes_committed,"
                "max_requests-requests_committed AS "
                "requests_remaining,"
                "max_bytes-bytes_committed AS bytes_remaining,"
                "(SELECT count(*) FROM budget_reservations r WHERE r.budget_id=b.id "
                "AND r.state='held') AS held_reservations FROM resource_budgets b "
                "WHERE window_end>clock_timestamp() ORDER BY scope_key,window_start LIMIT 100"
            ).fetchall()
            sources = conn.execute(
                "SELECT policy_status,count(*) AS count,count(*) FILTER (WHERE "
                "policy_valid_until<=transaction_timestamp()) AS expired_policy_count "
                "FROM source_registry GROUP BY policy_status ORDER BY policy_status"
            ).fetchall()
            failures = conn.execute(
                "SELECT job_type,status,left(last_error->>'kind',100) AS kind,count(*) AS count "
                "FROM jobs WHERE last_error IS NOT NULL "
                "GROUP BY job_type,status,left(last_error->>'kind',100) "
                "ORDER BY count(*) DESC,job_type,status,kind LIMIT 50"
            ).fetchall()
            evidence = conn.execute(
                "SELECT count(*) AS captures,count(*) FILTER "
                "(WHERE expires_at<=transaction_timestamp()) "
                "AS expired_captures,min(captured_at) AS oldest_capture_at FROM evidence_artifacts"
            ).fetchone()
            states = conn.execute(
                "SELECT maturity,count(*) AS predictions,count(*) FILTER (WHERE severity IS NULL) "
                "AS unknown_severity FROM predictions GROUP BY maturity ORDER BY maturity"
            ).fetchall()
            result = {
                "jobs": jobs,
                "budgets": budgets,
                "sources": sources,
                "failures": failures,
                "evidence": evidence,
                "stored_prediction_states": states,
                "prediction_counts_are_cumulative": True,
                "operating_states": conn.execute(
                    "SELECT operating_state,count(*) AS count FROM businesses "
                    "GROUP BY operating_state ORDER BY operating_state"
                ).fetchall(),
                "discovery_available": self.daily_status is not None,
                "correction_adapter_available": False,
            }
        try:
            result["resources"] = {"available": True, **host_resources(self.artifacts)}
        except (OSError, ValueError, RuntimeError):
            result["resources"] = {"available": False, "reason": "resource_probe_failed"}
        result["readiness"] = (
            self.service_probe() if self.service_probe else {"services_probed": False}
        )
        result["daily_controller"] = self.controller_status()
        return result

    def ledger_record(self, kind: str, event_id: UUID):
        table = {"sales": "sales_events", "cost": "cost_events"}.get(kind)
        if table is None:
            raise LookupError("ledger kind unavailable")
        # Table names come exclusively from the fixed mapping above.
        with self.connection() as conn:
            row = conn.execute(
                f"SELECT e.id,e.correction_of,e.actor,e.payload,e.recorded_at,"
                f"(SELECT c.id FROM {table} c WHERE c.correction_of=e.id) AS successor_id "
                f"FROM {table} e WHERE e.id=%s",
                (event_id,),
            ).fetchone()
            if row is None:
                raise LookupError("ledger record unavailable")
            return {"kind": kind, **row}
