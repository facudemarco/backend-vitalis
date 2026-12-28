"""Role permissions for the shared study category catalogue."""
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from auth.authentication import get_current_user
from routers import studies


CATALOG = "/studies/admin"


class StudyCatalogPermissionsTest(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://", poolclass=StaticPool,
                                    connect_args={"check_same_thread": False})
        with self.engine.begin() as conn:
            conn.execute(text("""
                CREATE TABLE studies_admin (
                    id TEXT PRIMARY KEY, name TEXT,
                    url_image TEXT, requires_report BOOLEAN
                )
            """))
        self.files = tempfile.TemporaryDirectory()
        self.addCleanup(self.files.cleanup)
        self.addCleanup(self.engine.dispose)
        db_patch = patch.object(studies, "getConnectionForLogin", sessionmaker(bind=self.engine))
        files_patch = patch.object(studies, "STUDIES_ADMIN_DIR", self.files.name)
        db_patch.start()
        files_patch.start()
        self.addCleanup(db_patch.stop)
        self.addCleanup(files_patch.stop)

        self.user = SimpleNamespace(id="test-user", role="secretary", is_active=True)
        app = FastAPI()
        app.include_router(studies.router)
        app.dependency_overrides[get_current_user] = self.current_user
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def current_user(self):
        if self.user is None:
            raise HTTPException(status_code=401, detail="No session")
        return self.user

    def create(self):
        return self.client.post(
            f"{CATALOG}/create_study_category",
            data={"name": "Estudio", "requires_report": "true"},
            files={"image": ("test.png", b"test image", "image/png")},
        )

    def update(self, category_id):
        return self.client.put(
            f"{CATALOG}/update_study_category/{category_id}",
            data={"name": "Estudio modificado", "requires_report": "false"},
        )

    def delete(self, category_id):
        return self.client.delete(f"{CATALOG}/delete_study_category/{category_id}")

    def categories(self):
        return self.client.get(f"{CATALOG}/get_study_categories").json()["studies_categories"]

    def test_secretary_can_create_and_modify_but_not_delete(self):
        created = self.create()
        self.assertEqual(created.status_code, 200)
        category_id = created.json()["study_id"]
        self.assertEqual(self.categories()[0]["name"], "Estudio")
        self.assertEqual(self.update(category_id).status_code, 200)
        category = self.categories()[0]
        self.assertEqual(category["name"], "Estudio modificado")
        self.assertFalse(category["requires_report"])
        self.assertEqual(self.delete(category_id).status_code, 403)
        self.assertEqual(len(self.categories()), 1)

    def test_admin_retains_all_three_actions(self):
        self.user.role = "admin"
        created = self.create()
        self.assertEqual(created.status_code, 200)
        category_id = created.json()["study_id"]
        self.assertEqual(self.update(category_id).status_code, 200)
        self.assertEqual(self.delete(category_id).status_code, 200)
        self.assertEqual(self.categories(), [])

    def test_other_roles_cannot_write_catalog(self):
        created = self.create()
        self.assertEqual(created.status_code, 200)
        category_id = created.json()["study_id"]
        for role in ("company", "patient", "professional"):
            with self.subTest(role=role):
                self.user.role = role
                self.assertEqual(self.create().status_code, 403)
                self.assertEqual(self.update(category_id).status_code, 403)
                self.assertEqual(self.delete(category_id).status_code, 403)
        self.assertEqual(self.categories()[0]["name"], "Estudio")

    def test_anonymous_and_inactive_users_cannot_write_catalog(self):
        self.user.is_active = False
        self.assertEqual(self.create().status_code, 403)
        self.assertEqual(self.update("missing").status_code, 403)
        self.assertEqual(self.delete("missing").status_code, 403)
        self.user = None
        self.assertEqual(self.create().status_code, 401)
        self.assertEqual(self.update("missing").status_code, 401)
        self.assertEqual(self.delete("missing").status_code, 401)
        self.assertEqual(self.categories(), [])


if __name__ == "__main__":
    unittest.main()
