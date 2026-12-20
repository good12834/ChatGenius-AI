"""Delete E2E users and their generated files after a browser run."""

import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "backend")))

from app import create_app  # noqa: E402
from app.models import GeneratedReport, UploadedFile, User  # noqa: E402
from extensions import db  # noqa: E402

app = create_app()

with app.app_context():
    users = User.query.filter(User.email.like("e2e-%@example.com")).all()
    user_ids = [user.id for user in users]

    paths = []
    if user_ids:
        paths += [
            report.file_path
            for report in GeneratedReport.query.filter(
                GeneratedReport.user_id.in_(user_ids)
            ).all()
        ]
        paths += [
            uploaded.storage_path
            for uploaded in UploadedFile.query.filter(
                UploadedFile.user_id.in_(user_ids)
            ).all()
        ]

    for user in users:
        db.session.delete(user)
    db.session.commit()

for path in paths:
    try:
        if path and os.path.isfile(path):
            os.remove(path)
    except OSError:
        pass

print(f"cleaned up {len(users)} e2e user(s) and {len(paths)} file(s)")
