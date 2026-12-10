"""Decline a project account: python decline_account.py PROJECT_ACCOUNT_ID REASON [--yes]

Shows what the decline would also decline. It declines only with --yes.
"""

import sys

from allocations_rp_api_sdk import Client, new_idempotency_key

account_id, reason = int(sys.argv[1]), sys.argv[2]

with Client() as rp:
    preview = rp.project_accounts.decline_preview(account_id)
    print(f"declining also declines {preview.affected_count} action resources")
    for line in preview.consequences:
        print(" -", line)
    if "--yes" in sys.argv:
        rp.project_accounts.update(
            account_id,
            rp_state="declined",
            reason=reason,
            expected_revision=preview.source_revision,
            idempotency_key=new_idempotency_key(),
        )
        print("declined")
