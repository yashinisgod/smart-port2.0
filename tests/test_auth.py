import io
import json
import re
import tempfile
import unittest
from http.cookies import SimpleCookie
from pathlib import Path
from urllib.parse import urlencode, urlsplit
from wsgiref.util import setup_testing_defaults

import app_server


class AuthenticationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.original_database_path = app_server.DATABASE_PATH
        app_server.DATABASE_PATH = Path(self.temp_dir.name) / "test.sqlite"
        app_server.initialize_database()
        self.cookie = ""

    def tearDown(self):
        app_server.DATABASE_PATH = self.original_database_path
        self.temp_dir.cleanup()

    def request(self, method, path, data=None, headers=None, json_body=None):
        parsed_url = urlsplit(path)
        payload = json.dumps(json_body).encode("utf-8") if json_body is not None else urlencode(data or {}).encode("utf-8")
        environ = {}
        setup_testing_defaults(environ)
        environ.update(
            REQUEST_METHOD=method,
            PATH_INFO=parsed_url.path,
            QUERY_STRING=parsed_url.query,
            CONTENT_TYPE="application/json" if json_body is not None else "application/x-www-form-urlencoded",
            CONTENT_LENGTH=str(len(payload)),
            HTTP_COOKIE=self.cookie,
            HTTP_X_CSRF_TOKEN=(headers or {}).get("X-CSRF-Token", ""),
            **{"wsgi.input": io.BytesIO(payload)},
        )
        captured = {}

        def start_response(status, headers):
            captured["status"] = int(status.split(" ", 1)[0])
            captured["headers"] = headers

        body = b"".join(app_server.application(environ, start_response))
        for name, value in captured["headers"]:
            if name.lower() == "set-cookie":
                parsed_cookie = SimpleCookie()
                parsed_cookie.load(value)
                morsel = parsed_cookie.get(app_server.COOKIE_NAME)
                self.cookie = "" if not morsel or morsel["max-age"] == "0" else f"{app_server.COOKIE_NAME}={morsel.value}"
        return captured["status"], dict(captured["headers"]), body.decode("utf-8", "replace")

    def form_token(self, response_body):
        match = re.search(r'name="csrf_token" value="([^"]+)"', response_body)
        self.assertIsNotNone(match)
        return match.group(1)

    def login_as(self, username, password):
        _, _, page = self.request("GET", "/login")
        return self.request(
            "POST",
            "/login",
            {"csrf_token": self.form_token(page), "username": username, "password": password},
        )

    def create_account(self):
        status, _, body = self.request("GET", "/setup")
        self.assertEqual(status, 200)
        return self.request(
            "POST",
            "/setup",
            {
                "csrf_token": self.form_token(body),
                "username": "test.operator",
                "password": "HarborStrongPass9!",
                "password_confirm": "HarborStrongPass9!",
            },
        )

    def test_setup_hashes_password_and_closes_after_first_account(self):
        status, headers, _ = self.create_account()
        self.assertEqual(status, 303)
        self.assertEqual(dict(headers)["Location"], "/login?created=1")

        with app_server.database() as connection:
            stored_hash = connection.execute(
                "SELECT password_hash FROM users WHERE username = ?",
                ("test.operator",),
            ).fetchone()["password_hash"]

        self.assertNotEqual(stored_hash, "HarborStrongPass9!")
        self.assertTrue(stored_hash.startswith("scrypt$"))
        self.assertEqual(self.request("GET", "/setup")[0], 303)

    def test_dashboard_and_assets_require_login(self):
        self.assertEqual(self.request("GET", "/")[0], 303)
        self.assertEqual(self.request("GET", "/assets/app.js")[0], 303)
        self.assertEqual(self.request("GET", "/login")[0], 303)
        self.assertEqual(self.request("GET", "/setup")[0], 200)

    def test_registration_creates_operator_and_rejects_duplicate_username(self):
        self.create_account()
        _, _, login_page = self.request("GET", "/login")
        self.assertIn('href="/register"', login_page)

        status, _, register_page = self.request("GET", "/register")
        self.assertEqual(status, 200)
        token = self.form_token(register_page)
        registration = {
            "csrf_token": token,
            "username": "yard.operator",
            "password": "ContainerYardSecure42",
            "password_confirm": "ContainerYardSecure42",
        }
        status, headers, _ = self.request("POST", "/register", registration)
        self.assertEqual(status, 303)
        self.assertEqual(dict(headers)["Location"], "/login?registered=1")

        with app_server.database() as connection:
            user = connection.execute(
                "SELECT id, role, status, password_hash FROM users WHERE username = ?",
                ("yard.operator",),
            ).fetchone()
        self.assertEqual(user["role"], "operator")
        self.assertEqual(user["status"], "pending")
        self.assertTrue(user["password_hash"].startswith("scrypt$"))

        denied_login = self.login_as("yard.operator", "ContainerYardSecure42")
        self.assertEqual(denied_login[0], 403)
        self.assertIn("Tunggu persetujuan administrator", denied_login[2])

        self.assertEqual(self.login_as("test.operator", "HarborStrongPass9!")[0], 303)
        admin_identity = json.loads(self.request("GET", "/api/me")[2])
        pending_users = json.loads(self.request("GET", "/api/admin/users")[2])
        self.assertTrue(any(entry["id"] == user["id"] and entry["status"] == "pending" for entry in pending_users))
        approval = self.request(
            "POST",
            f"/api/admin/users/{user['id']}/approve",
            headers={"X-CSRF-Token": admin_identity["csrfToken"]},
            json_body={},
        )
        self.assertEqual(approval[0], 200)

        audit = json.loads(self.request("GET", "/api/admin/audit")[2])
        self.assertTrue(any(entry["action"] == "user.approved" for entry in audit))
        self.request("POST", "/logout", {"csrf_token": admin_identity["csrfToken"]})
        self.assertEqual(self.login_as("yard.operator", "ContainerYardSecure42")[0], 303)

        operator_identity = json.loads(self.request("GET", "/api/me")[2])
        self.assertEqual(operator_identity["role"], "operator")
        self.assertEqual(self.request("GET", "/api/admin/users")[0], 403)
        self.assertEqual(
            self.request(
                "POST",
                "/api/events",
                headers={"X-CSRF-Token": operator_identity["csrfToken"]},
                json_body={"source": "SIM-RTG-09", "event_type": "device.offline", "payload": {}},
            )[0],
            403,
        )

        self.request("POST", "/logout", {"csrf_token": operator_identity["csrfToken"]})

        _, _, retry_page = self.request("GET", "/register")
        duplicate = {**registration, "csrf_token": self.form_token(retry_page)}
        status, _, duplicate_page = self.request("POST", "/register", duplicate)
        self.assertEqual(status, 400)
        self.assertIn("Username tersebut sudah digunakan", duplicate_page)

    def test_simulated_events_create_exceptions_and_roles_control_actions(self):
        self.create_account()
        with app_server.database() as connection:
            connection.execute(
                "INSERT INTO users (username, password_hash, role, status, created_at) VALUES (?, ?, ?, ?, ?)",
                ("regular.operator", app_server.hash_password("RegularOperatorPass42"), "operator", "active", app_server.utc_now()),
            )
        self.assertEqual(self.login_as("regular.operator", "RegularOperatorPass42")[0], 303)
        identity = json.loads(self.request("GET", "/api/me")[2])

        self.assertEqual(self.request("GET", "/api/devices")[0], 403)
        initial_exceptions = json.loads(self.request("GET", "/api/exceptions")[2])
        self.assertTrue(initial_exceptions)

        event_response = self.request(
            "POST",
            "/api/events",
            headers={"X-CSRF-Token": identity["csrfToken"]},
            json_body={
                "source": "SIM-WIM-02",
                "event_type": "wim.weight_discrepancy",
                "payload": {"difference_kg": 650},
            },
        )
        self.assertEqual(event_response[0], 403)

        supervisor_id = None
        with app_server.database() as connection:
            cursor = connection.execute(
                "INSERT INTO users (username, password_hash, role, status, created_at) VALUES (?, ?, ?, ?, ?)",
                ("test.supervisor", app_server.hash_password("SupervisorPassphrase42"), "supervisor", "active", app_server.utc_now()),
            )
            supervisor_id = cursor.lastrowid
        self.assertIsNotNone(supervisor_id)

        self.request("POST", "/logout", {"csrf_token": identity["csrfToken"]})
        self.assertEqual(self.login_as("test.supervisor", "SupervisorPassphrase42")[0], 303)
        supervisor_identity = json.loads(self.request("GET", "/api/me")[2])
        devices = json.loads(self.request("GET", "/api/devices")[2])
        self.assertTrue(devices)
        self.assertTrue(all(device["simulated"] for device in devices))
        operations_before = json.loads(self.request("GET", "/api/operations")[2])
        gate_event = self.request(
            "POST",
            "/api/events",
            headers={"X-CSRF-Token": supervisor_identity["csrfToken"]},
            json_body={
                "source": "SIM-GATE-02",
                "event_type": "gate.truck_entered",
                "payload": {"gate": "G02", "truck": "B 1234 XYZ", "container": "MSCU1234567", "rfid": "PASS", "ocr": "98.7%", "weight_kg": 32450},
            },
        )
        self.assertEqual(gate_event[0], 201)
        operations_after = json.loads(self.request("GET", "/api/operations")[2])
        self.assertEqual(len(operations_after["transactions"]), len(operations_before["transactions"]) + 1)
        self.assertEqual(operations_after["transactions"][0]["decision"], "PROCESSING")

        event_response = self.request(
            "POST",
            "/api/events",
            headers={"X-CSRF-Token": supervisor_identity["csrfToken"]},
            json_body={
                "source": "SIM-WIM-02",
                "event_type": "wim.weight_discrepancy",
                "payload": {"difference_kg": 650},
            },
        )
        self.assertEqual(event_response[0], 201)
        event_result = json.loads(event_response[2])
        self.assertTrue(event_result["simulated"])
        self.assertIsNotNone(event_result["exception_id"])

        acknowledged = self.request(
            "POST",
            f"/api/exceptions/{event_result['exception_id']}/acknowledge",
            headers={"X-CSRF-Token": supervisor_identity["csrfToken"]},
            json_body={},
        )
        self.assertEqual(acknowledged[0], 200)
        in_progress = self.request(
            "POST",
            f"/api/exceptions/{event_result['exception_id']}/start",
            headers={"X-CSRF-Token": supervisor_identity["csrfToken"]},
            json_body={},
        )
        self.assertEqual(in_progress[0], 200)
        progress_items = json.loads(self.request("GET", "/api/exceptions")[2])
        assigned_exception = next(item for item in progress_items if item["id"] == event_result["exception_id"])
        self.assertEqual(assigned_exception["status"], "in_progress")
        self.assertEqual(assigned_exception["assigned_to"], supervisor_id)
        self.assertEqual(assigned_exception["assigned_to_name"], "test.supervisor")

        resolved = self.request(
            "POST",
            f"/api/exceptions/{event_result['exception_id']}/resolve",
            headers={"X-CSRF-Token": supervisor_identity["csrfToken"]},
            json_body={"resolution": "Berat dan dokumen diperiksa ulang."},
        )
        self.assertEqual(resolved[0], 200)
        updated = json.loads(self.request("GET", "/api/exceptions")[2])
        resolved_exception = next(item for item in updated if item["id"] == event_result["exception_id"])
        self.assertEqual(resolved_exception["status"], "resolved")
        self.assertEqual(resolved_exception["resolution"], "Berat dan dokumen diperiksa ulang.")

        audit = json.loads(self.request("GET", "/api/admin/audit")[2])
        self.assertGreaterEqual(len(audit), 1)

    def test_demo_operations_feed_and_yard_position_verification(self):
        self.create_account()
        self.assertEqual(self.login_as("test.operator", "HarborStrongPass9!")[0], 303)
        identity = json.loads(self.request("GET", "/api/me")[2])

        overview = json.loads(self.request("GET", "/api/overview")[2])
        self.assertTrue(overview["simulated"])
        self.assertGreaterEqual(overview["active_exceptions"], 1)
        self.assertGreaterEqual(overview["equipment_availability"], 0)

        events = json.loads(self.request("GET", "/api/events")[2])
        self.assertTrue(any(event["event_type"] == "ocr.read" for event in events))
        self.assertTrue(all(event["simulated"] for event in events))

        self.assertEqual(self.request("GET", "/api/operations")[0], 200)
        operations = json.loads(self.request("GET", "/api/operations")[2])
        self.assertTrue(operations["appointments"])
        self.assertTrue(operations["transactions"])

        containers = json.loads(self.request("GET", "/api/containers?search=MSCU1234567")[2])
        self.assertEqual(len(containers), 1)
        self.assertEqual(containers[0]["verification_status"], "verified")

        mismatch = self.request(
            "POST",
            "/api/containers/MSCU1234567/verify",
            headers={"X-CSRF-Token": identity["csrfToken"]},
            json_body={"actual_location": "A07-R08-B02-T02"},
        )
        self.assertEqual(mismatch[0], 200, mismatch[2])
        self.assertEqual(json.loads(mismatch[2])["status"], "mismatch")

        exceptions = json.loads(self.request("GET", "/api/exceptions")[2])
        self.assertTrue(any("MSCU1234567" in item["details"] for item in exceptions))

        verified = self.request(
            "POST",
            "/api/containers/MSCU1234567/verify",
            headers={"X-CSRF-Token": identity["csrfToken"]},
            json_body={"actual_location": "A05-R12-B04-T03"},
        )
        self.assertEqual(verified[0], 200)
        self.assertEqual(json.loads(verified[2])["status"], "verified")

    def test_login_identity_protected_assets_and_csrf_logout(self):
        self.create_account()
        _, _, login_page = self.request("GET", "/login")
        token = self.form_token(login_page)

        bad_login = self.request(
            "POST",
            "/login",
            {"csrf_token": token, "username": "test.operator", "password": "wrong"},
        )
        self.assertEqual(bad_login[0], 401)

        good_login = self.request(
            "POST",
            "/login",
            {
                "csrf_token": token,
                "username": "test.operator",
                "password": "HarborStrongPass9!",
            },
        )
        self.assertEqual(good_login[0], 303)
        self.assertEqual(self.request("GET", "/")[0], 200)
        self.assertEqual(self.request("GET", "/assets/app.js")[0], 200)

        identity = json.loads(self.request("GET", "/api/me")[2])
        self.assertEqual(identity["username"], "test.operator")
        self.assertEqual(self.request("POST", "/logout")[0], 400)
        self.assertEqual(
            self.request("POST", "/logout", {"csrf_token": identity["csrfToken"]})[0],
            303,
        )
        self.assertEqual(self.request("GET", "/")[0], 303)


if __name__ == "__main__":
    unittest.main()
