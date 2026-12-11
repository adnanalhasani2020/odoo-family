"""Run through Odoo shell only on a newly created disposable test database."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import os
import re
from threading import Barrier

from psycopg2 import errors
from odoo import api, fields, SUPERUSER_ID
from odoo.exceptions import ValidationError


def run(shell_env):
    db = shell_env.cr.dbname
    if (os.environ.get("FAMILY_CONCURRENCY_TEST_DB") != db
            or not re.fullmatch(r"family_test_\d{8}_\d{6}_[0-9a-f]{8}", db)):
        raise RuntimeError("Refusing concurrency fixture outside the disposable test database")
    registry = shell_env.registry
    with registry.cursor() as cr:
        e = api.Environment(cr, SUPERUSER_ID, {"lang": "en_US"})
        users = e["res.users"]
        owner, one, two = users.create([
            {"name": "Concurrency sponsor", "login": "concurrency-sponsor"},
            {"name": "Concurrency member one", "login": "concurrency-one"},
            {"name": "Concurrency member two", "login": "concurrency-two"},
        ])
        numbers = ["+967700000171", "+967700000172", "+967700000173"]
        for user, number in zip((owner, one, two), numbers):
            e["matjari.phone.identity"].sudo()._bind(user, number, "sms")
        family = e["matjari.family"]
        fid = family.with_user(owner)._create_family("Concurrent checkout test")
        mids = []
        for user, number in zip((one, two), numbers[1:]):
            mid = family.with_user(owner)._invite(fid, number)
            family.with_user(user)._respond(mid, True)
            mids.append(mid)
        company = e.company
        scope = e["matjari.family.merchant.scope"].create({
            "company_id": company.id, "sponsor_id": owner.id, "approved": True})
        product = e["product.product"].create({"name": "Concurrency test product"})
        now = fields.Datetime.now()
        gids = [e["matjari.family.grant"].with_user(owner)._configure(
            mid, scope.id, str(now - timedelta(hours=1)), str(now + timedelta(days=1)),
            100, "allow", product.ids) for mid in mids]
        budget = e["matjari.family.budget"].with_user(owner)
        budget._set_budget(fid, scope.id, 100)
        ids = (company.id, product.id, owner.id, one.id, two.id, fid, scope.id)
        cr.commit()
    company_id, product_id, owner_id, one_id, two_id, fid, scope_id = ids

    def race(label, requests, expected):
        barrier = Barrier(2)

        def worker(gid, buyer_id, ref):
            retries = 0
            for attempt in range(4):
                with registry.cursor() as cr:
                    e = api.Environment(cr, SUPERUSER_ID, {"lang": "en_US"})
                    cr.execute("SET LOCAL lock_timeout = '15s'")
                    cr.execute("SET LOCAL statement_timeout = '30s'")
                    grant = e["matjari.family.grant"].browse(gid)
                    if attempt == 0:
                        # Establish the repeatable-read snapshot before either writer.
                        grant._used()
                        barrier.wait(timeout=30)
                    try:
                        grant._reserve(e["res.users"].browse(buyer_id),
                            e["res.company"].browse(company_id),
                            e["product.product"].browse(product_id), 60, ref)
                        grant._settle(ref, True)
                        cr.commit()
                        return ("posted", retries)
                    except (errors.SerializationFailure, errors.DeadlockDetected):
                        cr.rollback()
                        retries += 1
                    except ValidationError as exc:
                        cr.rollback()
                        if expected not in str(exc):
                            raise
                        return ("denied", retries)
            raise AssertionError("Exhausted database retries")

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(lambda args: worker(*args), requests))
        assert sorted(r[0] for r in results) == ["denied", "posted"], results
        assert sum(r[1] for r in results) >= 1, results
        with registry.cursor() as cr:
            e = api.Environment(cr, SUPERUSER_ID, {"lang": "en_US"})
            spends = e["matjari.family.spend"].sudo().search([
                ("reference", "in", [r[2] for r in requests])])
            assert len(spends) == 1 and spends.state == "posted" and spends.amount == 60
            budget = e["matjari.family.budget"].with_user(owner_id)
            assert budget._get_budget(fid, scope_id)["used"] == 60
            # Reset only this synthetic commitment before the next independent case.
            spends.grant_id._record_native_credit(spends.reference, 60, "concurrency-test-only")
            assert budget._get_budget(fid, scope_id)["used"] == 0
            cr.commit()
        print("FAMILY_CONCURRENCY_PASS", label, results, flush=True)

    race("individual_cap", [(gids[0], one_id, "race-individual-a"),
                            (gids[0], one_id, "race-individual-b")],
         "Spending limit exceeded")
    race("shared_cap", [(gids[0], one_id, "race-shared-a"),
                        (gids[1], two_id, "race-shared-b")],
         "Shared family spending limit exceeded")
    print("FAMILY_CONCURRENCY_ALL_PASSED", flush=True)


run(env)
