"""Exchange verified identities for per-session portal credentials, entirely server-side."""
import json
import re
from dataclasses import replace
from uuid import UUID

import httpx
from cryptography.fernet import Fernet

from .link_store import PostgresCustomerLinkStore


class Provisioner:
    def __init__(self, pool, *, schema, origin, exchange_key, encryption_key, transport):
        if len(exchange_key) < 43 or not exchange_key.isascii():
            raise ValueError("Missing portal key")
        self.links = PostgresCustomerLinkStore(pool, schema=schema)
        self.pool = pool
        self.schema = f'"{schema}".'
        self.key = exchange_key
        self.cipher = Fernet(encryption_key)
        self.url = origin + "/api/v1/borrower-portal/exchange"
        self.transport = transport

    async def provision(self, claims, tenant, identity, code):
        async with httpx.AsyncClient(transport=self.transport, trust_env=False,
                                     timeout=8, follow_redirects=False) as client:
            result = await client.post(self.url, headers={
                "X-Portal-Key": self.key, "X-Identity": identity, "X-Activation": code})
        if result.status_code != 200 or len(result.content) > 2048:
            raise ValueError("Account unavailable")
        grant = result.json()
        borrower = UUID(grant["borrower_id"])
        sid = UUID(claims.sid)
        ttl = grant["expires_in"]
        if (grant["company_id"] != str(tenant) or grant["subject"] != claims.sub
                or grant["sid"] != str(sid) or type(ttl) is not int or not 1 <= ttl <= 900
                or not re.fullmatch(r"bp1_[A-Za-z0-9_-]{43}", grant["token"])):
            raise ValueError("Invalid grant")
        existing = await self.links.lookup(issuer=claims.iss, subject=claims.sub)
        if not existing:
            # Only LoanHub can confirm a consumed branch code. This also repairs a
            # lost response after remote activation without reusing that code.
            await self.links.bind_once(issuer=claims.iss, subject=claims.sub, tenant_id=tenant,
                                       borrower_id=borrower, proof_id=str(sid),
                                       consent_reference="branch-activation/" + str(borrower))
        encrypted = self.cipher.encrypt(json.dumps(grant).encode())
        status = await self.pool.execute(f"""INSERT INTO {self.schema}customer_grants
            (link_id,central_sid,encrypted_payload,expires_at)
            SELECT id,$1,$2,now()+make_interval(secs=>$3) FROM {self.schema}customer_account_links
            WHERE issuer=$4 AND subject=$5 AND tenant_id=$6 AND borrower_id=$7 AND revoked_at IS NULL""",
            sid, encrypted, float(ttl), claims.iss, claims.sub, tenant, borrower)
        if status != "INSERT 0 1":
            raise ValueError("Account link unavailable")
        return ttl

    async def resolve(self, session):
        c = session.context
        cipher = await self.pool.fetchval(f"""SELECT g.encrypted_payload
            FROM {self.schema}customer_grants g JOIN {self.schema}customer_account_links l ON l.id=g.link_id
            WHERE g.central_sid=$1 AND l.subject=$2 AND l.tenant_id=$3 AND l.borrower_id=$4
            AND l.revoked_at IS NULL AND g.revoked_at IS NULL AND g.expires_at>now()""",
            session.central_sid, c.auth_subject, UUID(c.tenant_id), UUID(c.customer_id))
        if cipher:
            grant = json.loads(self.cipher.decrypt(cipher))
            if (grant["sid"],grant["subject"],grant["company_id"],grant["borrower_id"]) == (
                    str(session.central_sid), c.auth_subject, c.tenant_id, c.customer_id):
                return grant["token"]
        return None


def enable_activation(app, *, pool, exchange_key, encryption_key, schema="public", transport=None):
    """Call once after configure_portal on the dedicated customer application."""
    auth = app.state.auth_route_config
    portal = app.state.borrower_portal
    if auth.login.tenant_id != portal.company:
        raise ValueError("Company mismatch")
    source = Provisioner(pool, schema=schema, origin=portal.origin, exchange_key=exchange_key,
                         encryption_key=encryption_key, transport=transport)
    app.state.auth_route_config = replace(auth, login=replace(auth.login, provisioner=source))
