"""Acknowledge one notification: python acknowledge_notification.py KIND ID

KIND is modified_users, modified_projects, merged_users or suspended_users. ID is the
person, project, merge or suspension ID. The notification is read first, because
most kinds need its version.
"""

import sys

from allocations_rp_api_sdk import Client

ID_FIELD = {
    "modified_users": "person_id",
    "modified_projects": "project_id",
    "merged_users": "merged_user_id",
    "suspended_users": "suspension_id",
}

kind, wanted = sys.argv[1], int(sys.argv[2])

with Client() as rp:
    queue = getattr(rp.notifications, kind)
    for notification in queue.iter():
        if getattr(notification, ID_FIELD[kind]) == wanted:
            queue.acknowledge(notification)
            print(f"acknowledged {kind} {wanted}")
            break
    else:
        sys.exit(f"no unacknowledged {kind} with ID {wanted}")
