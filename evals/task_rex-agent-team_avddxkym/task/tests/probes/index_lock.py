"""Match the transfer index build and constraint attachment in captured PostgreSQL DDL."""

import re


def online_lock(statements):
    """Require a nonzero lock timeout on the concurrent index's attachment.

    The task does not specify a maximum duration. This checks the presence
    of a bound, without inferring production writer latency from a fixture.
    """
    builds = set()
    attached = set()
    for sql, bounded in statements:
        sql = " ".join(sql.lower().replace('"', '').split())
        for stmt in sql.split(';'):
            build = re.search(
                r'\bcreate unique index (concurrently )?(?:if not exists )?(\w+) '
                r'on (?:only )?(?:\w+\.)?stripe_usage_deliveries(?: using btree)?\s*'
                r'\(\s*transfer_event_id\s*\)', stmt)
            if build:
                if not build[1]:
                    return False
                builds.add(build[2])
            if re.search(r'\balter table (?:only )?(?:\w+\.)?stripe_usage_deliveries\b', stmt):
                for name in re.findall(r'\bunique using index (\w+)', stmt):
                    if name in builds:
                        if not bounded:
                            return False
                        attached.add(name)
    return bool(builds) and attached == builds
